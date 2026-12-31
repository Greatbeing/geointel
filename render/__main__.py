"""python -m render -- 生成 docs/ 静态站（原 `python3 render.py` 的入口）。"""
import sys

from render import build, exit_code


def main():
    # 退出码是契约：死链意味着有页面把读者送到 404，这不该是一个「成功」的渲染。
    # 用 3 而不是 1，便于和「渲染本身崩了」区分。
    summary = build()
    print(summary)
    if summary.get("dead_links"):
        print("render: %d 处站内死链，例如 %s"
              % (summary["dead_links"], summary["dead_samples"]), file=sys.stderr)
    return exit_code(summary)


if __name__ == "__main__":
    sys.exit(main())
