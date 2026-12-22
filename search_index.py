"""Build a client-side search index for the static site (std-lib only).

Writes docs/search.json: [{t: title, k: kicker, u: url, d: date, x: text, s: source, tok: [...]}]
and a docs/search.html page that filters it in the browser. No server,
no third-party JS. Rebuilt by render.py on every run.
"""
import csp
import html
import jsonio
import os
import re
import urllib.parse

STOP = set("的 了 和 与 或 在 是 对 及 其 把 被 从 到 为 以 也 都 而 并 等 中 上 下 个 这 那 有 不 之 所 将 并".split())
_PUB_RE = re.compile(r"\s+[-–|]\s+([^-–|]{2,60})$")


def tokens(text):
    out = []
    for w in re.findall(r"[a-z0-9][a-z0-9\-]{1,}|[\u4e00-\u9fff]{2,}", (text or "").lower()):
        if w in STOP:
            continue
        # CJK: also emit bigrams so a query like "出口管制" matches a longer run
        if "\u4e00" <= w[0] <= "\u9fff" and len(w) > 2:
            out += [w[i:i + 2] for i in range(len(w) - 1)]
        out.append(w)
    return set(out)


def strip_md(text):
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"^\|.*$", " ", text, flags=re.M)
    # 运维行不进摘要（统计窗口/源状态等是生成流程残留，页面本身也不显示）
    text = re.sub(r"(?m)^(统计窗口|源状态|抓取状态|覆盖率).*$", " ", text)
    # 只删 markdown 符号；连字符保留——旧写法把 2026-12-11 删成「2026 12 11」、把带连字符的词拆开
    text = re.sub(r"[#>*_`~]", " ", text)
    text = re.sub(r"(?m)^\s*[-*+]\s+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def clean_title(title):
    """去掉 Google News 标题尾部的「 - 发布方」；返回 (干净标题, 发布方)。"""
    t = (title or "").strip()
    m = _PUB_RE.search(t)
    if m:
        return t[:m.start()].strip(), m.group(1).strip()
    return t, ""


def source_of(url, publisher=""):
    if publisher:
        return publisher
    try:
        host = urllib.parse.urlparse(url or "").hostname or ""
    except ValueError:
        return ""
    return "" if host in ("news.google.com",) or not host else host


def build_index(entries):
    """entries: iterable of dict(title, kicker, url, date, text)。"""
    out = []
    for e in entries:
        # 索引体积控制：正文只留前 1200 字供片段展示，词条上限 250。
        # （此前 6000 字 × 全站条目让 search.json 超过 1 MB，检索页首屏要全量下载）
        body = strip_md(e.get("text", ""))[:1200]
        title, pub = clean_title(e.get("title", ""))
        out.append({"t": title, "k": e.get("kicker", ""), "u": e["url"],
                    "d": e.get("date", ""), "x": body,
                    "s": source_of(e.get("url", ""), pub),
                    "tok": sorted(tokens(e["title"] + " " + body))[:250]})
    return out


PAGE = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" content="__CSP__"><title>检索 · geointel</title>\n<meta name=\"description\" content=\"全站检索：每日简报、决策备忘、告警与知识库词条的全文与关键词检索。\">
<style>__CSS__
/* 搜索结果：卡片式（类别 + 日期 / 标题 / 高亮摘要 / 来源），纯 CSS + 原生 JS */
.sr-q{width:100%;font:inherit;font-size:18px;padding:12px 14px;margin:14px 0 6px;border:1px solid var(--rule-2);background:var(--paper);color:var(--ink);border-radius:0}
.sr-q:focus{outline:2px solid var(--accent);outline-offset:-2px}
.sr-hint{color:var(--ink-3);font-size:13px;margin:0 0 10px}
.sr-chips{display:flex;flex-wrap:wrap;gap:8px;margin:4px 0 18px}
.sr-chip{font:inherit;font-size:12.5px;padding:4px 12px;border:1px solid var(--rule-2);background:transparent;color:var(--ink-2);cursor:pointer;border-radius:999px}
.sr-chip:hover{color:var(--accent);border-color:var(--accent)}
.sr-chip[aria-pressed="true"]{background:var(--ink);color:var(--paper);border-color:var(--ink)}
.sr-item{padding:18px 0;border-bottom:1px solid var(--rule)}
.sr-meta{display:flex;gap:10px;align-items:center;font-family:var(--mono);font-size:11px;letter-spacing:.1em;color:var(--ink-3)}
.sr-kick{border:1px solid var(--rule-2);padding:1px 8px;color:var(--ink-2);letter-spacing:.06em}
.sr-src{margin-left:auto;letter-spacing:.03em}
/* 用 .body 前缀提高优先级：站点的 .body h3（等宽/大写/字距）与 .body p（首行缩进2em）
   优先级更高，不加前缀会被压住——这正是结果标题挤成小号等宽字、摘要每段缩进的原因 */
.body .sr-title{font-family:var(--serif);font-size:19px;font-weight:600;line-height:1.45;margin:7px 0 6px;text-transform:none;letter-spacing:normal}
.body .sr-title a{color:var(--ink);text-decoration:none;border-bottom:1px solid transparent}
.body .sr-title a:hover{color:var(--accent);border-bottom-color:var(--accent)}
.body .sr-title.en a{font-family:Georgia,"Times New Roman","Songti SC",serif;letter-spacing:.005em}
.body .sr-snip{color:var(--ink-2);font-size:14px;line-height:1.75;margin:0;text-indent:0;display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden}
.sr-item{padding:18px 8px;margin:0 -8px}
.sr-item:hover{background:var(--paper-2)}
.sr-item mark{background:transparent;color:var(--accent);font-weight:700;border-bottom:2px solid var(--accent)}
.sr-more{display:block;margin:22px auto 0;font:inherit;font-size:14px;padding:9px 26px;border:1px solid var(--rule-2);background:transparent;color:var(--ink-2);cursor:pointer}
.sr-more:hover{color:var(--accent);border-color:var(--accent)}
.sr-empty{color:var(--ink-2);font-size:15px;padding:28px 0}
.sr-sec{font-family:var(--mono);font-size:11.5px;letter-spacing:.24em;color:var(--ink-3);margin:26px 0 0}
@media (prefers-color-scheme: dark){.sr-chip[aria-pressed="true"]{background:var(--accent);border-color:var(--accent)}}
</style></head><body>
<div class="top"><a class="brand" href="__HOME__">__MARK__</a><nav>__NAV__</nav></div>
<div class="wrap"><header class="masthead"><p class="kicker">全站检索</p>
<h1 class="dateline">检索</h1>
<p class="tagline">简报、备忘录、告警与知识库，按词找。</p></header>
<div class="body">
<label class="sr-only" for="q" style="position:absolute;left:-9999px">搜索</label>
<input id="q" class="sr-q" type="search" placeholder="输入关键词，如 出口管制、美债、复盘" autocomplete="off" autofocus>
<p id="hint" class="sr-hint" aria-live="polite"></p>
<div id="chips" class="sr-chips"></div>
<div id="res"></div>
<button id="more" class="sr-more" hidden></button>
</div></div>
<script>
const $=id=>document.getElementById(id);
const esc=s=>String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
let data=null, filt='', limit=40;
const params=new URLSearchParams(location.search);
$('q').value=params.get('q')||'';
function cnDate(d){const m=/^(\\d{4})-(\\d{2})-(\\d{2})/.exec(d||'');return m?m[1]+'年'+(+m[2])+'月'+(+m[3])+'日':(d||'');}
function rxTerms(terms){return new RegExp('('+terms.map(t=>t.replace(/[.*+?^${}()|[\\]\\\\]/g,'\\\\$&')).join('|')+')','gi');}
function hi(text,terms){return esc(text).replace(rxTerms(terms),'<mark>$1</mark>');}
function snippet(x,terms){
  const low=x.toLowerCase(); let at=-1;
  for(const t of terms){const i=low.indexOf(t); if(i>=0&&(at<0||i<at))at=i;}
  if(at<0) return esc(x.slice(0,170))+(x.length>170?'…':'');
  let a=Math.max(0,at-45), b=Math.min(x.length,at+130);
  if(a>0){const sp=x.indexOf(' ',a); if(sp>0&&sp<at)a=sp+1;}
  if(b<x.length){const sp=x.lastIndexOf(' ',b); if(sp>at)b=sp;}
  return (a>0?'…':'')+hi(x.slice(a,b),terms)+(b<x.length?'…':'');
}
function score(e,terms){let sc=0;const t=e.t.toLowerCase(),x=e.x.toLowerCase();
  for(const w of terms){if(t.includes(w))sc+=5;else if(x.includes(w))sc+=2;else if(e.tok.includes(w))sc+=1;else return -1;}
  return sc;}
function item(e,terms){
  const src=e.s?'<span class="sr-src">'+esc(e.s)+'</span>':'';
  const letters=e.t.match(/[A-Za-z]/g)||[], cjk=e.t.match(/[\u4e00-\u9fff]/g)||[];
  const en=letters.length>cjk.length?' en':'';
  return '<article class="sr-item"><div class="sr-meta"><span class="sr-kick">'+esc(e.k||'条目')+'</span><time>'+esc(cnDate(e.d))+'</time>'+src+'</div>'
    +'<h3 class="sr-title'+en+'"><a href="'+esc(e.u)+'">'+hi(e.t,terms)+'</a></h3>'
    +'<p class="sr-snip">'+snippet(e.x,terms)+'</p></article>';
}
function run(){
  if(!data)return;
  const s=$('q').value.trim().toLowerCase();
  const terms=s?s.split(/\\s+/).filter(Boolean):[];
  let res;
  if(!terms.length){
    res=[...data].sort((a,b)=>a.d<b.d?1:-1).slice(0,12).map(e=>[0,e]);
    $('hint').textContent='共 '+data.length+' 条；输入关键词开始检索。';
    $('res').innerHTML='<p class="sr-sec">最新条目</p>'+res.map(([sc,e])=>item(e,[])).join('');
    $('more').hidden=true; drawChips([]); return;
  }
  let all=data.map(e=>[score(e,terms),e]).filter(r=>r[0]>=0)
    .sort((a,b)=>b[0]-a[0]||(a[1].d<b[1].d?1:-1));
  const counts={}; for(const [sc,e] of all) counts[e.k||'条目']=(counts[e.k||'条目']||0)+1;
  drawChips(all);
  if(filt) all=all.filter(([sc,e])=>(e.k||'条目')===filt);
  const show=all.slice(0,limit);
  $('res').innerHTML=show.length?show.map(([sc,e])=>item(e,terms)).join('')
    :'<p class="sr-empty">没有匹配。试试更短的词，如「利率」「债务」，或去掉一个关键词。</p>';
  const more=$('more'); const left=all.length-show.length;
  more.hidden=left<=0;
  if(!more.hidden) more.textContent='显示更多（还剩 '+left+' 条）';
  $('hint').textContent=all.length?('找到 '+all.length+' 条'+(show.length<all.length?'，先显示 '+show.length+' 条':'')):'没有匹配';
  history.replaceState(null,'',s?'search.html?q='+encodeURIComponent(s):'search.html');
}
function drawChips(all){
  const counts={'' : all.length};
  for(const [sc,e] of all){const k=e.k||'条目'; counts[k]=(counts[k]||0)+1;}
  const order=['简报','决策备忘录','触发告警','10+3 宏观研究','知识库'];
  const keys=Object.keys(counts).filter(k=>k&&k!=='').sort((a,b)=>{
    const ia=order.indexOf(a), ib=order.indexOf(b);
    return (ia<0?99:ia)-(ib<0?99:ib)||counts[b]-counts[a];});
  if(filt&&!counts[filt]) filt='';
  let h='<button class="sr-chip" data-k="" aria-pressed="'+(!filt)+'">全部 '+(counts['']||0)+'</button>';
  for(const k of keys) h+='<button class="sr-chip" data-k="'+esc(k)+'" aria-pressed="'+(filt===k)+'">'+esc(k)+' '+(counts[k]||0)+'</button>';
  const box=$('chips'); box.innerHTML=h;
  box.querySelectorAll('.sr-chip').forEach(b=>b.onclick=()=>{filt=b.dataset.k;limit=40;run();});
}
$('more').onclick=()=>{limit+=40;run();};
let tm;
$('q').addEventListener('input',()=>{clearTimeout(tm);limit=40;filt='';tm=setTimeout(run,120);});
$('q').addEventListener('keydown',e=>{if(e.key==='Escape'){$('q').value='';run();$('q').focus();}});
fetch('search.json').then(r=>r.json()).then(d=>{data=d;run();}).catch(()=>{$('hint').textContent='检索索引加载失败，请刷新。';});
</script></body></html>
"""


def write_search(site_dir, entries, css, home, mark, nav):
    os.makedirs(site_dir, exist_ok=True)
    idx = build_index(entries)
    jsonio.dump_json(os.path.join(site_dir, "search.json"), idx,
                     indent=None, separators=(",", ":"))
    page = (PAGE.replace("__CSS__", css).replace("__HOME__", home)
            .replace("__MARK__", mark).replace("__NAV__", nav))
    # CSP 按成品页现算：检索页有一段内联脚本，必须按它的 sha256 开白名单，
    # 写死 'unsafe-inline' 等于没有 CSP。占位符本身不影响哈希（只扫 <script>）。
    page = page.replace("__CSP__", html.escape(csp.policy(page), quote=True))
    with open(os.path.join(site_dir, "search.html"), "w", encoding="utf-8") as f:
        f.write(page)
    return len(idx)
