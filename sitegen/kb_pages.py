"""知识库页面与全站检索索引：建站末段的 KB 入口与 search.json 生成。"""
import os


def build_kb_and_search(entries, *, write, page, href, site_dir, css, wordmark):
    """写知识库页（含空库兜底）与检索索引，返回 kb 页面名集合。

    write/page/href 由 render 门面注入，保持原有 SITE/环境覆盖行为不变。
    """
    import kb
    kb_search, kb_names, _links = kb.build_site(write, page, href)
    entries = list(entries) + list(kb_search)
    # 空库保护下 kb.py 不会写 kb.html；全新环境首次建站时补一个空态入口，
    # 否则页脚 /kb.html 会 404，发布闸门也会因缺关键入口而拒绝发布。
    if not os.path.exists(os.path.join(site_dir, "kb.html")):
        write("kb.html", page("知识库", "术语 · 主题框架 · 机构 · 指标",
                              '<p class="lede">知识库还没有词条。</p>', "kb", big=False))
    import search_index
    nav = "".join('<a href="%s">%s</a>' % (href(pp), ll) for ll, pp in
                  (("简报", "/index.html"), ("区域宏观研究", "/macro.html"),
                   ("主线", "/pillars.html"),
                   ("决策备忘录", "/decisions.html"),
                   ("战绩", "/track-record.html"),
                   ("检索", "/search.html")))
    nav += '<a class="lang-switch" href="%s">EN</a>' % href("/en/")
    search_index.write_search(site_dir, entries, css, href("/index.html"), wordmark, nav)
    return kb_names
