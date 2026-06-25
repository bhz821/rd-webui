"""
后台下载器 — 从 RD 拉到本地 Samba 挂载点
用分块下载绕过 RD CDN 连接断开问题
"""
import os
import json
import time
import threading
import requests
from datetime import datetime
from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(__file__), ".env"))

STATUS_FILE = os.path.join(os.path.dirname(__file__), "download_status.json")
DOWNLOAD_DIR = os.getenv("R3G_MOUNT", os.path.expanduser("~/r3g_mount"))

_lock = threading.Lock()
CHUNK_SIZE = 5 * 1024 * 1024  # 每块 5MB
MAX_RETRIES_PER_CHUNK = 20


def _load_status():
    if not os.path.exists(STATUS_FILE):
        return {}
    with open(STATUS_FILE) as f:
        return json.load(f)


def _save_status(status):
    with open(STATUS_FILE, "w") as f:
        json.dump(status, f, indent=2, ensure_ascii=False)


def _file_key(torrent_id, file_id):
    return f"{torrent_id}_{file_id if file_id else '0'}"


def get_download_status(file_key):
    s = _load_status()
    entry = s.get(file_key)
    if not entry:
        return None
    return {**entry, "file_key": file_key}


def get_all_statuses():
    return _load_status()


def mark_started(file_key):
    with _lock:
        s = _load_status()
        s[file_key] = {**s.get(file_key, {}), "status": "downloading", "started": datetime.now().isoformat()}
        _save_status(s)


def mark_done(file_key, dest_path):
    with _lock:
        s = _load_status()
        s[file_key] = {"status": "done", "completed": datetime.now().isoformat(), "dest": dest_path}
        _save_status(s)


def mark_error(file_key, error_msg):
    with _lock:
        s = _load_status()
        s[file_key] = {**s.get(file_key, {}), "status": "error", "error": error_msg, "completed": datetime.now().isoformat()}
        _save_status(s)


def mark_progress(file_key, downloaded, total_size):
    """更新下载进度（用于轮询显示）"""
    with _lock:
        s = _load_status()
        entry = s.get(file_key, {})
        if entry.get("status") == "downloading":
            entry["downloaded"] = downloaded
            entry["total_size"] = total_size
            s[file_key] = entry
            _save_status(s)


def _is_stale(v):
    """判断状态是否过期"""
    if v.get("status") != "downloading":
        return False
    started = v.get("started", "")
    try:
        t = datetime.fromisoformat(started) if started else datetime.min
        return (datetime.now() - t).total_seconds() > 600
    except Exception:
        return True


def clean_stale_downloads():
    """清理陈旧的 downloading 状态（按需调用，不要求只在启动时跑）"""
    with _lock:
        s = _load_status()
        changed = False
        for k, v in list(s.items()):
            if _is_stale(v):
                s[k] = {**v, "status": "error", "error": "下载进程异常终止（超时）", "completed": datetime.now().isoformat()}
                changed = True
        if changed:
            _save_status(s)
    return changed


def _stale_cleaner_loop():
    """后台线程：每 30 秒清理一次 stale 状态"""
    while True:
        time.sleep(30)
        try:
            clean_stale_downloads()
        except Exception:
            pass


def _get_real_size(session, direct_url):
    """通过 HEAD 请求获取真实的 Content-Length"""
    try:
        head_resp = session.head(direct_url, timeout=15)
        cl = head_resp.headers.get("Content-Length")
        if cl:
            return int(cl)
    except Exception:
        pass
    return 0


def download_file(rd_link, filename, torrent_id, file_id, category=None):
    """
    分块下载到 DOWNLOAD_DIR。
    category: "TV" 或 "Movies"，文件存到对应子目录。
    auto-detect: 文件名含 SxxExx 的自动归 TV，其余归 Movies（根目录保留）。
    """
    fk = _file_key(torrent_id, file_id)
    existing = get_download_status(fk)
    if existing and existing["status"] == "done":
        return {"ok": True, "skipped": True, "dest": existing.get("dest")}

    # 确定文件名 + 分类子目录
    safe_name = os.path.basename(filename).strip().replace("..", ".").replace("/", "-")
    if not safe_name:
        safe_name = f"{torrent_id}_{file_id or 0}.mkv"

    # auto-detect 分类
    import re
    if category not in ("TV", "Movies"):
        category = "TV" if re.search(r'S\d{2}E\d{2}', safe_name, re.IGNORECASE) else "Movies"
    subdir = category if category in ("TV", "Movies") else ""

    # 确保子目录存在
    if subdir:
        os.makedirs(os.path.join(DOWNLOAD_DIR, subdir), exist_ok=True)

    dest_path = os.path.join(DOWNLOAD_DIR, subdir, safe_name)

    # 拿直链
    from rd_api import unrestrict_link
    unrestricted = unrestrict_link(rd_link)
    direct_url = unrestricted.get("download")
    if not direct_url:
        mark_error(fk, "unrestrict 返回无 download 字段")
        return {"ok": False, "error": "unrestrict 返回无 download 字段"}

    session = requests.Session()
    session.headers.update({"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"})

    # 获取真实文件大小（HEAD 请求，不依赖 RD API 的 fileSize）
    total_size = int(unrestricted.get("fileSize", 0))
    real_size = _get_real_size(session, direct_url)
    if real_size > 0:
        total_size = real_size
    elif total_size == 0:
        # 完全不知道大小 → 用流式下载（一直下直到连接关闭）
        return _download_stream(fk, session, direct_url, dest_path)

    mark_started(fk)

    # 分块下载（文件已存在 → 续传，绝不覆盖已有数据）
    downloaded = 0
    if os.path.exists(dest_path):
        downloaded = os.path.getsize(dest_path)
        if downloaded > total_size:
            # 已有文件比 RD 声称的还大 → 重命名备份，重新下
            bak = dest_path + ".bak"
            os.rename(dest_path, bak)
            downloaded = 0
            print(f"⚠️ 已有文件异常 ({downloaded} > {total_size})，已备份为 {bak}")

    try:
        while downloaded < total_size:
            end = min(downloaded + CHUNK_SIZE, total_size)
            chunk_retries = 0
            chunk_ok = False

            while chunk_retries < MAX_RETRIES_PER_CHUNK and not chunk_ok:
                try:
                    headers = {"Range": f"bytes={downloaded}-{end-1}"}
                    resp = session.get(direct_url, stream=True, timeout=60, headers=headers)
                    resp.raise_for_status()

                    # 文件存在且大小匹配 → 续传；大小不匹配 → 备份旧文件重新下，绝不丢数据
                    if os.path.exists(dest_path) and os.path.getsize(dest_path) == downloaded:
                        mode = "ab"
                    elif os.path.exists(dest_path):
                        bak = dest_path + ".bak"
                        os.rename(dest_path, bak)
                        downloaded = 0
                        mode = "wb"
                    else:
                        mode = "wb"
                    with open(dest_path, mode) as f:
                        for chunk in resp.iter_content(chunk_size=262144):
                            if chunk:
                                f.write(chunk)
                                downloaded += len(chunk)

                    mark_progress(fk, downloaded, total_size)
                    chunk_ok = True

                except Exception as e:
                    chunk_retries += 1
                    if chunk_retries >= MAX_RETRIES_PER_CHUNK:
                        raise Exception(f"块 {downloaded//CHUNK_SIZE} 重试 {MAX_RETRIES_PER_CHUNK} 次仍失败: {e}")
                    time.sleep(2)

        mark_done(fk, dest_path)
        return {"ok": True, "dest": dest_path, "bytes": downloaded}

    except Exception as e:
        mark_error(fk, str(e))
        return {"ok": False, "error": str(e)}


def _download_stream(fk, session, direct_url, dest_path):
    """不知道文件大小时用流式下载，一直下到 EOF"""
    mark_started(fk)
    downloaded = 0
    try:
        resp = session.get(direct_url, stream=True, timeout=120)
        resp.raise_for_status()
        mode = "ab" if os.path.exists(dest_path) else "wb"
        if mode == "ab":
            downloaded = os.path.getsize(dest_path)
        with open(dest_path, mode) as f:
            for chunk in resp.iter_content(chunk_size=262144):
                if chunk:
                    f.write(chunk)
                    downloaded += len(chunk)
        mark_done(fk, dest_path)
        return {"ok": True, "dest": dest_path, "bytes": downloaded}
    except Exception as e:
        mark_error(fk, str(e))
        return {"ok": False, "error": str(e)}


# 启动后台 stale cleaner（惰性，只在首次 import 后延时启动）
_stale_cleaner_started = False

def ensure_stale_cleaner():
    global _stale_cleaner_started
    if not _stale_cleaner_started:
        _stale_cleaner_started = True
        t = threading.Thread(target=_stale_cleaner_loop, daemon=True)
        t.start()


def get_samba_free_space():
    try:
        st = os.statvfs(DOWNLOAD_DIR)
        free_bytes = st.f_bavail * st.f_frsize
        return round(free_bytes / (1024**3), 1)
    except Exception:
        return None
