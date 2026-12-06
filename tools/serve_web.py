"""
체험판을 이 컴퓨터에서 띄워 보기 (Vercel 없이): web/public 정적 파일 + /api/process 함수

실행: python tools/serve_web.py [포트=8100]  →  http://localhost:8100
"""
import importlib.util
import os
import sys
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PUBLIC = os.path.join(ROOT, "web", "public")
spec = importlib.util.spec_from_file_location("web_process", os.path.join(ROOT, "web", "api", "process.py"))
proc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(proc)


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=PUBLIC, **kw)

    def log_message(self, *a):
        pass

    def do_POST(self):
        if self.path.startswith("/api/process"):
            return proc.handler.do_POST(self)
        self.send_error(404)

    _send = proc.handler._send


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8100
    print(f"체험판 → http://localhost:{port}")
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
