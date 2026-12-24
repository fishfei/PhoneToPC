# -*- coding: utf-8 -*-
"""传输服务回归测试（仅依赖 Python 标准库）。"""
import hashlib
import http.client
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from urllib.parse import quote

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))
from server import CHUNK_SIZE, TransferServer  # noqa: E402


class TransferServerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="phonetopc_test_")
        self.save_dir = os.path.join(self.tmp, "recv")
        self.events = []
        self.srv = TransferServer(self.save_dir, 0, on_event=self.events.append,
                                  html_path=os.path.join(ROOT, "app", "web", "index.html"))
        ok, msg = self.srv.start()
        self.assertTrue(ok, msg)
        self.port = self.srv.port

    def tearDown(self):
        self.srv.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _req(self, conn, path, data=None, headers=None):
        conn.request("POST" if data is not None else "GET", path,
                     body=data, headers=headers or {})
        resp = conn.getresponse()
        return resp.status, resp.read()

    def _upload(self, conn, name, payload):
        cs = CHUNK_SIZE
        size = len(payload)
        total = max(1, (size + cs - 1) // cs)
        st, body = self._req(conn, "/api/upload/init",
                             json.dumps({"name": name, "size": size, "chunks": total}).encode("utf-8"),
                             {"Content-Type": "application/json"})
        self.assertEqual(st, 200, body)
        uid = json.loads(body.decode("utf-8"))["uploadId"]
        for i in range(total):
            st, body = self._req(conn, "/api/upload/chunk?uploadId=%s&index=%d" % (uid, i),
                                 payload[i * cs:(i + 1) * cs])
            self.assertEqual(st, 200, body)
        st, body = self._req(conn, "/api/upload/complete?uploadId=" + uid,
                             b"{}", {"Content-Type": "application/json"})
        self.assertEqual(st, 200, body)
        res = json.loads(body.decode("utf-8"))
        full = os.path.join(res["folder"], res["savedName"])
        with open(full, "rb") as fp:
            self.assertEqual(hashlib.md5(fp.read()).digest(),
                             hashlib.md5(payload).digest())
        return res

    def test_keepalive_multiple_files(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        try:
            st, html = self._req(conn, "/")
            self.assertEqual(st, 200)
            self.assertIn("MAX_CONCURRENT = Infinity".encode("utf-8"), html)
            for i in range(6):
                payload = os.urandom(1024 * (i + 1))
                self._upload(conn, "photo_%d.jpg" % i, payload)
        finally:
            conn.close()
        self.assertEqual(sum(1 for e in self.events if e["type"] == "done"), 6)

    def test_parallel_mixed_files(self):
        n = 10
        payloads = {i: os.urandom(1024 * (i + 1)) for i in range(n)}
        results, errors = {}, []
        barrier = threading.Barrier(n)

        def worker(i):
            conn = None
            try:
                barrier.wait()
                conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
                name = "IMG_%02d.heic" % i if i % 2 == 0 else "VID_%02d.mp4" % i
                results[i] = self._upload(conn, name, payloads[i])["savedName"]
            except Exception as e:
                errors.append(repr(e))
            finally:
                if conn:
                    conn.close()

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(n)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        self.assertEqual(len(set(results.values())), n)

    def test_cancel_cleans_temp(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            st, body = self._req(conn, "/api/upload/init",
                                 json.dumps({"name": "cancel.bin", "size": 10, "chunks": 1}).encode(),
                                 {"Content-Type": "application/json"})
            uid = json.loads(body.decode())["uploadId"]
            st, _ = self._req(conn, "/api/upload/cancel?uploadId=" + uid, b"{}")
            self.assertEqual(st, 200)
            self.assertFalse(os.path.exists(os.path.join(self.save_dir, "cancel.bin")))
        finally:
            conn.close()

    def test_page_is_local_only(self):
        with open(os.path.join(ROOT, "app", "web", "index.html"), encoding="utf-8") as fp:
            html = fp.read()
        self.assertNotIn("<script src=", html)
        self.assertNotIn("<link rel=", html)
        self.assertNotIn("https://", html)
        self.assertNotIn("http://", html)


class BrowseDownloadTest(unittest.TestCase):
    """手机端浏览电脑目录并下载文件（含 Range 与目录边界）的回归测试。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="phonetopc_dl_")
        self.save_dir = os.path.join(self.tmp, "recv")
        self.share_dir = os.path.join(self.tmp, "剪辑输出")
        os.makedirs(self.share_dir)
        self.srv = TransferServer(self.save_dir, 0, html_path=os.path.join(ROOT, "app", "web", "index.html"),
                                  browse_dir=self.share_dir)
        ok, msg = self.srv.start()
        self.assertTrue(ok, msg)
        self.port = self.srv.port

    def tearDown(self):
        self.srv.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _req(self, method, path, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        try:
            conn.request(method, path, headers=headers or {})
            resp = conn.getresponse()
            return resp.status, dict(resp.getheaders()), resp.read()
        finally:
            conn.close()

    def test_browse_and_download_with_range(self):
        movie = b"0123456789" * 100  # 1000 bytes
        with open(os.path.join(self.share_dir, "成片.mp4"), "wb") as fp:
            fp.write(movie)
        sub = os.path.join(self.share_dir, "分镜")
        os.makedirs(sub)
        with open(os.path.join(sub, "clip.mov"), "wb") as fp:
            fp.write(b"clip-bytes")

        st, _, body = self._req("GET", "/api/info")
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(body.decode())["downloadFolder"], "剪辑输出")

        st, _, body = self._req("GET", "/api/browse")
        self.assertEqual(st, 200)
        d = json.loads(body.decode())
        names = [e["name"] for e in d["entries"]]
        self.assertEqual(names, ["分镜", "成片.mp4"])
        self.assertTrue(d["entries"][0]["isDir"])
        self.assertEqual(d["entries"][1]["kind"], "video")
        self.assertEqual(d["path"], "")

        st, _, body = self._req("GET", "/api/browse?path=" + quote("分镜"))
        self.assertEqual(st, 200)
        d = json.loads(body.decode())
        self.assertEqual(d["path"], "分镜")
        self.assertEqual(d["parent"], "")
        self.assertEqual([e["name"] for e in d["entries"]], ["clip.mov"])

        st, hdrs, body = self._req("GET", "/api/download?path=" + quote("成片.mp4"))
        self.assertEqual(st, 200)
        self.assertEqual(body, movie)
        self.assertEqual(hdrs["Content-Type"], "video/mp4")
        self.assertIn("filename*=UTF-8''", hdrs["Content-Disposition"])
        self.assertEqual(hdrs["Accept-Ranges"], "bytes")

        st, hdrs, body = self._req("GET", "/api/download?path=" + quote("成片.mp4"),
                                   {"Range": "bytes=10-19"})
        self.assertEqual(st, 206)
        self.assertEqual(body, movie[10:20])
        self.assertEqual(hdrs["Content-Range"], "bytes 10-19/1000")

        st, hdrs, body = self._req("HEAD", "/api/download?path=" + quote("成片.mp4"))
        self.assertEqual(st, 200)
        self.assertEqual(body, b"")
        self.assertEqual(hdrs["Content-Length"], "1000")

        st, hdrs, body = self._req("GET", "/api/download?path=" + quote("成片.mp4"),
                                   {"Range": "bytes=9999-"})
        self.assertEqual(st, 416)

    def test_browse_blocks_traversal_and_symlinks(self):
        outside = os.path.join(self.tmp, "secret.txt")
        with open(outside, "wb") as fp:
            fp.write(b"private")
        with open(os.path.join(self.share_dir, "ok.txt"), "wb") as fp:
            fp.write(b"public")
        link = os.path.join(self.share_dir, "secret_link.txt")
        try:
            os.symlink(outside, link)
        except (OSError, NotImplementedError):
            link = None

        st, _, body = self._req("GET", "/api/browse?path=../")
        self.assertEqual(st, 404)
        st, _, body = self._req("GET", "/api/download?path=../secret.txt")
        self.assertEqual(st, 404)
        st, _, body = self._req("GET", "/api/browse?path=..%2F")
        self.assertEqual(st, 404)

        st, _, body = self._req("GET", "/api/browse")
        names = [e["name"] for e in json.loads(body.decode())["entries"]]
        self.assertEqual(names, ["ok.txt"])
        if link:
            st, _, _ = self._req("GET", "/api/download?path=secret_link.txt")
            self.assertEqual(st, 404)

    def test_download_progress(self):
        payload = os.urandom(4 * 1024 * 1024)
        name = "成片大视频.mp4"
        with open(os.path.join(self.share_dir, name), "wb") as fp:
            fp.write(payload)
        tid = "dlTask01"
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        try:
            conn.request("GET", "/api/download?path=" + quote(name) + "&dlId=" + tid)
            resp = conn.getresponse()
            self.assertEqual(resp.status, 200)
            # 不立即读完响应体，验证服务端发送过程中即可读到实时进度
            partial = None
            deadline = time.time() + 8
            while time.time() < deadline:
                st, _, body = self._req("GET", "/api/download/progress?id=" + tid)
                self.assertEqual(st, 200)
                d = json.loads(body.decode())
                self.assertEqual(d["name"], name)
                self.assertEqual(d["size"], len(payload))
                if 0 < d["sent"] < len(payload) and not d["done"]:
                    partial = d
                    break
                if d["done"]:
                    break
                time.sleep(0.02)
            self.assertIsNotNone(partial, "下载过程中应能读到未完成的实时进度")
            self.assertEqual(resp.read(), payload)
        finally:
            conn.close()
        st, _, body = self._req("GET", "/api/download/progress?id=" + tid)
        d = json.loads(body.decode())
        self.assertTrue(d["ok"] and d["done"])
        self.assertEqual(d["sent"], len(payload))
        self.assertEqual(d["error"], "")
        st, _, _ = self._req("GET", "/api/download/progress?id=bad!id")
        self.assertEqual(st, 404)
        st, _, body = self._req("GET", "/api/download/cancel?id=no-such-task")
        self.assertEqual(st, 200)
        self.assertFalse(json.loads(body.decode())["ok"])


if __name__ == "__main__":
    unittest.main()
