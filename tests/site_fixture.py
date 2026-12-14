#!/usr/bin/env python3
"""Fixed-fixture site builder for CI and tests.

CI 先在临时目录用 tests/fixtures/sitegen/out 跑一遍 render.py，再把
GEOINTEL_SITE_DIR / GEOINTEL_OUT_DIR 交给测试，确保站点相关断言针对
「这次新生成的 docs」执行，而不是因为仓库里没有 docs/ 就跳过。
本地没有 docs/ 时，测试也会调用这里按同样方式生成一份缓存站点。
"""
import argparse
import atexit
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURE_OUT = os.path.join(ROOT, "tests", "fixtures", "sitegen", "out")
_cache = {}


def build_fixture_site(base_dir=None):
    """把固定 fixtures 复制到临时目录并跑 render.py；返回 (site_dir, out_dir)。"""
    base = base_dir or tempfile.mkdtemp(prefix="geointel-fixture-site-")
    out = os.path.join(base, "out")
    site = os.path.join(base, "docs")
    if os.path.isdir(out):
        shutil.rmtree(out)
    shutil.copytree(FIXTURE_OUT, out)
    env = os.environ.copy()
    env["GEOINTEL_OUT_DIR"] = out
    env["GEOINTEL_SITE_DIR"] = site
    # 用一次性空库，避免本机 data/intel.db 的实时内容影响回归输出
    env["GEOINTEL_DB"] = os.path.join(base, "fixture.db")
    subprocess.run([sys.executable, "render.py"], cwd=ROOT, env=env,
                   check=True, capture_output=True, text=True)
    return site, out


def _build_cached():
    if "dirs" not in _cache:
        base = tempfile.mkdtemp(prefix="geointel-fixture-site-")
        atexit.register(shutil.rmtree, base, True)
        _cache["dirs"] = build_fixture_site(base)
    return _cache["dirs"]


def _repo_docs():
    docs = os.path.join(ROOT, "docs")
    return docs if os.path.exists(os.path.join(docs, "index.html")) else None


def site_dir():
    """测试要检查的站点目录：显式环境变量 > 仓库 docs/ > 按 fixtures 现场生成。"""
    env = os.environ.get("GEOINTEL_SITE_DIR")
    if env:
        return env
    docs = _repo_docs()
    return docs or _build_cached()[0]


def out_dir():
    """与 site_dir() 对应的 out/（页面范围断言要拿同一批源文件比较）。"""
    env = os.environ.get("GEOINTEL_OUT_DIR")
    if env:
        return env
    site_env = os.environ.get("GEOINTEL_SITE_DIR")
    if site_env:
        # 约定布局：<base>/docs + <base>/out
        return os.path.join(os.path.dirname(site_env.rstrip("/")), "out")
    if _repo_docs():
        return os.path.join(ROOT, "out")
    return _build_cached()[1]


def emit_env(path):
    site, out = build_fixture_site()
    with open(path, "a", encoding="utf-8") as f:
        f.write("GEOINTEL_SITE_DIR=%s\n" % site)
        f.write("GEOINTEL_OUT_DIR=%s\n" % out)
    print("fixture site: %s" % site)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Build a fixed-fixture rendered site")
    ap.add_argument("--emit-env", help="把 GEOINTEL_SITE_DIR / GEOINTEL_OUT_DIR 追加到该文件")
    args = ap.parse_args(argv)
    if args.emit_env:
        emit_env(args.emit_env)
        return 0
    site, _out = build_fixture_site()
    print(site)
    return 0


if __name__ == "__main__":
    sys.exit(main())
