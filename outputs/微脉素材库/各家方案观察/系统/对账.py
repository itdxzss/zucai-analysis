"""对账：不经过数据库，直接从原件另算一遍，跟库里的数字逐家比。

    python3 -B 系统/对账.py

查的是"导入和汇总有没有出错"：去重、按系列判断有没有报价、展开连挂期数、
计资金额、赛前/迟到、当期单数。末栏怎么读（verdict_of）和赔率怎么折（odds_of）
是口径本身，两边共用 口径.py，不在这里重复定义。

全部一致才算可信。任何一家对不上，先别信页面。
"""
import json
import math
import sys
from collections import defaultdict
from decimal import Decimal as D
from pathlib import Path

SYS = Path(__file__).resolve().parent
ROOT = SYS.parent
sys.path.insert(0, str(SYS))

from 导入 import connect                     # noqa: E402
from 口径 import verdict_of, odds_of, elig_of  # noqa: E402
import 取数                                  # noqa: E402


def raw_history():
    over = {}
    f = ROOT / "维护" / "末栏补判.json"
    if f.exists():
        over = {x["id"]: x for x in json.loads(f.read_text()).get("rows", [])}
    seen, rows = set(), []
    for path in sorted((ROOT / "历史资料").glob("*_往期转录.json")):
        for r in json.loads(path.read_text())["rows"]:
            k = (r["group"], r["series"], r["date"], r["day_index"], r["plan"] or "", r["kind"])
            if k in seen:
                continue
            seen.add(k)
            o = over.get(r["id"], {})
            rows.append({"source": r["group"], "series": r["series"], "kind": r["kind"],
                         "result_printed": r.get("result_printed"), "sweep_grade": r.get("sweep_grade"),
                         "stake": r.get("stake_printed"), "amount": r.get("amount_printed"),
                         "override_verdict": o.get("verdict"), "override_n": o.get("n")})
    return rows


def recount(rows, unit):
    """逐家：中、挂（期）、保本、待判、可计资投入、净额下限。"""
    unit = D(str(unit))
    priced = defaultdict(bool)
    for r in rows:
        r["v"], r["n"] = verdict_of(r)
        r["q"] = odds_of(r)
        if r["q"]:
            priced[(r["source"], r["series"])] = True
    out = defaultdict(lambda: {"wins": 0, "misses": 0, "even": 0, "pending": 0,
                               "stake": D(0), "ret": D(0), "funded": 0})
    for r in rows:
        o = out[r["source"]]
        if r["v"] == "命中":
            o["wins"] += 1
        elif r["v"] == "未中":
            o["misses"] += r["n"]
        elif r["v"] == "保本":
            o["even"] += 1
        elif r["v"] == "待判":
            o["pending"] += 1
        if not priced[(r["source"], r["series"])]:
            continue
        if r["v"] == "未中":
            o["stake"] += unit * r["n"]
            o["funded"] += 1
        elif r["v"] == "保本":
            o["stake"] += unit
            o["ret"] += unit
            o["funded"] += 1
        elif r["v"] == "命中" and r["q"]:
            o["stake"] += unit
            o["ret"] += (unit * r["q"][0]).quantize(D("0.01"))
            o["funded"] += 1
    return out


def raw_current():
    """逐家：当期单数、赛前单数。"""
    out = defaultdict(lambda: {"plans": 0, "pre": 0})
    for path in sorted((ROOT / "收单记录").glob("????-??-??.json")):
        doc = json.loads(path.read_text())
        ko = {m["number"]: m.get("kickoff") for m in doc.get("matches", [])}
        for p in doc.get("plans", []):
            o = out[p["group"]]
            o["plans"] += 1
            if not p.get("published") and elig_of(p.get("received"), [ko.get(l["number"]) for l in p["legs"]]) == "赛前":
                o["pre"] += 1
    return out


def raw_coverage():
    """逐家：从第一次收到单起的跟踪天数、来了几天、赛前几天，以及按系列×天赛前收到几份。只看收单原件。"""
    days, got = set(), defaultdict(lambda: defaultdict(set))   # 来源 -> 系列 -> {(日期, 是否赛前)}
    for path in sorted((ROOT / "收单记录").glob("????-??-??.json")):
        doc = json.loads(path.read_text())
        ko = {m["number"]: m.get("kickoff") for m in doc.get("matches", [])}
        if doc.get("images") or doc.get("plans"):
            days.add(path.stem)
        for p in doc.get("plans", []):
            pre = not p.get("published") and elig_of(p.get("received"), [ko.get(l["number"]) for l in p["legs"]]) == "赛前"
            got[p["group"]][p["series"]].add((path.stem, pre))
    out = {}
    for src, ser in got.items():
        start = min(d for v in ser.values() for d, _ in v)
        tracked = [d for d in sorted(days) if d >= start]
        came = {d for v in ser.values() for d, _ in v}
        pre = {d for v in ser.values() for d, ok in v if ok}
        out[src] = {"tracked_days": len(tracked), "came_days": len(came), "pre_days": len(pre),
                    "pre_got": sum(len({d for d, ok in v if ok}) for v in ser.values())}
    return out


def main():
    con = connect()
    unit = 取数.unit_of(con)
    want = recount(raw_history(), unit)
    cur = raw_current()
    checked = bad = 0

    def cmp(where, key, a, b):
        nonlocal checked, bad
        checked += 1
        ok = (a is None and b is None) or (a is not None and b is not None and math.isclose(float(a), float(b), abs_tol=0.5))
        if not ok:
            bad += 1
            print(f"  ✗ {where} {key}：库 {a!r} ≠ 原件重算 {b!r}")

    names = set(取数.sources(con)) | set(want) | set(cur)
    for name in sorted(names):
        m = 取数.evaluate(取数.history_rows(con, source=name), unit)
        w = want.get(name)
        if w:
            for k in ("wins", "misses", "even", "pending"):
                cmp(name, k, m[k], w[k])
            cmp(name, "stake", m["stake"], w["stake"] if w["funded"] else None)
            cmp(name, "net_lo", m["net_lo"], (w["ret"] - w["stake"]) if w["funded"] else None)
        elif m["rows"]:
            bad += 1
            print(f"  ✗ {name}：库里有往期，原件里没有")
        lv = 取数.live_stats(取数.live_plans(con, source=name), unit)
        c = cur.get(name, {"plans": 0, "pre": 0})
        cmp(name, "当期单数", lv["plans"], c["plans"])
        cmp(name, "赛前单数", lv["pre"], c["pre"])

    basketball_files = [json.loads(f.read_text()) for f in sorted((ROOT / "篮球记录").glob("????-??-??.json"))]
    raw_b = [p for doc in basketball_files for p in doc["rows"]]
    db_b = 取数.route(con, "/api/basketball")
    if raw_b or db_b:
        db_ids = {p["id"] for p in db_b}
        cmp("篮球", "编号差异", len(db_ids ^ {p["id"] for p in raw_b}), 0)
        cmp("篮球", "误入足球", con.execute("SELECT COUNT(*) FROM basketball_records b INNER JOIN plans p ON b.id=p.id").fetchone()[0], 0)
        for k in ("历史自报","当日收单","历史原帖"):
            src = [p for p in raw_b if p["kind"] == k]
            stored = [p for p in db_b if p["kind"] == k]
            cmp("篮球", k, len(stored), len(src))
            if k == "历史自报":
                cmp("篮球", "图报命中期", sum(p["self_reported"]=="命中" for p in stored),
                    sum(p["result_printed"] in doc["history_win_marks"][p["series"]] for doc in basketball_files
                        for p in doc["rows"] if p["kind"]==k))
                cmp("篮球", "图报连挂期", sum(p["periods"] for p in stored if p["self_reported"]=="未中"),
                    sum(int(p["result_printed"]) for p in src if str(p["result_printed"]).isdigit()))
            elif k=="历史原帖":
                cmp("篮球","图号与赛果",len({(p["id"],p["image_id"],p["raw"],p["verdict"]) for p in stored}
                    ^ {(p["id"],p["image_id"],p["raw"],p["verdict"]) for p in src}),0)
            else:
                cmp("篮球", "赛前收单", sum(p["elig"]=="赛前" for p in stored),
                    sum(p["received"]<p["first_kickoff"] for p in src))
    cov, rc = 取数.coverage(con), raw_coverage()
    for name in sorted(set(cov) | set(rc)):
        a, b = cov.get(name, {}), rc.get(name, {})
        for k in ("tracked_days", "came_days", "pre_days", "pre_got"):
            cmp(name, "覆盖·" + k, a.get(k), b.get(k))

    total = 取数.evaluate(取数.history_rows(con), unit)
    print(f"共比对 {checked} 项，不一致 {bad} 项。")
    if bad:
        raise SystemExit("对账未通过")
    lt = 取数.live_stats(取数.live_plans(con), unit)
    print("对账通过：库与原件重算一致。")
    def rate(stats):
        return "—" if stats["hit_rate"] is None else f"{stats['hit_rate']:.2%}"

    print(f"自报 {total['decided']} 期已判，命中率 {rate(total)}，"
          f"按图示金额模拟净额 {total['net_lo'] if total['net_lo'] is not None else '待核'}（元），待判 {total['pending']} 行。")
    print(f"已录足球方案 {lt['plans']} 单，其中历史原帖 {lt['archive']['n']} 单。")
    for label, stats in (("原帖实测", lt["archive"]), ("现场实测", lt)):
        print(f"{label} 已判 {stats['decided']} 单，命中 {stats['hits']}，仅防守 {stats['cover']}，"
              f"未中 {stats['miss']}，命中率 {rate(stats)}。另有迟到 {stats['late']} 单。")


if __name__ == "__main__":
    main()
