"""站内检索索引：纯静态 search.json + 浏览器端过滤（零第三方 JS）。

移植自 v1 `search_index.py`，保留其关键取舍：
- 正文只留前 1200 字、词条上限 250（v1 注释：曾因 6000 字 × 全站条目让 search.json 超 1MB）
- 中文额外发 bigram，让「出口管制」能命中更长的连续文本
- 去掉 Google News 标题尾部的「 - 发布方」
"""

from __future__ import annotations

import json
import re
import urllib.parse
from pathlib import Path
from typing import Any

STOP = {
    "的",
    "了",
    "和",
    "与",
    "或",
    "在",
    "是",
    "对",
    "及",
    "其",
    "把",
    "被",
    "从",
    "到",
    "为",
    "以",
    "也",
    "都",
    "而",
    "并",
    "等",
    "中",
    "上",
    "下",
    "个",
    "这",
    "那",
    "有",
    "不",
    "之",
    "所",
    "将",
}
_PUB_RE = re.compile(r"\s+[-–|]\s+([^-–|]{2,60})$")
_OPS_RE = re.compile(r"(?m)^(统计窗口|源状态|抓取状态|覆盖率).*$")
MAX_BODY = 1200
MAX_TOKENS = 250


def tokens(text: str) -> set[str]:
    out: list[str] = []
    for w in re.findall(r"[a-z0-9][a-z0-9\-]{1,}|[\u4e00-\u9fff]{2,}", (text or "").lower()):
        if w in STOP:
            continue
        # CJK 额外发 bigram：查询「出口管制」能命中更长的连续文本
        if "\u4e00" <= w[0] <= "\u9fff" and len(w) > 2:
            out += [w[i : i + 2] for i in range(len(w) - 1)]
        out.append(w)
    return set(out)


def strip_md(text: str) -> str:
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"^\|.*$", " ", text, flags=re.M)
    text = _OPS_RE.sub(" ", text)  # 运维行不进索引
    text = re.sub(r"[#>*_`~]", " ", text)
    text = re.sub(r"(?m)^\s*[-*+]\s+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def clean_title(title: str) -> tuple[str, str]:
    t = (title or "").strip()
    m = _PUB_RE.search(t)
    if m:
        return t[: m.start()].strip(), m.group(1).strip()
    return t, ""


def source_of(url: str, publisher: str = "") -> str:
    if publisher:
        return publisher
    try:
        host = urllib.parse.urlparse(url or "").hostname or ""
    except ValueError:
        return ""
    return "" if host in ("news.google.com",) or not host else host


def build_index(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """entries: [{title, kicker, url, date, text}] → 紧凑索引记录。"""
    out: list[dict[str, Any]] = []
    for e in entries:
        body = strip_md(str(e.get("text", "")))[:MAX_BODY]
        title, pub = clean_title(str(e.get("title", "")))
        out.append(
            {
                "t": title,
                "k": e.get("kicker", ""),
                "u": e.get("url", ""),
                "d": e.get("date", ""),
                "x": body,
                "s": source_of(str(e.get("url", "")), pub),
                "tok": sorted(tokens(title + " " + body))[:MAX_TOKENS],
            }
        )
    return out


SEARCH_JS = r"""
const $=id=>document.getElementById(id);
const esc=s=>String(s??'').replace(/[&<>"]/g,
  c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
let data=[], filt='', limit=20;
function hl(s,q){ if(!q) return esc(s); const e=esc(s);
  return e.replace(new RegExp('('+q.replace(/[.*+?^${}()|[\]\\]/g,'\\$&')+')','gi'),
                   '<mark>$1</mark>'); }
function score(rec,q){ const toks=q.toLowerCase().split(/\s+/).filter(Boolean);
  let s=0; for(const t of toks){ if(!t) continue;
    if(rec.t.toLowerCase().includes(t)) s+=5;
    if(rec.tok.includes(t)) s+=3;
    if(rec.x.toLowerCase().includes(t)) s+=1; }
  return s; }
function render(){
  const q=filt.trim(), res=$('res');
  const hits = q ? data.map(r=>[score(r,q),r]).filter(([s])=>s>0)
                 .sort((a,b)=>b[0]-a[0]).map(([,r])=>r) : data.slice(0,limit);
  $('hint').textContent = q ? (hits.length?`找到 ${hits.length} 条`:'没有匹配结果')
                            : `共 ${data.length} 条，输入关键词开始检索`;
  res.innerHTML = hits.slice(0,limit).map(r=>`<div class="sr-item">
    <div class="sr-meta"><span class="sr-kick">${esc(r.k)}</span>
    <span>${esc(r.d)}</span><span class="sr-src">${esc(r.s)}</span></div>
    <p class="sr-title"><a href="${esc(r.u)}">${hl(r.t,q)}</a></p>
    <p class="sr-snip">${hl(r.x.slice(0,240),q)}</p></div>`).join('');
  const more=$('more'); more.hidden = hits.length<=limit;
  more.textContent = `显示更多（还有 ${Math.max(0,hits.length-limit)} 条）`;
}
$('q').addEventListener('input',e=>{filt=e.target.value;render()});
$('more').addEventListener('click',()=>{limit+=20;render()});
fetch('search.json').then(r=>r.json()).then(d=>{data=d;render()})
  .catch(()=>{$('hint').textContent='检索索引未生成';});
"""


def write_search(out_dir: Path, entries: list[dict[str, Any]]) -> dict[str, Any]:
    """写 search.json + search.html。返回统计。"""
    index = build_index(entries)
    out_dir.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(index, ensure_ascii=False, separators=(",", ":"))
    (out_dir / "search.json").write_text(payload, encoding="utf-8")
    return {"entries": len(index), "bytes": len(payload.encode("utf-8"))}
