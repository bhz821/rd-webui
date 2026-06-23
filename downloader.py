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
MAX_RETRIES_PER_CHUNK = 10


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


def clean_stale_downloads():
    """启动时清理陈旧下载状态"""
    with _lock:
        s = _load_status()
        changed = False
        for k, v in list(s.items()):
            if v.get("status") == "downloading":
                started = v.get("started", "")
                try:
                    t = datetime.fromisoformat(started) if started else datetime.min
                    timeout = (datetime.now() - t).total_seconds() > 600
                except Exception:
                    timeout = True
                if timeout:
                    s[k] = {**v, "status": "error", "error": "下载进程异常终止（超时）", "completed": datetime.now().isoformat()}
                    changed = True
        if changed:
            _save_status(s)
    return changed


def download_file(rd_link, filename, torrent_id, file_id):
    """
    分块下载到 DOWNLOAD_DIR。
    RD CDN 约 8 秒断连，每块 5MB 保证单次连接够小。
    块失败自动重试，不从头来。
    """
    fk = _file_key(torrent_id, file_id)
    existing = get_download_status(fk)
    if existing and existing["status"] == "done":
        return {"ok": True, "skipped": True, "dest": existing.get("dest")}

    # 确定文件名
    safe_name = os.path.basename(filename).strip().replace("..", ".").replace("/", "-")
    if not safe_name:
        safe_name = f"{torrent_id}_{file_id or 0}.mkv"
    dest_path = os.path.join(DOWNLOAD_DIR, safe_name)

    # 拿直链
    from rd_api import unrestrict_link
    unrestricted = unrestrict_link(rd_link)
    direct_url = unrestricted.get("download")
    if not direct_url:
        mark_error(fk, "unrestrict 返回无 download 字段")
        return {"ok": False, "error": "unrestrict 返回无 download 字段"}

    total_size = int(unrestricted.get("fileSize", 0))
    if total_size == 0:
        total_size = 1024 * 1024 * 1024  # 不知道大小就假设 1GB

    mark_started(fk)

    # 分块下载
    downloaded = 0
    if os.path.exists(dest_path):
        downloaded = os.path.getsize(dest_path)

    session = requests.Session()
    # 设置 TCP keepalive
    session.headers.update({"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"})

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

                    mode = "ab" if os.path.exists(dest_path) and os.path.getsize(dest_path) == downloaded else "wb"
                    with open(dest_path, mode) as f:
                        for chunk in resp.iter_content(chunk_size=262144):
                            if chunk:
                                f.write(chunk)
                                downloaded += len(chunk)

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


def get_samba_free_space():
    try:
        st = os.statvfs(DOWNLOAD_DIR)
        free_bytes = st.f_bavail * st.f_frsize
        return round(free_bytes / (1024**3), 1)
    except Exception:
        return None
