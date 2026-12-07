"""给页面用的取数函数。只读，不改库。"""
import json
import sys
from pathlib import Path

SYS = Path(__file__).resolve().parent
sys.path.insert(0, str(SYS))

from 口径 import evaluate                      # noqa: E402

RULES_FILE = SYS.parent / "维护" / "重点观察条件.json"
DEFAULT_RULES = {"minHit": 0.7, "minOdds": 3, "minDecided": 30, "minCoverage": 0.9}


def rules():
    try:
        return {**DEFAULT_RULES, **json.loads(RULES_FILE.read_text())}
    except Exception:
        return dict(DEFAULT_RULES)


def unit_of(con):
    row = con.execute("SELECT value FROM settings WHERE key='unit'").fetchone()
    return float(row["value"]) if row else 1000.0


def history_rows(con, source=None, series=None):
    sql = ("SELECT h.*, s.name AS series, src.name AS source FROM history_rows h "
           "JOIN series s ON s.id=h.series_id JOIN sources src ON src.id=s.source_id")
    args, where = [], []
    if source:
        where.append("src.name=?")
        args.append(source)
    if series:
        where.append("s.name=?")
        args.append(series)
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY h.play_date, h.day_index, h.id"
    return [dict(r) for r in con.execute(sql, args)]


def classify(m, r):
    """"观察分类"，口径照搬 维护/复核历史汇总.py 的 hist_class()。"""
    if m["hit_rate"] is None:
        return "无胜负记录"
    if m["net_lo"] is None or m["avg_odds_lo"] is None:
        return "无可算盈亏"
    coverage = (m["computable"] / m["decided"]) if m["decided"] else 0
    if m["decided"] < r["minDecided"]:
        return "样本较少"
    if coverage < r["minCoverage"]:
        return "计资覆盖不足"
    if m["net_lo"] <= 0:
        return "未盈利"
    good = m["hit_rate"] >= r["minHit"]
    price = m["avg_odds_lo"] >= r["minOdds"]
    if good and price:
        return "重点观察"
    if price:
        return "高赔率对照"
    if good:
        return "高命中对照"
    return "其他盈利"


def overview(con):
    unit, r = unit_of(con), rules()
    total = evaluate(history_rows(con), unit)
    srcs = []
    for row in con.execute("SELECT name FROM sources ORDER BY name"):
        name = row["name"]
        rows = history_rows(con, source=name)
        m = evaluate(rows, unit)
        m["source"] = name
        m["series"] = [x[0] for x in con.execute(
            "SELECT s.name FROM series s JOIN sources src ON src.id=s.source_id "
            "WHERE src.name=? ORDER BY s.name", (name,))]
        m["category"] = classify(m, r)
        m["coverage"] = (m["computable"] / m["decided"]) if m["decided"] else None
        srcs.append(m)
    return {"unit": unit, "rules": r, "total": total, "sources": srcs}


def periods(rows):
    """把逐行记录摊成逐期序列：未中写 N 的，摊成 N 个 -1 期。"""
    out = []
    for r in rows:
        s, take = r["verdict"], r["take"]
        if not take:
            continue
        if s == "命中":
            out.append({"date": r["play_date"], "kind": "命中", "series": r["series"],
                        "raw": r["plan"], "net": float(r["returns"][0] - r["cost"]),
                        "odds": float(r["odds"][0]) if r["odds"] else None,
                        "cost": float(r["cost"])})
        elif s == "保本":
            out.append({"date": r["play_date"], "kind": "保本", "series": r["series"],
                        "raw": r["plan"], "net": 0.0, "odds": None,
                        "cost": float(r["cost"])})
        else:
            for i in range(take):
                out.append({"date": r["play_date"], "kind": "未中", "series": r["series"],
                            "raw": r["plan"], "net": float(-r["cost"] / take),
                            "odds": None, "cost": float(r["cost"] / take)})
    return out


def source_detail(con, name):
    unit, r = unit_of(con), rules()
    rows = history_rows(con, source=name)
    if not rows:
        return None
    m = evaluate(rows, unit)
    m["source"] = name
    m["category"] = classify(m, r)
    m["coverage"] = (m["computable"] / m["decided"]) if m["decided"] else None

    ps = periods(rows)
    cum, curve = 0.0, []
    for i, p in enumerate(ps, 1):
        cum += p["net"]
        p["i"] = i
        p["cum"] = cum
        curve.append(p)

    # 按系列各自的曲线，用来在多系列来源里对比
    series_stat = []
    for s in [x[0] for x in con.execute(
            "SELECT s.name FROM series s JOIN sources src ON src.id=s.source_id "
            "WHERE src.name=? ORDER BY s.name", (name,))]:
        sub = evaluate(history_rows(con, series=s), unit)
        sub["series"] = s
        sub["category"] = classify(sub, r)
        series_stat.append(sub)

    return {"source": name, "metrics": m, "curve": curve,
            "series": series_stat, "recent": curve[-40:]}


def day_list(con):
    return [r[0] for r in con.execute(
        "SELECT DISTINCT sale_date FROM plans ORDER BY sale_date DESC")]


def day_view(con, sale_date):
    matches = [dict(r) for r in con.execute("""
        SELECT m.*, r.state, r.ft, r.had, r.hhad, r.ttg, r.hafu, r.checked
          FROM matches m LEFT JOIN match_results r ON r.mid=m.mid
         WHERE m.sale_date=? ORDER BY m.number""", (sale_date,))]
    plans = [dict(r) for r in con.execute("""
        SELECT p.id, p.raw, p.shown_stake, p.shown_amount, p.printed, p.received,
               s.name AS series, src.name AS source, pr.verdict, pr.leg_verdicts
          FROM plans p
          JOIN series s ON s.id=p.series_id
          JOIN sources src ON src.id=s.source_id
          LEFT JOIN plan_results pr ON pr.plan_id=p.id
         WHERE p.sale_date=? ORDER BY p.id""", (sale_date,))]
    legs = {}
    for r in con.execute("""
        SELECT l.plan_id, l.seq, l.match_number, l.selection, l.cover_text
          FROM legs l JOIN plans p ON p.id=l.plan_id
         WHERE p.sale_date=? ORDER BY l.plan_id, l.seq""", (sale_date,)):
        legs.setdefault(r["plan_id"], []).append(dict(r))
    for p in plans:
        p["legs"] = legs.get(p["id"], [])

    by_source = {}
    for p in plans:
        k = p["source"]
        d = by_source.setdefault(k, {"source": k, "n": 0, "命中": 0, "仅防守": 0,
                                     "未中": 0, "待开奖": 0, "待核对": 0, "无效": 0})
        d["n"] += 1
        v = p["verdict"] or "待开奖"
        d[v] = d.get(v, 0) + 1
    for d in by_source.values():
        done = d["命中"] + d["仅防守"] + d["未中"]
        d["hit_rate"] = d["命中"] / done if done else None
    return {"sale_date": sale_date, "matches": matches, "plans": plans,
            "sources": sorted(by_source.values(), key=lambda x: -x["n"])}
