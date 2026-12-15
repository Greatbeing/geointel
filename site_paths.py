"""site_paths.py — 站内链接前缀的唯一处理处。

GitHub Pages 项目页的根在 /geointel/，站内链接必须以它开头，
否则会串到个人主页根目录。BASE 可用 GEOINTEL_BASE 覆盖（本地预览用）。
"""
import os

# GitHub Pages 项目页根在 /geointel/，链接必须以它开头，否则会串到个人主页根目录。
BASE = os.environ.get("GEOINTEL_BASE", "/geointel")


def href(path):
    """站内链接：只负责拼 BASE 前缀，不改路径本身。"""
    return BASE + path
