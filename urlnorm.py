"""urlnorm.py — URL 规范化的唯一实现。

## 为什么要统一

原来有两份：`collect.canonical()` 与 `digest._canon_url()`。两者都去跟踪参数、
去尾斜杠、小写域名，但**空 path 的处理不同**：collect 保持空，digest 补成 `/`。
同一批 URL 两套键，判重口径不一致，而且两边各自演进了很久没人发现。

（另外实测澄清一件事：`urlsplit` **本身就会把 scheme 小写**，所以旧 digest 里
那句 `.lower()` 是空操作，两边的真实差异只有空 path 一处。别再假设 scheme 大小写
是个差异点。）

## 为什么不直接选一份

`collect.canonical()` 的输出决定了条目 id（`sha1(canonical(link))`），
**行为必须逐字节稳定**：改一点，历史条目会和新条目算出不同 id，同一篇新闻入库两次。
而 digest 那侧只用于单轮内判重，没有持久化负担。

所以差异做成**显式参数**，默认值与 collect 完全一致：

    canonical(u)                    # collect 用：id 稳定
    canonical(u, root_path=True)    # digest 用：空 path 补成 /

`tests/test_urlnorm.py` 用差分测试钉住「默认模式与旧 collect 实现逐字符相同」。
"""
import urllib.parse

# 跟踪参数：命中即剔除。注意 "ref=" 带等号是历史遗留写法——
# 判定用 startswith，所以 "ref=" 实际只能匹配到以 "ref=" 开头的键，
# 而 parse_qsl 已经把键值分开，因此这条永远不生效。保留是为了不改历史行为
# （collect 侧的 id 依赖它），新代码请往 TRACKING 里加不带等号的项。
TRACKING = ("utm_", "fbclid", "gclid", "ref=", "cmpid", "ocid")


def _drop_tracking(query):
    return [(k, v) for k, v in urllib.parse.parse_qsl(query)
            if not any(k.lower().startswith(t) or k.lower() == t for t in TRACKING)]


def canonical(url, *, root_path=False):
    """规范化 URL。

    默认参数下的输出与旧 `collect.canonical()` 逐字符相同（差分测试保证）。
    `root_path=True` 时把空 path 补成 `/`，供 digest 侧的判重使用。
    解析失败时返回 `url.lower()`，与旧 digest 实现一致。

    注意 scheme 不需要手动小写：`urlsplit` 已经做了。
    """
    if not url:
        return ""
    url = url.strip()
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        return url.lower()
    path = parts.path.rstrip("/")
    if root_path and not path:
        path = "/"
    return urllib.parse.urlunsplit(
        (parts.scheme, parts.netloc.lower(), path,
         urllib.parse.urlencode(_drop_tracking(parts.query)), ""))