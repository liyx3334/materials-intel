# -*- coding: utf-8 -*-
"""生活电器材料科技情报站 · 每周快照生成器（GitHub Actions 运行）
抓取 OpenAlex 论文 + X-MOL 资讯 → 生成 snapshot.js（前端直接读取）
本地调试：python fetch.py --dry（不联网，用假数据验证流程）
"""
import json, os, re, sys, time, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone

UA = {"User-Agent": "materials-intel/2.0 (mailto:reader@example.com)"}
BJ = timezone(timedelta(hours=8))
WEEKS = 26
CORE_N, POOL_N, FRONTIER_N, TOTAL_CAP = 6, 3, 3, 50
X_MOL_URL = "https://www.x-mol.com/news/chem"

ADMIN_NOTE = "AUTO"

# ==================== 板块配置（与前端 index.html 一致） ====================
BLOCKS = [
 {"id":"1.1","title":"催化净化","sub":["VOCs 催化氧化","臭氧分解催化","热催化燃烧","光催化净化"],
  "queries":["VOCs catalytic oxidation","ozone catalytic decomposition","thermal catalytic combustion air",
             "low temperature catalytic oxidation","photocatalytic air purification","formaldehyde catalytic oxidation",
             "catalytic deodorization indoor air","catalytic antibacterial air"],
  "extra":["catalytic air purification material"],"min":8},
 {"id":"1.2","title":"吸附净化","sub":["活性炭吸附","沸石与分子筛","MOFs 吸附剂","复合吸附材料"],
  "queries":["activated carbon air purification","zeolite adsorption VOC","MOF adsorbent gas separation",
             "activated alumina adsorbent","silica gel adsorption","porous carbon adsorbent indoor air",
             "biochar adsorption air","adsorbent material indoor air quality"],
  "extra":["activated carbon adsorption"],"min":8,"keep":["活性炭"]},
 {"id":"1.3","title":"主动净化","sub":["静电集尘","驻极体滤材","低温等离子体","臭氧技术"],
  "queries":["electrostatic precipitation air cleaner","non-thermal plasma air purification",
             "dielectric barrier discharge VOC removal","electret filter material","negative ion air purification",
             "uv photochemical air purification","electrocoagulation aerosol removal"],
  "extra":["air purification technology high impact"],"min":5},
 {"id":"2","title":"加湿与湿度管理材料","sub":[],
  "queries":["evaporative humidification material","humidifier filter wick antibacterial","air humidification material"],"min":5},
 {"id":"3","title":"衣物护理与纺织材料","sub":[],
  "queries":["functional textile steam care","fabric wrinkle removal steam pressing","antibacterial textile finishing care"],"min":5},
 {"id":"4","title":"抗菌与防霉材料","sub":[],
  "queries":["antibacterial coating material","antimicrobial surface polymer appliance","antifungal coating material"],"min":5},
 {"id":"5","title":"高分子结构材料","sub":[],
  "queries":["heat resistant polymer appliance housing","polymer weathering UV resistance aging","flame retardant polymer housing"],"min":5},
]
POOL = [
 {"key":"水净化材料","queries":["reverse osmosis membrane water purification","water filter cartridge material"]},
 {"key":"发热与热管理","queries":["PTC ceramic heater element","thermal insulation material appliance"]},
 {"key":"电池与电源","queries":["lithium ion battery fast charging material","wireless charging material"]},
 {"key":"食品接触安全","queries":["food contact material safety","food packaging polymer migration"]},
 {"key":"传感与智能材料","queries":["humidity gas sensor material","flexible temperature sensor"]},
 {"key":"航空航天材料","queries":["aerospace composite material","aerogel thermal protection"]},
 {"key":"金属材料","queries":["lightweight aluminum alloy","high strength metal material"]},
 {"key":"耐腐蚀材料","queries":["corrosion resistant coating","anti corrosion surface treatment"]},
 {"key":"陶瓷材料","queries":["advanced functional ceramic","piezoelectric ceramic material"]},
 {"key":"声学降噪","queries":["noise reduction material","acoustic damping polymer"]},
]
FRONTIER = [
 {"key":"AI 材料研发","queries":["machine learning materials discovery","AI accelerated materials design"]},
 {"key":"新兴材料","queries":["emerging functional materials 2026","novel smart materials energy"]},
]
NAMED = [n.lower() for n in """applied catalysis b|applied catalysis a|acs catalysis|journal of catalysis|catalysis today|
catalysis science technology|chinese journal of catalysis|environmental science technology|journal of hazardous materials|
chemical engineering journal|applied surface science|separation and purification technology|chemosphere|
industrial engineering chemistry research|microporous mesoporous materials|adsorption|journal of porous materials|
carbon|acs applied materials interfaces|journal of colloid interface science|science china materials|
plasma chemistry plasma processing|plasma processes polymers|ieee transactions plasma science|ieee transactions dielectrics electrical insulation|
high voltage|journal of electrostatics|aerosol air quality research|building environment|indoor air|
international journal heat mass transfer|membranes|textile research journal|journal textile institute|fibers polymers|
cellulose|journal materials science|coloration technology|acs applied bio materials|materials science engineering c|
journal materials chemistry b|materials today bio|international journal antimicrobial agents|progress organic coatings|
surface coatings technology|polymer degradation stability|polymer|polymer composites|high performance polymers|
polymer engineering science|journal applied polymer science|composites science technology|composites part a|composites part b|
materials design|fire materials|journal fire sciences|acs applied polymer materials|polymer international|
journal membrane science|desalination|water research|journal power sources|electrochimica acta|energy storage materials|
food packaging shelf life|food chemistry|sensors actuators b|acs sensors|ieee sensors journal|aerospace science technology|
chinese journal aeronautics|composite structures|acta materialia|journal alloys compounds|materials science engineering a|
corrosion science|npj materials degradation|ceramics international|journal european ceramic society|journal american ceramic society|
journal advanced ceramics|applied acoustics|journal sound vibration|plasma science technology|contributions plasma physics|
ieee transactions industry applications|aerosol science technology|journal aerosol science|advanced oxidation technology|
nature|nature communications|nature chemistry|nature materials|nature nanotechnology|science|science advances|
journal american chemical society|angewandte chemie|chem|joule|matter|device|chem catalysis|advanced materials|
nano letters|acs nano|advanced functional materials|small|nano energy|energy environmental science|national science review""".replace("\n","").split("|")]
BLACKLIST = []

def norm(s): return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()
def tier_of(journal):
    nj = norm(journal)
    if not nj: return 0
    if any(norm(b) and norm(b) in nj for b in BLACKLIST): return 0
    return 100 if any(n in nj for n in NAMED) else 0

def classify(x):
    s = (x.get("t","") + " " + (x.get("sum") or "")).lower()
    b = x.get("blk","")
    if b == "1.1":
        if re.search(r"photo\s?catal", s): return "光催化"
        if "ozone" in s: return "臭氧催化"
        if re.search(r"\bvoc\b|volatile organic|formaldehyde|benzene|toluene", s): return "VOCs催化"
        if re.search(r"low[\s-]?temperature", s): return "低温催化"
        if "thermal" in s or "combustion" in s: return "热催化"
        return "其他催化"
    if b == "1.2":
        if re.search(r"activated carbon|biochar|porous carbon", s): return "活性炭"
        if "zeolite" in s or "molecular sieve" in s: return "沸石分子筛"
        if re.search(r"\bmof\b|metal-organic framework", s): return "MOFs"
        return "其他吸附剂"
    if b == "1.3":
        if "electret" in s: return "驻极体"
        if re.search(r"plasma|dielectric barrier|corona discharge", s): return "等离子体"
        if "ozone" in s: return "臭氧技术"
        if re.search(r"electrostatic|precipitat|ioniz", s): return "静电集尘"
        return "其他主动净化"
    return None

# ---------------- 轮换 ----------------
def iso_week(d):
    y, w, _ = d.isocalendar()
    return f"{y}-W{w:02d}"

def pub_week_id():
    now = datetime.now(BJ)
    d = now + timedelta(days=1) if now.weekday() == 6 else now   # 周日发布=标次周
    return iso_week(d)

def mulberry32(seed):
    a = seed & 0xFFFFFFFF
    while True:
        a = (a + 0x6D2B79F5) & 0xFFFFFFFF
        t = (a ^ (a >> 15)) * (1 | a) & 0xFFFFFFFF
        t = (t + ((t ^ (t >> 7)) * (61 | t) & 0xFFFFFFFF)) & 0xFFFFFFFF
        yield ((t ^ (t >> 14)) & 0xFFFFFFFF) / 4294967296

def pick_weekly(week_id, last_sig):
    base = sum(ord(c) for c in week_id)
    for salt in range(30):
        r = mulberry32(base + salt * 7919)
        topics = {b["id"]: b["sub"][int(next(r) * len(b["sub"]))] for b in BLOCKS if b["sub"]}
        pool = sorted(POOL, key=lambda _: next(r))[:4]
        fr = sorted(FRONTIER, key=lambda _: next(r))[:1]
        sig = json.dumps([topics, [p["key"] for p in pool], [f["key"] for f in fr]], ensure_ascii=False)
        if sig != last_sig:
            return topics, pool, fr, sig
    return {}, POOL[:4], FRONTIER[:1], ""

def make_plan(topics, pool, fr):
    plan = []
    quota = {"1.1": 8, "1.2": 8, "1.3": 6}
    for b in BLOCKS:
        plan.append({**b, "blk": b["id"], "g": b["title"], "topic": topics.get(b["id"]),
                     "quota": quota.get(b["id"], CORE_N), "core": True})
    for i, p in enumerate(pool):
        plan.append({**p, "blk": f"P{i+1}", "g": p["key"], "topic": None,
                     "quota": POOL_N, "min": 2, "core": False})
    for i, f in enumerate(fr):
        plan.append({**f, "blk": f"F{i+1}", "g": "前沿瞭望 · " + f["key"], "topic": None,
                     "quota": FRONTIER_N, "min": 2, "core": False})
    return plan

# ---------------- 抓取 ----------------
def get(url, timeout=30):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()

def cutoff(): return (datetime.now(BJ) - timedelta(weeks=WEEKS)).date().isoformat()

def inv_text(inv):
    if not inv: return ""
    arr = []
    for w, ps in inv.items():
        for p in ps: arr.append((p, w))
    return " ".join(w for _, w in sorted(arr))[:300]

def fetch_openalex(q, per=20):
    url = ("https://api.openalex.org/works?search=" + urllib.parse.quote(q)
           + "&filter=from_publication_date:" + cutoff() + ",type:article"
           + f"&per-page={per}&sort=cited_by_count:desc&mailto=reader@example.com")
    try:
        data = json.loads(get(url))
    except Exception as e:
        print("openalex fail", q, e); return []
    out = []
    for w in data.get("results", []):
        src = ((w.get("primary_location") or {}).get("source") or {})
        out.append({"t": w.get("display_name") or "",
                    "u": (w.get("best_open_access_pdf") or {}).get("url") or w.get("doi") or w.get("id") or "",
                    "j": src.get("display_name") or "", "d": w.get("publication_date") or "",
                    "n": w.get("cited_by_count") or 0,
                    "oa": bool((w.get("open_access") or {}).get("is_oa")),
                    "sum": inv_text(w.get("abstract_inverted_index"))})
    time.sleep(0.4)
    return out

def filter_sort(raw, blk):
    seen, out = set(), []
    for x in raw:
        if not tier_of(x["j"]): continue
        k = norm(x["t"])[:80]
        if not k or k in seen: continue
        seen.add(k)
        x = dict(x, blk=blk, score=x["n"] + tier_of(x["j"]))
        x["label"] = classify(x)
        out.append(x)
    return sorted(out, key=lambda x: -x["score"])

def apply_keep(cands, block):
    keep = block.get("keep")
    if not keep: return cands
    must = [x for x in cands if x.get("label") in keep]
    rest = [x for x in cands if x.get("label") not in keep]
    head = must[:max(2, len(must))]
    return (head + rest)[:max(block.get("min", 6), 6)]

def fetch_block(block, quota, dry=False):
    raw = []
    for q in block["queries"]:
        raw += fetch_openalex(q)
    cands = filter_sort(raw, block["blk"])
    if len(cands) < block.get("min", 0) and block.get("extra"):
        for q in block["extra"]:
            cands = filter_sort(cands + fetch_openalex(q, 25), block["blk"])
    return apply_keep(cands[:max(quota, block.get("min", quota))], block)

def fetch_xmol(url=X_MOL_URL):
    try:
        html = get(url).decode("utf-8", "ignore")
    except Exception as e:
        print("xmol fail", e); return False, []
    seen, items = set(), []
    for m in re.finditer(r'href="((?:https://www\.x-mol\.com)?/news/(\d+)[^"]*)"[^>]*>(.*?)</a>', html, re.S):
        href, nid, inner = m.group(1), m.group(2), m.group(3)
        t = re.sub(r"<[^>]+>", "", inner).strip()
        t = re.sub(r"\s+", " ", t)
        if len(t) > 10 and nid not in seen:
            seen.add(nid)
            items.append({"t": t, "u": href if href.startswith("http") else "https://www.x-mol.com" + href})
    return len(items) > 0, items[:25]

# ---------------- 主流程 ----------------
def build(dry=False):
    week = pub_week_id()
    last_sig = ""
    if os.path.exists("state.json"):
        try: last_sig = json.load(open("state.json", encoding="utf-8")).get("sig", "")
        except Exception: pass
    topics, pool, fr, sig = pick_weekly(week, last_sig)
    plan = make_plan(topics, pool, fr)
    items = []
    for p in plan:
        got = fetch_block(p, p["quota"]) if not dry else []
        for x in got:
            x["g"] = p["g"]; x["core"] = p["core"]
        items += got
        print("block", p["blk"], len(got))
    # 去重 + 封顶
    seen, uniq = set(), []
    for x in sorted(items, key=lambda x: -x["score"]):
        k = norm(x["t"])[:80]
        if k and k not in seen:
            seen.add(k); uniq.append(x)
    if len(uniq) > TOTAL_CAP:
        core = [x for x in uniq if x.get("core")][:40]
        ext = [x for x in uniq if not x.get("core")]
        uniq = core + ext[:TOTAL_CAP - len(core)]
    xmol_ok, news = fetch_xmol() if not dry else (False, [])
    snap = {"week": week,
            "date": datetime.now(BJ).strftime("%Y-%m-%d"),
            "topics": topics, "pool": [p["key"] for p in pool], "fr": [f["key"] for f in fr],
            "plan": [{"blk": p["blk"], "g": p["g"], "topic": p["topic"], "core": p["core"]} for p in plan],
            "items": uniq, "news": news,
            "src": {"openalex": len(uniq) > 0, "xmol": xmol_ok, "proxy": "server-side (GitHub Actions)"}}
    return snap, sig

def main():
    dry = "--dry" in sys.argv
    snap, sig = build(dry=dry)
    js = ("// 生活电器材料科技情报 · 本期快照 " + snap["week"] + " · 发布于 " + snap["date"] + "\n"
          + "window.SNAPSHOT=" + json.dumps(snap, ensure_ascii=False).replace("</", "<\\/") + ";\n")
    open("snapshot.js", "w", encoding="utf-8").write(js)
    json.dump({"week": snap["week"], "sig": sig}, open("state.json", "w", encoding="utf-8"), ensure_ascii=False)
    print(f"OK {snap['week']}: {len(snap['items'])} papers, xmol={snap['src']['xmol']}")

if __name__ == "__main__":
    main()
