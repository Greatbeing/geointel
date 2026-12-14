"""预览服务器：把 docs/ 挂在 /geointel/ 下，复刻线上子目录环境。

为什么要多这一层：别名页用的是相对路径（../index.html 之类），
挂到根目录预览时看不出来对不对——只有发布在 https://host/geointel/
这种子路径下，相对路径的正误才会暴露。线上就是这么挂的。
"""

from __future__ import annotations

import http.server
import os
import socketserver
import sys
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PORT = int(os.environ.get("PREVIEW_PORT", "8040"))


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(ROOT), **kw)

    def translate_path(self, path: str) -> str:
        # /geointel/xxx -> docs/xxx
        # 必须自己 unquote：基类会解码，但这里整个方法被覆盖了，中文文件名
        # （kb/新加坡金融管理局.html）不解码就永远比不到文件，一律 404。
        clean = urllib.parse.unquote(path.split("?", maxsplit=1)[0])
        if clean.startswith("/geointel"):
            clean = clean[len("/geointel") :] or "/"
        return str(ROOT / clean.lstrip("/"))

    def do_GET(self) -> None:
        # 入口页只在内存里生成：不要往 docs/ 里写文件，那是渲染产物目录，
        # 多一个文件就会被死链检查当成站点页面（第一版就这么踩了）。
        if self.path.split("?")[0] in ("/", ""):
            body = INDEX.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()

    def log_message(self, fmt, *args):  # 安静一点
        sys.stderr.write("%s\n" % (fmt % args))


INDEX = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>预览入口</title>
<style>body{{font:16px/1.8 -apple-system,"Noto Sans SC",sans-serif;max-width:38rem;
margin:4rem auto;padding:0 1.5rem;color:#1d1d1b}}
a{{color:#9b2c1f}}code{{background:#eee;padding:.1em .3em}}</style></head>
<body><h1>预览入口</h1>
<p>站点挂在 <code>/geointel/</code> 子目录下，和线上一致。</p>
<p><a href="/geointel/index.html">→ 打开 v2 站点</a></p>
<p>旧地址别名：<a href="/geointel/calibration.html">calibration</a> ·
<a href="/geointel/decisions.html">decisions</a> ·
<a href="/geointel/track-record.html">track-record</a> ·
<a href="/geointel/methodology.html">methodology</a> ·
<a href="/geointel/macro.html">macro</a> ·
<a href="/geointel/macro-weekly/index.html">macro-weekly</a></p>
</body></html>
"""


def main() -> int:
    socketserver.TCPServer.allow_reuse_address = True
    with socketserver.TCPServer(("0.0.0.0", PORT), Handler) as httpd:
        print(f"serving {ROOT} at http://0.0.0.0:{PORT}/geointel/", flush=True)
        httpd.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
