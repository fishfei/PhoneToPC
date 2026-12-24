# -*- coding: utf-8 -*-
"""局域网文件传输服务：托管手机上传页 + 分片接收与合并。

仅使用 Python 标准库，适合打包为独立 exe。
"""
import json
import mimetypes
import os
import re
import shutil
import socket
import tempfile
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, urlparse

CHUNK_SIZE = 2 * 1024 * 1024  # 2MB 分片，兼顾手机内存与局域网吞吐
MAX_NAME_LEN = 180
MAX_SESSIONS = 500
MAX_LIST_ENTRIES = 500
TEMP_ROOT = os.path.join(tempfile.gettempdir(), "phone_to_pc_parts")
READ_BUFFER = 64 * 1024
SKIP_BROWSE_NAMES = {"$RECYCLE.BIN", "System Volume Information", "Thumbs.db",
                     "desktop.ini", ".DS_Store"}
EXTRA_TYPES = {
    ".heic": "image/heic", ".heif": "image/heif",
    ".m4v": "video/x-m4v", ".mov": "video/quicktime",
    ".mkv": "video/x-matroska", ".mp4": "video/mp4",
    ".webm": "video/webm", ".3gp": "video/3gpp",
}


def guess_content_type(name):
    ext = os.path.splitext(name)[1].lower()
    if ext in EXTRA_TYPES:
        return EXTRA_TYPES[ext]
    kind, _ = mimetypes.guess_type(name)
    return kind or "application/octet-stream"


def file_kind(name):
    ext = os.path.splitext(name)[1].lower()
    ctype = guess_content_type(name)
    if ctype.startswith("video/"):
        return "video"
    if ctype.startswith("image/"):
        return "image"
    if ctype.startswith("audio/"):
        return "audio"
    return "other"


def safe_filename(name):
    """清洗客户端提交的文件名，防止路径穿越与非法字符。"""
    name = str(name or "").replace("\\", "/")
    name = os.path.basename(name)
    name = re.sub(r'[\x00-\x1f<>:"/\\|?*]', "_", name)
    name = name.strip(" .")
    if not name:
        name = "未命名文件"
    return name[:MAX_NAME_LEN]


def unique_path(folder, filename):
    """返回不与现有文件冲突的路径。"""
    candidate = os.path.join(folder, filename)
    if not os.path.exists(candidate):
        return candidate
    stem, ext = os.path.splitext(filename)
    for i in range(1, 10000):
        candidate = os.path.join(folder, "%s (%d)%s" % (stem, i, ext))
        if not os.path.exists(candidate):
            return candidate
    raise OSError("无法为文件分配唯一名称: %s" % filename)


def format_size(num):
    num = float(num)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if num < 1024 or unit == "TB":
            return "%.0f %s" % (num, unit) if unit == "B" else "%.1f %s" % (num, unit)
        num /= 1024.0
    return "%.1f TB" % num


def get_lan_ips():
    """获取本机可能的局域网 IPv4 地址，按常用网段优先排序。"""
    found = set()

    def usable(ip):
        return (ip and ip != "0.0.0.0" and not ip.startswith("127.")
                and not ip.startswith("169.254."))

    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.2)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        if usable(ip):
            found.add(ip)
        s.close()
    except Exception:
        pass

    try:
        for ip in socket.gethostbyname_ex(socket.gethostname())[2]:
            if usable(ip):
                found.add(ip)
    except Exception:
        pass

    def rank(ip):
        if ip.startswith("192.168."):
            return 0
        if ip.startswith("10."):
            return 1
        if re.match(r"^172\.(1[6-9]|2\d|3[01])\.", ip):
            return 2
        return 3

    return sorted(found, key=lambda x: (rank(x), x))


class UploadSession(object):
    def __init__(self, name, size, total_chunks):
        self.id = uuid.uuid4().hex[:16]
        self.name = name
        self.size = size
        self.total_chunks = total_chunks
        self.temp_dir = os.path.join(TEMP_ROOT, self.id)
        self.chunks = set()
        self.bytes_received = 0
        self.started = time.time()
        self.lock = threading.Lock()
        try:
            os.makedirs(self.temp_dir)
        except OSError:
            pass


class DownloadTask(object):
    """记录一次向手机发送文件的实时进度（浏览器原生下载由页面内进度条展示）。"""
    def __init__(self, task_id, name, size):
        self.id = task_id
        self.name = name
        self.size = size
        self.sent = 0
        self.started = time.time()
        self.updated = self.started
        self.done = False
        self.error = ""
        self.cancelled = False
        self.lock = threading.Lock()


class TransferServer(object):
    def __init__(self, save_dir, port=8899, on_event=None, html_path=None, browse_dir=None):
        self.save_dir = os.path.abspath(save_dir)
        # 手机可浏览/下载的目录，默认与保存目录相同；仅允许访问该根目录以内
        self.browse_dir = os.path.abspath(browse_dir) if browse_dir else self.save_dir
        self.browse_real = os.path.realpath(self.browse_dir)
        self.port = int(port)
        self.on_event = on_event or (lambda event: None)
        self.html_path = html_path
        self.sessions = {}
        self.sessions_lock = threading.Lock()
        self.downloads = {}
        self.downloads_lock = threading.Lock()
        self.save_lock = threading.Lock()
        self.httpd = None
        self.thread = None
        self._lock = threading.Lock()

    def emit(self, event):
        try:
            self.on_event(event)
        except Exception:
            pass

    def start(self):
        """启动服务，返回 (成功, 提示信息)。"""
        with self._lock:
            if self.httpd is not None:
                return True, "服务已在运行"
            try:
                os.makedirs(self.save_dir, exist_ok=True)
            except OSError as e:
                return False, "无法创建保存文件夹：%s" % e

            server = self
            if not os.path.isdir(TEMP_ROOT):
                try:
                    os.makedirs(TEMP_ROOT)
                except OSError:
                    pass
            self._cleanup_stale_temp()

            class Handler(BaseHTTPRequestHandler):
                protocol_version = "HTTP/1.1"
                server_version = "PhoneToPC/1.0"

                def log_message(self, fmt, *args):
                    # 静默常规访问日志，避免控制台刷屏
                    pass

                def _send(self, code, body=b"", content_type="application/octet-stream", extra=None):
                    if isinstance(body, str):
                        body = body.encode("utf-8")
                    try:
                        self.send_response(code)
                        self.send_header("Content-Type", content_type)
                        self.send_header("Content-Length", str(len(body)))
                        self.send_header("Cache-Control", "no-store")
                        self.send_header("Access-Control-Allow-Origin", "*")
                        self.send_header("Access-Control-Allow-Headers", "Content-Type")
                        if extra:
                            for k, v in extra.items():
                                self.send_header(k, v)
                        self.end_headers()
                        if body and self.command != "HEAD":
                            self.wfile.write(body)
                    except (BrokenPipeError, ConnectionResetError, OSError):
                        self.close_connection = True

                def _send_json(self, code, obj):
                    self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                               "application/json; charset=utf-8")

                def _read_json(self):
                    length = int(self.headers.get("Content-Length") or 0)
                    if length <= 0 or length > 1024 * 1024:
                        raise ValueError("请求体无效")
                    raw = self.rfile.read(length)
                    self._body_consumed = True
                    return json.loads(raw.decode("utf-8"))

                def _drain_body(self):
                    """丢弃未消费的请求体，保证 HTTP/1.1 长连接可被安全复用。"""
                    try:
                        transfer = (self.headers.get("Transfer-Encoding") or "").lower()
                        if "chunked" in transfer:
                            while True:
                                line = self.rfile.readline(256)
                                if not line:
                                    break
                                chunk_size = int(line.strip().split(b";", 1)[0], 16)
                                if chunk_size == 0:
                                    self.rfile.readline(256)
                                    break
                                left = chunk_size
                                while left > 0:
                                    buf = self.rfile.read(min(left, READ_BUFFER))
                                    if not buf:
                                        raise ValueError("连接中断")
                                    left -= len(buf)
                                self.rfile.read(2)
                        else:
                            left = int(self.headers.get("Content-Length") or 0)
                            if left > 8 * 1024 * 1024:
                                raise ValueError("未消费请求体过大")
                            while left > 0:
                                buf = self.rfile.read(min(left, READ_BUFFER))
                                if not buf:
                                    raise ValueError("连接中断")
                                left -= len(buf)
                        self._body_consumed = True
                    except Exception:
                        self.close_connection = True

                def _stream_body_to(self, fp):
                    """把请求体流式写入文件，兼容 Content-Length 与 chunked 编码。"""
                    transfer = (self.headers.get("Transfer-Encoding") or "").lower()
                    written = 0
                    if "chunked" in transfer:
                        while True:
                            line = self.rfile.readline(256)
                            if not line:
                                raise ValueError("连接中断")
                            size_line = line.strip().split(b";", 1)[0]
                            chunk_size = int(size_line, 16)
                            if chunk_size == 0:
                                # 读完结尾的 CRLF
                                self.rfile.readline(256)
                                break
                            remaining = chunk_size
                            while remaining > 0:
                                data = self.rfile.read(min(remaining, READ_BUFFER))
                                if not data:
                                    raise ValueError("连接中断")
                                fp.write(data)
                                remaining -= len(data)
                                written += len(data)
                            self.rfile.read(2)  # CRLF
                    else:
                        remaining = int(self.headers.get("Content-Length") or 0)
                        if remaining <= 0:
                            raise ValueError("缺少 Content-Length")
                        while remaining > 0:
                            data = self.rfile.read(min(remaining, READ_BUFFER))
                            if not data:
                                raise ValueError("连接中断")
                            fp.write(data)
                            remaining -= len(data)
                            written += len(data)
                    self._body_consumed = True
                    return written

                def do_GET(self):
                    self._handle_get(head=False)

                def do_HEAD(self):
                    self._handle_get(head=True)

                def _handle_get(self, head=False):
                    parsed = urlparse(self.path)
                    path = parsed.path
                    query = parse_qs(parsed.query)
                    if path in ("/", "/index.html"):
                        if server.html_path and os.path.isfile(server.html_path):
                            with open(server.html_path, "rb") as f:
                                self._send(200, f.read(), "text/html; charset=utf-8")
                        else:
                            self._send(200, "<h1>PhoneToPC</h1><p>页面资源缺失</p>",
                                       "text/html; charset=utf-8")
                    elif path == "/favicon.ico":
                        self._send(204)
                    elif path == "/api/info":
                        try:
                            free = shutil.disk_usage(server.save_dir).free
                        except Exception:
                            free = 0
                        folder = os.path.basename(server.save_dir.rstrip("\\/")) or server.save_dir
                        down_folder = (os.path.basename(server.browse_real.rstrip("\\/"))
                                       or server.browse_real)
                        self._send_json(200, {
                            "ok": True,
                            "name": "手机传电脑",
                            "folder": folder,
                            "downloadFolder": down_folder,
                            "freeBytes": free,
                            "chunkSize": CHUNK_SIZE,
                        })
                    elif path == "/api/browse":
                        self._browse(query)
                    elif path == "/api/download":
                        self._download(query, head=head)
                    elif path == "/api/download/progress":
                        self._download_progress(query)
                    elif path == "/api/download/cancel":
                        self._download_cancel(query)
                    else:
                        self._send_json(404, {"ok": False, "error": "页面不存在"})

                def _safe_path(self, rel):
                    """把客户端相对路径解析为浏览根目录内的真实路径，越界则返回 None。"""
                    if rel is None:
                        return None
                    rel = str(rel).replace("\\", "/").strip("/")
                    if "\x00" in rel:
                        return None
                    parts = [p for p in rel.split("/") if p not in ("", ".")]
                    if any(p == ".." for p in parts):
                        return None
                    candidate = os.path.realpath(os.path.join(server.browse_real, *parts))
                    try:
                        if os.path.commonpath([server.browse_real, candidate]) != server.browse_real:
                            return None
                    except ValueError:
                        return None
                    return candidate

                def _rel_path(self, full):
                    rel = os.path.relpath(full, server.browse_real)
                    return "" if rel == "." else rel.replace(os.sep, "/")

                def _browse(self, query):
                    rel = (query.get("path") or [""])[0]
                    full = self._safe_path(rel)
                    if not full or not os.path.isdir(full):
                        self._send_json(404, {"ok": False, "error": "目录不存在或无权访问"})
                        return
                    entries = []
                    try:
                        with os.scandir(full) as it:
                            for entry in it:
                                if entry.name.startswith(".") or entry.name in SKIP_BROWSE_NAMES:
                                    continue
                                try:
                                    # 跳过符号链接 / 目录联接，防止绕过浏览根目录
                                    if entry.is_symlink():
                                        continue
                                    st = entry.stat(follow_symlinks=False)
                                    is_dir = entry.is_dir(follow_symlinks=False)
                                except OSError:
                                    continue
                                entry_rel = self._rel_path(entry.path)
                                entries.append({
                                    "name": entry.name,
                                    "path": entry_rel,
                                    "isDir": is_dir,
                                    "size": 0 if is_dir else st.st_size,
                                    "mtime": int(st.st_mtime),
                                    "kind": "dir" if is_dir else file_kind(entry.name),
                                })
                    except OSError as e:
                        self._send_json(403, {"ok": False, "error": "无法读取目录：%s" % e})
                        return
                    entries.sort(key=lambda x: (0 if x["isDir"] else 1, x["name"].lower()))
                    truncated = len(entries) > MAX_LIST_ENTRIES
                    if truncated:
                        entries = entries[:MAX_LIST_ENTRIES]
                    rel_now = self._rel_path(full)
                    parent_dir = os.path.dirname(rel_now.rstrip("/")) if rel_now else ""
                    self._send_json(200, {
                        "ok": True,
                        "rootName": os.path.basename(server.browse_real.rstrip("\\/"))
                                    or server.browse_real,
                        "path": rel_now,
                        "name": os.path.basename(full) if rel_now else
                                (os.path.basename(server.browse_real.rstrip("\\/"))
                                 or server.browse_real),
                        "parent": parent_dir,
                        "entries": entries,
                        "truncated": truncated,
                    })

                def _download_progress(self, query):
                    tid = (query.get("id") or [""])[0]
                    info = server.task_progress(tid)
                    if info is None:
                        self._send_json(404, {"ok": False, "error": "下载任务不存在"})
                        return
                    info["ok"] = True
                    self._send_json(200, info)

                def _download_cancel(self, query):
                    tid = (query.get("id") or [""])[0]
                    self._send_json(200, {"ok": server.cancel_download(tid)})

                def _download(self, query, head=False):
                    rel = (query.get("path") or [""])[0]
                    full = self._safe_path(rel)
                    if not full or not os.path.isfile(full):
                        self._send_json(404, {"ok": False, "error": "文件不存在或无权访问"})
                        return
                    size = os.path.getsize(full)
                    fname = os.path.basename(full)
                    ascii_name = fname.encode("ascii", "ignore").decode("ascii").replace('"', "")
                    if not ascii_name:
                        ascii_name = "download"
                    disposition = ("attachment; filename=\"%s\"; filename*=UTF-8''%s"
                                   % (ascii_name, quote(fname)))
                    extra = {
                        "Content-Disposition": disposition,
                        "Accept-Ranges": "bytes",
                        "Access-Control-Expose-Headers": "Content-Disposition,Content-Range",
                    }
                    start, end = 0, size - 1
                    status = 200
                    rng = self.headers.get("Range")
                    if rng:
                        m = re.match(r"^bytes=(\d*)-(\d*)$", rng.strip())
                        valid = bool(m and (m.group(1) or m.group(2)))
                        if valid:
                            s_txt, e_txt = m.group(1), m.group(2)
                            if not s_txt:
                                suffix = int(e_txt)
                                if suffix <= 0:
                                    valid = False
                                else:
                                    start = max(0, size - suffix)
                                    end = size - 1
                            else:
                                start = int(s_txt)
                                end = int(e_txt) if e_txt else size - 1
                                if start < 0 or end < start or start >= size:
                                    valid = False
                                else:
                                    end = min(end, size - 1)
                        if not valid or start > end:
                            self._send(416, b"", extra={
                                "Content-Range": "bytes */%d" % size,
                                "Accept-Ranges": "bytes",
                            })
                            return
                        status = 206
                        extra["Content-Range"] = "bytes %d-%d/%d" % (start, end, size)
                    length = max(0, end - start + 1)
                    if head:
                        self.send_response(status)
                        self.send_header("Content-Type", guess_content_type(fname))
                        self.send_header("Content-Length", str(length))
                        self.send_header("Cache-Control", "no-store")
                        self.send_header("Access-Control-Allow-Origin", "*")
                        for k, v in extra.items():
                            self.send_header(k, v)
                        self.end_headers()
                        return
                    try:
                        fp = open(full, "rb")
                    except OSError:
                        self._send_json(404, {"ok": False, "error": "无法读取文件"})
                        return
                    # 前端传入 dlId 时建立进度任务，供页面内实时显示下载百分比
                    dl_id = (query.get("dlId") or [""])[0]
                    task = None
                    if re.match(r"^[A-Za-z0-9_-]{1,40}$", dl_id):
                        server._prune_downloads()
                        task = DownloadTask(dl_id, fname, length)
                        with server.downloads_lock:
                            server.downloads[dl_id] = task
                    self.send_response(status)
                    self.send_header("Content-Type", guess_content_type(fname))
                    self.send_header("Content-Length", str(length))
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Access-Control-Allow-Origin", "*")
                    for k, v in extra.items():
                        self.send_header(k, v)
                    self.end_headers()
                    fp.seek(start)
                    remaining = length
                    sent = 0
                    failed = False
                    while remaining > 0:
                        if task:
                            with task.lock:
                                if task.cancelled:
                                    failed = True
                                    break
                        try:
                            buf = fp.read(min(READ_BUFFER, remaining))
                        except OSError:
                            self.close_connection = True
                            failed = True
                            break
                        if not buf:
                            failed = True
                            break
                        try:
                            self.wfile.write(buf)
                        except (BrokenPipeError, ConnectionResetError, OSError):
                            self.close_connection = True
                            failed = True
                            break
                        remaining -= len(buf)
                        sent += len(buf)
                        if task:
                            with task.lock:
                                task.sent = sent
                                task.updated = time.time()
                    fp.close()
                    if task:
                        with task.lock:
                            if task.cancelled:
                                task.error = "已取消"
                            elif failed or sent < length:
                                task.error = "下载中断"
                            task.done = True
                            task.updated = time.time()
                    if not failed and status == 200 and start == 0:
                        server.emit({"type": "download", "name": fname, "size": size})

                def do_OPTIONS(self):
                    self._send(204, extra={
                        "Access-Control-Allow-Methods": "GET, HEAD, POST, OPTIONS",
                    })

                def do_POST(self):
                    self._body_consumed = False
                    parsed = urlparse(self.path)
                    path = parsed.path
                    query = parse_qs(parsed.query)
                    try:
                        if path == "/api/upload/init":
                            self._init_upload()
                        elif path == "/api/upload/chunk":
                            self._chunk_upload(query)
                        elif path == "/api/upload/complete":
                            self._complete_upload(query)
                        elif path == "/api/upload/cancel":
                            self._cancel_upload(query)
                        else:
                            self._send_json(404, {"ok": False, "error": "接口不存在"})
                    except ValueError as e:
                        self.close_connection = True
                        self._send_json(400, {"ok": False, "error": str(e)})
                    except OSError as e:
                        self.close_connection = True
                        server.emit({"type": "error", "message": "磁盘写入失败：%s" % e})
                        self._send_json(500, {"ok": False, "error": str(e)})
                    except Exception as e:
                        self.close_connection = True
                        self._send_json(500, {"ok": False, "error": str(e)})
                    finally:
                        # 必须消费完请求体，否则复用 HTTP/1.1 长连接时后续请求会错位
                        if not getattr(self, "_body_consumed", False):
                            self._drain_body()

                def _init_upload(self):
                    data = self._read_json()
                    name = safe_filename(data.get("name"))
                    size = int(data.get("size", -1))
                    if size < 0 or size > 1024 ** 4:
                        raise ValueError("文件大小无效")
                    total = max(1, (size + CHUNK_SIZE - 1) // CHUNK_SIZE)
                    if int(data.get("chunks", total)) != total:
                        raise ValueError("分片数量不匹配")
                    with server.sessions_lock:
                        if len(server.sessions) >= MAX_SESSIONS:
                            raise ValueError("同时上传任务过多，请稍后再试")
                        # 清理超过 2 小时未完成的会话
                        now = time.time()
                        for sid in [k for k, v in server.sessions.items()
                                    if now - v.started > 7200]:
                            server._drop_session(sid)
                        session = UploadSession(name, size, total)
                        server.sessions[session.id] = session
                    server.emit({
                        "type": "start",
                        "uploadId": session.id,
                        "name": name,
                        "size": size,
                    })
                    self._send_json(200, {"ok": True, "uploadId": session.id,
                                          "chunkSize": CHUNK_SIZE, "totalChunks": total})

                def _get_session(self, query):
                    sid = (query.get("uploadId") or [""])[0]
                    with server.sessions_lock:
                        session = server.sessions.get(sid)
                    if session is None:
                        raise ValueError("上传会话不存在或已过期，请重新上传")
                    return session

                def _chunk_upload(self, query):
                    session = self._get_session(query)
                    index = int((query.get("index") or ["-1"])[0])
                    if index < 0 or index >= session.total_chunks:
                        raise ValueError("分片序号无效")
                    part_path = os.path.join(session.temp_dir, "%06d.part" % index)
                    expected = min(CHUNK_SIZE, session.size - index * CHUNK_SIZE)
                    with open(part_path, "wb") as fp:
                        written = self._stream_body_to(fp)
                    if written != expected:
                        try:
                            os.remove(part_path)
                        except OSError:
                            pass
                        raise ValueError("分片大小不符（期望 %d，实际 %d）" % (expected, written))
                    with session.lock:
                        if index not in session.chunks:
                            session.chunks.add(index)
                            session.bytes_received += written
                    self._send_json(200, {"ok": True, "received": written})

                def _complete_upload(self, query):
                    session = self._get_session(query)
                    with session.lock:
                        missing = [i for i in range(session.total_chunks) if i not in session.chunks]
                    if missing:
                        raise ValueError("还有 %d 个分片未上传完成" % len(missing))
                    with server.save_lock:
                        target = unique_path(server.save_dir, session.name)
                        tmp_target = target + ".lpart"
                        written = 0
                        try:
                            with open(tmp_target, "wb") as out:
                                for i in range(session.total_chunks):
                                    part_path = os.path.join(session.temp_dir, "%06d.part" % i)
                                    if not os.path.isfile(part_path):
                                        raise ValueError("分片丢失，请重新上传")
                                    with open(part_path, "rb") as inp:
                                        while True:
                                            buf = inp.read(READ_BUFFER)
                                            if not buf:
                                                break
                                            out.write(buf)
                                            written += len(buf)
                            if written != session.size:
                                raise ValueError("文件大小校验失败，请重新上传")
                            os.replace(tmp_target, target)
                        except Exception:
                            try:
                                os.remove(tmp_target)
                            except OSError:
                                pass
                            raise
                    saved_name = os.path.basename(target)
                    elapsed = max(0.1, time.time() - session.started)
                    server._drop_session(session.id)
                    server.emit({
                        "type": "done",
                        "uploadId": session.id,
                        "name": saved_name,
                        "size": session.size,
                        "path": target,
                        "speed": session.size / elapsed,
                    })
                    self._send_json(200, {
                        "ok": True,
                        "savedName": saved_name,
                        "size": session.size,
                        "folder": server.save_dir,
                    })

                def _cancel_upload(self, query):
                    sid = (query.get("uploadId") or [""])[0]
                    server._drop_session(sid)
                    self._send_json(200, {"ok": True})

            try:
                httpd = ThreadingHTTPServer(("0.0.0.0", self.port), Handler)
                httpd.daemon_threads = True
            except OSError as e:
                return False, "端口 %d 启动失败：%s（可尝试更换端口）" % (self.port, e)

            self.httpd = httpd
            self.port = httpd.server_address[1]
            self.thread = threading.Thread(target=httpd.serve_forever, name="TransferHTTP")
            self.thread.daemon = True
            self.thread.start()
            return True, "服务已启动"

    def _drop_session(self, sid):
        with self.sessions_lock:
            session = self.sessions.pop(sid, None)
        if session:
            shutil.rmtree(session.temp_dir, ignore_errors=True)

    def _prune_downloads(self):
        """清理已完成或超时的下载进度任务，避免长时间运行累积。"""
        now = time.time()
        with self.downloads_lock:
            stale = [k for k, v in self.downloads.items()
                     if (v.done and now - v.updated > 600)
                     or (not v.done and now - v.updated > 3600)]
            for k in stale:
                self.downloads.pop(k, None)
            while len(self.downloads) > 200:
                self.downloads.pop(next(iter(self.downloads)), None)

    def task_progress(self, task_id):
        self._prune_downloads()
        with self.downloads_lock:
            task = self.downloads.get(task_id)
        if task is None:
            return None
        with task.lock:
            elapsed = max(0.1, time.time() - task.started)
            speed = 0 if task.done else (task.sent / elapsed)
            return {
                "id": task.id,
                "name": task.name,
                "size": task.size,
                "sent": task.sent,
                "done": task.done,
                "error": task.error,
                "cancelled": task.cancelled,
                "speed": speed,
            }

    def cancel_download(self, task_id):
        with self.downloads_lock:
            task = self.downloads.get(task_id)
        if task is None:
            return False
        with task.lock:
            task.cancelled = True
            task.updated = time.time()
        return True

    def _cleanup_stale_temp(self):
        """启动时清理上次残留的分片临时目录。"""
        if not os.path.isdir(TEMP_ROOT):
            return
        for name in os.listdir(TEMP_ROOT):
            path = os.path.join(TEMP_ROOT, name)
            if os.path.isdir(path):
                shutil.rmtree(path, ignore_errors=True)

    def stop(self):
        with self._lock:
            httpd = self.httpd
            if httpd is None:
                return
            self.httpd = None
            with self.sessions_lock:
                sids = list(self.sessions.keys())
            for sid in sids:
                self._drop_session(sid)
            try:
                httpd.shutdown()
                httpd.server_close()
            except Exception:
                pass
            if self.thread:
                self.thread.join(timeout=2)
            self.thread = None

    @property
    def running(self):
        return self.httpd is not None

    def addresses(self):
        ips = get_lan_ips()
        return ["http://%s:%d" % (ip, self.port) for ip in ips]
