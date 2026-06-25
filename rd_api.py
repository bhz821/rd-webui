"""
RealDebrid API wrapper — 获取文件列表 + 生成下载链接
优化：用多线程并发查详情 + 缓存加快速度
"""
import os
import time
import json
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
import requests
from dotenv import load_dotenv

load_dotenv()
TOKEN = os.getenv("RD_API_TOKEN")
BASE = "https://api.real-debrid.com/rest/1.0"
HEADERS = {"Authorization": f"Bearer {TOKEN}"}

# 简单缓存
_cache = {}
_cache_lock = threading.Lock()
CACHE_TTL = 120  # 秒

def _cached_get(key, fetch_fn, ttl=CACHE_TTL):
    now = time.time()
    with _cache_lock:
        cached = _cache.get(key)
        if cached and now - cached["time"] < ttl:
            return cached["data"]
    data = fetch_fn()
    with _cache_lock:
        _cache[key] = {"data": data, "time": now}
    return data


def _get(path):
    r = requests.get(f"{BASE}{path}", headers=HEADERS, timeout=(10, 10))
    r.raise_for_status()
    return r.json()


def _post(path, data=None):
    r = requests.post(f"{BASE}{path}", headers=HEADERS, data=data, timeout=(10, 10))
    r.raise_for_status()
    return r.json()


def _delete(path):
    r = requests.delete(f"{BASE}{path}", headers=HEADERS, timeout=(10, 10))
    r.raise_for_status()
    return r.json() if r.text else {}


def list_torrents(limit=200):
    """返回所有 torrent 列表"""
    return _cached_get("list_torrents", lambda: _get(f"/torrents?limit={limit}"))


def torrent_info(torrent_id):
    """获取单个 torrent 的详细信息"""
    return _cached_get(f"info_{torrent_id}", lambda: _get(f"/torrents/info/{torrent_id}"))


def unrestrict_link(link):
    """将 RD protected link 转为直链"""
    return _post("/unrestrict/link", data={"link": link})


def _process_torrent(t):
    """处理单个 torrent，返回文件列表"""
    tid = t["id"]
    status = t["status"]

    if status not in ("downloaded", "magnet_converted", "downloading"):
        return []

    filename = t.get("filename", f"torrent_{tid}")
    links = t.get("links", [])
    bytes_val = t.get("bytes", 0)

    if links:
        # 有 links → 单文件 torrent
        link = links[0]
        return [{
            "torrent_id": tid,
            "torrent_title": filename,
            "file_id": None,
            "filename": filename,
            "bytes": bytes_val,
            "size_str": _fmt_size(bytes_val),
            "download_link": link,
            "host": t.get("host", ""),
            "rd_ready": bool(link),
            "rd_status": status,
        }]

    # 没有 links → 需要查详情
    try:
        info = torrent_info(tid)
    except requests.HTTPError as e:
        return []

    torrent_filename = info.get("filename", filename)
    files = info.get("files", [])
    in_links = info.get("links", [])

    if not files:
        # 无文件列表但可能有链接
        if in_links:
            link = in_links[0]
            result = [{
                "torrent_id": tid,
                "torrent_title": torrent_filename,
                "file_id": None,
                "filename": torrent_filename,
                "bytes": info.get("bytes", bytes_val),
                "size_str": _fmt_size(info.get("bytes", bytes_val)),
                "download_link": link,
                "host": t.get("host", ""),
                "rd_ready": bool(link),
                "rd_status": status,
            }]
            return _filter_files(result)
        return []

    # 链接按选中顺序对应文件：只取 selected=1 的视频/字幕文件
    link_idx = 0
    result = []
    for f in files:
        fname = f.get("path", f.get("filename", f"file_{f['id']}"))
        ext = os.path.splitext(fname)[1].lower()
        if ext not in _VIDEO_EXTS and ext not in _SUB_EXTS:
            continue
        if fname.lower().startswith("sample"):
            continue

        link = in_links[link_idx] if link_idx < len(in_links) else None
        link_idx += 1

        result.append({
            "torrent_id": tid,
            "torrent_title": torrent_filename,
            "file_id": f["id"],
            "filename": fname,
            "bytes": f.get("bytes", 0),
            "size_str": _fmt_size(f.get("bytes", 0)),
            "download_link": link,
            "host": t.get("host", ""),
            "rd_ready": bool(link),
            "rd_status": status,
        })
    return result


_VIDEO_EXTS = {".mkv", ".mp4", ".avi", ".ts", ".m2ts", ".mov", ".webm"}
_SUB_EXTS = {".srt", ".ass", ".ssa", ".idx", ".sub"}


def _filter_files(files):
    """只保留视频文件和字幕文件"""
    result = []
    for f in files:
        ext = os.path.splitext(f["filename"])[1].lower()
        if ext in _VIDEO_EXTS or ext in _SUB_EXTS:
            # 去掉路径中的前导 /
            if f["filename"].startswith("/"):
                f["filename"] = f["filename"][1:]
            result.append(f)
    return result


def get_all_files(max_workers=12):
    """
    用多线程并发获取 RD 账号下所有可下载的文件。
    max_workers: 并发线程数（RD API 限制，别太高）
    """
    torrents = list_torrents()
    all_files = []

    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        fut_map = {ex.submit(_process_torrent, t): t for t in torrents}
        for fut in as_completed(fut_map):
            try:
                result = fut.result()
                all_files.extend(result)
            except Exception:
                pass

    return all_files


def delete_torrent(torrent_id):
    """从 RD 账号删除一个 torrent（及其所有文件）"""
    return _delete(f"/torrents/delete/{torrent_id}")



def get_torrent_filename(torrent_id):
    """快速获取 torrent 的文件名"""
    try:
        info = torrent_info(torrent_id)
        return info.get("filename", str(torrent_id))
    except Exception:
        return str(torrent_id)


def _fmt_size(b):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if b < 1024:
            return f"{b:.1f} {unit}"
        b /= 1024
    return f"{b:.1f} PB"
