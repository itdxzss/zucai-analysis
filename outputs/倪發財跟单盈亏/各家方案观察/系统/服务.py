"""本地网页服务。

    python3 -B 系统/服务.py           # 起服务并打开浏览器
    python3 -B 系统/服务.py --端口 8848

只看本机，不对外网开放。关掉终端里的进程就停。
"""
import argparse
import json
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse, parse_qs

SYS = Path(__file__).resolve().parent
sys.path.insert(0, str(SYS))

import 取数                                     # noqa: E402
from 导入 import connect                        # noqa: E402

WEB = SYS / "web"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *a):            # 别刷屏
        pass

    def _send(self, code, body, ctype):
        data = body.encode() if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False, default=str),
                   "application/json; charset=utf-8")

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        path = unquote(u.path)
        try:
            if path in ("/", "/index.html"):
                return self._send(200, (WEB / "index.html").read_bytes(),
                                  "text/html; charset=utf-8")
            con = connect()
            try:
                if path == "/api/overview":
                    return self._json(取数.overview(con))
                if path == "/api/source":
                    name = (q.get("name") or [""])[0]
                    d = 取数.source_detail(con, name)
                    return self._json(d or {"error": "没有这家"}, 200 if d else 404)
                if path == "/api/day":
                    d = (q.get("date") or 取数.day_list(con)[:1] or [None])[0]
                    return self._json(取数.day_view(con, d) if d
                                      else {"error": "库里还没有当期收单"})
                if path == "/api/days":
                    return self._json(取数.day_list(con))
            finally:
                con.close()
            self._send(404, "not found", "text/plain; charset=utf-8")
        except Exception as e:                  # 页面要能看到错误，别只留白
            self._json({"error": f"{type(e).__name__}: {e}"}, 500)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--端口", "--port", dest="port", type=int, default=8765)
    ap.add_argument("--不打开", action="store_true")
    a = ap.parse_args()

    from 导入 import DB
    if not DB.exists():
        raise SystemExit(f"还没有库文件 {DB.name}。先跑一次：\n"
                         f"  python3 -B 系统/导入.py")
    connect().close()                           # 先探一下库在不在
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), Handler)
    url = f"http://127.0.0.1:{a.port}/"
    print(f"方案库看板已启动：{url}")
    print("按 Ctrl-C 停止。")
    if not a.不打开:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止。")


if __name__ == "__main__":
    main()
