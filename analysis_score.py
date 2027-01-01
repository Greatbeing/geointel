#!/usr/bin/env python3
"""analysis_score.py — 分析分（A4）：评推导质量，不评格式。确定性规则，不调 LLM。

满分 100：
  框架诊断 §2A 存在且引用硬数据数值       20
  市场定价与分歧 §2B 存在、edge 非空        25（edge 为「与市场一致」只给 10）
  传导链 ≥3 环且 ≥80% 环节有有效依据        20（部分有依据 12，不足 3 环 6）
  驱动变量 ≥2 个且每个都映射到情景名        15（有驱动但不足/未全映射 6）
  概率有推导（§4 出现「→」或「区间」+ 百分数） 10
  较上期变化段（有上期时才考）               10

口径（2027-01 审计修复）：
  - 引用 [n] 只有在 1 ≤ n ≤ 材料数 时才算有依据。材料数取 meta["materials"] 的长度；
    旧 memo 没有 materials 时退回 meta["items_used"]；两者都没有视为 0 条材料。
    [1,2] 这类多编号引用含任一有效编号即算有依据。判断「数值」依据前先剔除引用编号，
    避免 [99] 里的 99 被 NUM 当成硬数据数值而蒙混过关。
  - 驱动变量项要求 ≥2 个带 range 的驱动，且全部都能映射到情景名才给满分 15；
    少于 2 个、或 ≥2 个但存在未映射到任何情景的驱动，只给 6 分并记扣分。
    （原实现只检查 mapped 非空，2 个里映射 1 个即满分，属口径松动；沿用 15/6 分档。）
"""
import re

NUM = re.compile(r"\d+(?:\.\d+)?\s*(?:%|bp|pp)?")
REF = re.compile(r"\[\d+(?:\s*[,，]\s*\d+)*\]")
REF_NUM = re.compile(r"\d+")


def _material_count(meta):
    """该 memo 的材料数：materials 列表长度优先，旧 memo 退回 items_used，否则 0。"""
    mats = meta.get("materials")
    if isinstance(mats, list):
        return len(mats)
    used = meta.get("items_used")
    if isinstance(used, bool):
        return 0
    if isinstance(used, int):
        return max(used, 0)
    if isinstance(used, str) and used.strip().isdigit():
        return int(used.strip())
    return 0


def _has_valid_ref(text, n_materials):
    """text 中是否存在编号落在 1..n_materials 的 [n] 引用。"""
    if n_materials <= 0:
        return False
    for m in REF.finditer(text):
        if any(1 <= int(num) <= n_materials for num in REF_NUM.findall(m.group(0))):
            return True
    return False


def _section(body, head):
    m = re.search(r"^##\s*%s.*?$(.*?)(?=^##\s|\Z)" % re.escape(head), body or "", re.M | re.S)
    return m.group(1) if m else ""


def analysis_score(meta, body):
    meta, body = meta or {}, body or ""
    t = meta.get("thesis") or {}
    total, ded = 0, []

    s2a = _section(body, "2A")
    if s2a.strip() and NUM.search(s2a):
        total += 20
    else:
        ded.append((20, "缺框架诊断或未引用硬数据数值"))

    s2b = _section(body, "2B")
    edge = (t.get("edge") or "").strip()
    if s2b.strip() and edge and "与市场一致" not in edge:
        total += 25
    elif s2b.strip() and edge:
        total += 10
        ded.append((15, "与市场无分歧：洞察有限"))
    else:
        ded.append((25, "缺市场定价与分歧"))

    chain = t.get("chain") or []
    # 按「→」拆环计数：模型常把多环写成一条长链（「A → B → C → D」算 3 环，不是 1 环）
    # 环与环之间用「[引用] →」分隔；一条「原因 → 结果 [n]」本身是一环，不能见箭头就拆
    links = []
    for c in chain:
        parts = re.split(r"\]\s*(?:→|->|⇒)\s*|\]\s*(?:，|,)\s*", c)
        links.extend(p.strip() + ("]" if i < len(parts) - 1 else "") for i, p in enumerate(parts) if p.strip())
    n_materials = _material_count(meta)
    grounded_links = [seg for seg in links
                      if _has_valid_ref(seg, n_materials)
                      or NUM.search(REF.sub(" ", seg))
                      or re.search(r"\[(框架|硬数据|估计)\]", seg)]
    n_links, n_ok = len(links), len(grounded_links)
    # 按有依据的环节占比给分：长链里个别收尾环节（「情景 B 成立」）没有引用是正常的，
    # 一环缺失就把整项砍到 8 分过于严苛；≥3 环且 ≥80% 有依据才算达标。
    if n_links >= 3 and n_ok / n_links >= 0.8:
        total += 20
    elif n_links >= 3:
        total += 12
        ded.append((8, "传导链部分环节无依据（%d/%d）" % (n_ok, n_links)))
    elif links:
        total += 6
        ded.append((14, "传导链不足 3 环（%d）" % n_links))
    else:
        ded.append((20, "缺传导链"))

    names = {str(s.get("name")) for s in meta.get("scenarios") or [] if isinstance(s, dict)}
    drivers = [d for d in t.get("drivers") or [] if isinstance(d, dict) and d.get("range")]
    mapped = [d for d in drivers if any(d.get("scenario") and (d["scenario"] in n or n in d["scenario"]) for n in names)]
    if len(drivers) >= 2 and len(mapped) == len(drivers):
        total += 15
    elif drivers:
        total += 6
        if len(drivers) < 2:
            ded.append((9, "驱动变量少于 2 个（%d）" % len(drivers)))
        else:
            ded.append((9, "驱动变量未全部对应情景（%d/%d）" % (len(mapped), len(drivers))))
    else:
        ded.append((15, "缺驱动变量与取值区间"))

    s4 = _section(body, "4")
    if re.search(r"(→|区间|概率约)", s4) and re.search(r"\d+\s*%", s4):
        total += 10
    else:
        ded.append((10, "情景概率没有推导"))

    if meta.get("previous_memo"):
        if "较上期变化" in body:
            total += 10
        else:
            ded.append((10, "有上期但没写较上期变化"))
    else:
        total += 10
    return total, ded
