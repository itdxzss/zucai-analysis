"""给页面用的取数函数。只读，不改库。

页面上的每一块数据都来自这里的 route()；快照.py 也调用同一个 route()，
所以本地服务和单文件快照看到的是同一份东西。
"""
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal
from pathlib import Path

SYS = Path(__file__).resolve().parent
ROOT = SYS.parent
sys.path.insert(0, str(SYS))

from 口径 import (evaluate, verdict_of, mark_rule, recent_rate, recent_odds, period_seq, refresh_marks,   # noqa: E402
                  wilson, conclude, CONCLUSIONS, day_status, AMOUNT_RANGE)

RULE_FILES = [ROOT / "维护" / "重点观察条件.json", ROOT / "维护" / "跟单结论条件.json"]
DEFAULT_RULES = {"minHit": 0.7, "minOdds": 3, "minDecided": 30, "minCoverage": 0.9,
                 "minLive": 10, "recentK": 30}
MATCH_NUMBER = re.compile(r"(?<!\d)[1-7]?\d{3}(?!\d)")


def rules():
    out = dict(DEFAULT_RULES)
    for f in RULE_FILES:
        try:
            out.update(json.loads(f.read_text()))
        except Exception:
            pass
    return out


def unit_of(con):
    row = con.execute("SELECT value FROM settings WHERE key='unit'").fetchone()
    return float(row["value"]) if row else 1000.0


def sources(con):
    return [r[0] for r in con.execute("SELECT name FROM sources ORDER BY name")]


def series_of(con, name):
    return [x[0] for x in con.execute(
        "SELECT s.name FROM series s JOIN sources src ON src.id=s.source_id "
        "WHERE src.name=? ORDER BY s.name", (name,))]


# ---------- 自报历史 ----------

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
    sql += " ORDER BY h.play_date, h.day_index, h.image_row, h.id"
    return [dict(r) for r in con.execute(sql, args)]


def classify(m, r):
    """自报分类，口径照搬 维护/复核历史汇总.py 的 hist_class()。只作参考，不是结论。"""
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


def hist_metrics(rows, unit, r):
    m = evaluate(rows, unit)
    m["recent_rate"], m["recent_n"] = recent_rate(rows, r["recentK"])
    m["recent_odds"] = recent_odds(rows, r["recentK"])
    m["category"] = classify(m, r)
    m["coverage"] = (m["computable"] / m["decided"]) if m["decided"] else None
    return m


# ---------- 实测：我们收到的单 ----------

def live_plans(con, source=None, date=None):
    sql = """SELECT p.id, p.sale_date, p.raw, p.shown_stake, p.shown_amount, p.received, p.published,
                    p.evidence, p.note, p.image_ids, p.shown_amount_text, p.shown_odds, s.name AS series, src.name AS source,
                    pr.verdict, pr.leg_verdicts, pr.basis, pr.elig, pr.post_elig, pr.first_kickoff
               FROM plans p
               JOIN series s ON s.id=p.series_id
               JOIN sources src ON src.id=s.source_id
               LEFT JOIN plan_results pr ON pr.plan_id=p.id"""
    args, where = [], []
    if source:
        where.append("src.name=?")
        args.append(source)
    if date:
        where.append("p.sale_date=?")
        args.append(date)
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY p.sale_date, p.id"
    plans = [dict(r) for r in con.execute(sql, args)]
    legs = defaultdict(list)
    ids = {p["id"] for p in plans}
    for r in con.execute("""
        SELECT l.plan_id, l.seq, l.match_number, l.selection, l.cover_text,
               m.home, m.away, m.kickoff, m.line, r.state, r.ft AS off_ft, f.ht, f.ft
          FROM legs l JOIN plans p ON p.id=l.plan_id
          LEFT JOIN match_slots sl ON sl.sale_date=p.sale_date AND sl.number=l.match_number
          LEFT JOIN matches m ON m.mid=sl.mid
          LEFT JOIN match_results r ON r.mid=m.mid
          LEFT JOIN match_finals f ON f.mid=m.mid
         ORDER BY l.plan_id, l.seq"""):
        if r["plan_id"] in ids:
            legs[r["plan_id"]].append(dict(r))
    for p in plans:
        p["legs"] = legs.get(p["id"], [])
        if p["elig"] == "历史原帖":
            p["post_result"] = post_result(p)
        p["verdict"] = p["verdict"] or "待开奖"
        lv = (p["leg_verdicts"] or "").split(",")
        for leg, v in zip(p["legs"], lv):
            leg["verdict"] = v
        st, am = p["shown_stake"], p["shown_amount"]
        p["odds"] = am / st if st and am and am / st >= 1 else None
    return plans


def post_result(p):
    """只读原帖判定。导入时已核过原图编号、散列和同一方案的最早发布时间。"""
    if not p.get("image_ids") or not p.get("published") or not p.get("first_kickoff"):
        return "待核对"
    if p.get("post_elig") != "赛前":
        return p.get("post_elig") or "时间待证"
    if p["verdict"] in ("待开奖", "无效"):
        return p["verdict"]
    if p.get("basis") == "官方开奖" and p["verdict"] in ("命中", "仅防守", "未中"):
        return p["verdict"]
    return "待核对"


def live_stats(plans, unit):
    # 现场收图与历史原帖分别汇总。保留原有现场字段供对账及观察名单使用。
    live = _stats(plans, unit, "elig", "verdict")
    posts = [p for p in plans if p["elig"] == "历史原帖"]
    live["archive"] = {"n": len(posts), **_stats(posts, unit, "post_elig", "post_result")}
    return live


def _stats(plans, unit, timing, result):
    pre = [p for p in plans if p.get(timing) == "赛前"]
    c = Counter(p[result] for p in pre)
    hits, cover, miss = c["命中"], c["仅防守"], c["未中"]
    decided = hits + cover + miss
    lo, hi = wilson(hits, decided)
    quoted = [p for p in pre if p["odds"] and
              (timing == "elig" or p[result] in ("命中", "仅防守", "未中"))]
    funded = [p for p in quoted if p[result] in ("命中", "未中")]
    stake = unit * len(funded)
    wins = [p["odds"] for p in funded if p[result] == "命中"]
    ret = sum(unit * odds for odds in wins)
    quotes = [p["odds"] for p in quoted]
    days = sorted({p["sale_date"] for p in plans})
    return {
        "plans": len(plans), "pre": len(pre), "decided": decided,
        "hits": hits, "cover": cover, "miss": miss,
        "pending": c["待开奖"] + c["待核对"], "invalid": c["无效"],
        "late": sum(p.get(timing) == "迟到" for p in plans),
        "unknown": sum(p.get(timing) == "时间待证" for p in plans),
        "hit_rate": hits / decided if decided else None, "lo": lo, "hi": hi,
        "funded": len(funded), "stake": stake if funded else None,
        "ret": ret if funded else None, "net": ret - stake if funded else None,
        "avg_odds": sum(quotes) / len(quotes) if quotes else None,
        "win_odds": sum(wins) / len(wins) if wins else None,
        "ret_per_unit": ret / stake if funded else None,
        "days": len(days), "first": days[0] if days else None, "last": days[-1] if days else None,
    }


# ---------- 自报对实测：它后来发的战绩图，跟我们赛前收到的单对不对得上 ----------

LEVEL = {"选号待核":"note", "一致": "ok", "并入连挂": "ok",
         "报中实挂": "bad", "方案对不上": "bad", "漏报挂单": "bad", "金额改了": "note",
         "报挂实中": "note", "防守中算中": "note", "漏报中单": "note", "末栏待判": "note",
         "等它下一张战绩图": "wait", "还没开奖": "wait", "这个系列没有战绩图": "wait"}


def crosscheck(con, source=None):
    plans = live_plans(con, source)
    hist = defaultdict(list)
    for r in history_rows(con, source=source):
        if r["kind"] == "方案":
            r["verdict"], r["n"] = verdict_of(r)
            hist[(r["source"],r["series"])].append(r)
    direct = {}
    for ref in con.execute("""
        SELECT r.id, r.plan_id, r.plan, r.amount, r.result_printed, r.sweep_grade, p.sale_date AS play_date,
               s.name AS series, src.name AS source
        FROM comparison_reports r JOIN plans p ON p.id=r.plan_id JOIN series s ON s.id=p.series_id
        JOIN sources src ON src.id=s.source_id WHERE (? IS NULL OR src.name=?)
        ORDER BY r.report_date, r.image_seq, r.id""", (source, source)):
        r = dict(ref)
        r["kind"] = "方案"
        # 原帖明确列出主防、回顾写保本时，只对照防守，不把它算作主选命中。
        if r["sweep_grade"] == "仅防守":
            r["verdict"], r["n"] = "仅防守", 1
        else:
            r["verdict"], r["n"] = verdict_of(r)
        direct[r["plan_id"]] = r
    out = []
    for p in plans:
        H = [direct[p["id"]]] if p["id"] in direct else hist.get((p["source"],p["series"]), [])
        nums = {leg["match_number"] for leg in p["legs"]}
        if any(len(number) == 4 for number in nums):
            nums.update(MATCH_NUMBER.findall(p["raw"] or ""))
        weekday = date.fromisoformat(p["sale_date"]).isoweekday()
        nums.update({f"{weekday}{number}" for number in nums if len(number) == 3})
        ours = p["verdict"]
        row = {"plan_id": p["id"], "source": p["source"], "series": p["series"],
               "date": p["sale_date"], "raw": p["raw"], "ours": ours, "elig": p["elig"],
               "shown_amount": p["shown_amount"], "their": None}
        if ours not in ("命中", "未中", "仅防守"):
            status = "还没开奖"
        elif not H:
            status = "这个系列没有战绩图"
        elif max(r["play_date"] for r in H) < p["sale_date"]:
            status = "等它下一张战绩图"
        else:
            same = [r for r in H if r["play_date"] == p["sale_date"]]
            if same:
                best = max(same, key=lambda r: len(nums & set(MATCH_NUMBER.findall(r["plan"] or ""))))
                row["their"] = {k: best[k] for k in ("play_date", "plan", "result_printed", "amount", "id")}
                theirs = best["verdict"]
                hn = set(MATCH_NUMBER.findall(best["plan"] or ""))
                amount = best["amount"]
                quote = AMOUNT_RANGE.fullmatch(str(amount).strip()) if amount is not None else None
                amount_changed = (
                    amount not in (None, "") and p["shown_amount"]
                    and (not quote or quote[2] is not None
                         or Decimal(quote[1]) != Decimal(str(p["shown_amount"])))
                )
                row["amount_changed"]=bool(amount_changed)
                if p["id"] in direct and re.sub(r"\s+","",best["plan"] or "") != re.sub(r"\s+","",p["raw"] or ""):
                    status = "选号待核"
                elif hn and not (hn & nums):
                    status = "方案对不上"
                elif theirs == "待判":
                    status = "末栏待判"
                elif theirs == "仅防守" and ours != "仅防守":
                    status = "选号待核"
                elif theirs == "命中" and ours == "未中":
                    status = "报中实挂"
                elif theirs == "命中" and ours == "仅防守":
                    status = "防守中算中"
                elif theirs == "未中" and ours == "命中":
                    status = "报挂实中"
                else:
                    status = "一致"
            else:
                nxt = next((r for r in H if r["play_date"] > p["sale_date"]), None)
                if nxt:
                    row["their"] = {k: nxt[k] for k in ("play_date", "plan", "result_printed", "amount", "id")}
                if nxt and nxt["verdict"] == "未中" and nxt["n"] > 1:
                    status = "并入连挂" if ours != "命中" else "报挂实中"
                else:
                    status = "漏报挂单" if ours != "命中" else "漏报中单"
        row["status"], row["level"] = status, LEVEL[status]
        out.append(row)
    return out


def xc_counts(rows):
    c = Counter(r["level"] for r in rows)
    return {"ok": c["ok"], "bad": c["bad"], "note": c["note"], "wait": c["wait"], "n": len(rows)}


# ---------- 页面数据 ----------

# ---------- 每家每天：收没收到、覆盖率、几天没来 ----------

def coverage(con, plans=None):
    """逐家逐天的收单状态。按系列跟踪：一个系列从第一次收到它的单那天起，每个销售日都要有个说法。

    返回 {来源: {...}}，每家含 days（逐天）、series（逐系列逐天）和汇总数。
    """
    days = sorted(day_list(con))
    plans = live_plans(con) if plans is None else plans
    got = defaultdict(lambda: defaultdict(list))
    start = {}
    for p in plans:
        k=(p["source"],p["series"])
        got[k,p["sale_date"]][p["elig"]].append(p)
        start[k]=min(start.get(k,p["sale_date"]),p["sale_date"])
    hist = defaultdict(list)
    for r in history_rows(con):
        k=(r["source"],r["series"])
        if k in start:
            r["verdict"],r["n"]=verdict_of(r)
            hist[k].append(r)
    out = {}
    for k in sorted(start):
        src,se=k
        o = out.setdefault(src, {"source":src, "series":{}, "start":start[k]})
        o["start"]=min(o["start"],start[k])
        for d in days:
            if d < start[k]: continue
            g=got[k,d]
            st,v,note=day_status(d,g["赛前"],g["迟到"],hist[k])
            if not g["赛前"] and g["历史原帖"]:
                st,v,note="历史原帖",None,"补采的原图只按原帖时间回看"
            elif not g["赛前"] and not g["迟到"] and g["时间待证"]:
                st,v,note="时间待证",None,"有原图，收图或开球时间待确认"
            o["series"].setdefault(se, {})[d]={"status":st,"self":v,"note":note,
                                               "verdicts":[p["verdict"] for p in g["赛前"]],
                                               "post_results":[p["post_result"] for p in g["历史原帖"]]}
    last = days[-1] if days else None
    for o in out.values():
        cells = {}
        for d in days:
            if d < o["start"]:
                continue
            ss = {se: v[d] for se, v in o["series"].items() if d in v}
            sts = [x["status"] for x in ss.values()]
            top = next(k for k in ("赛前收到", "历史原帖", "时间待证", "赛后收到", "漏收", "待确认", "没出方案") if k in sts) if sts else "待确认"
            cells[d] = {"status": top,
                        "came": any(k in sts for k in ("赛前收到", "历史原帖", "时间待证", "赛后收到")),
                        "self": [x["self"] for x in ss.values() if x["status"] == "漏收"],
                        "short": [se for se, x in ss.items() if x["status"] in ("漏收", "待确认")]
                        if any(k in sts for k in ("赛前收到", "历史原帖", "时间待证", "赛后收到")) else [],
                        "notes": {se: x["note"] for se, x in ss.items() if x["note"]}}
        o["days"] = cells
        tracked = list(cells)
        came = [d for d in tracked if cells[d]["came"]]
        o["tracked_days"], o["came_days"] = len(tracked), len(came)
        o["pre_days"] = sum(any(v.get(d, {}).get("status") == "赛前收到" for v in o["series"].values()) for d in tracked)
        o["absent_days"] = len(tracked) - len(came)
        o["last_came"] = came[-1] if came else None
        streak = 0
        for d in reversed(tracked):
            if cells[d]["came"]:
                break
            streak += 1
        o["absent_streak"] = streak
        # 覆盖率：按"系列 × 天"算，没出方案的不算；待确认先当没收到
        sd = [x for v in o["series"].values() for x in v.values()]
        o["owed"] = sum(x["status"] not in ("没出方案","历史原帖") for x in sd)
        o["pre_got"] = sum(x["status"] == "赛前收到" for x in sd)
        o["coverage"] = o["pre_got"] / o["owed"] if o["owed"] else None
        o["n_missed"] = sum(x["status"] == "漏收" for x in sd)
        o["n_pending"] = sum(x["status"] == "待确认" for x in sd)
        o["n_late"] = sum(x["status"] == "赛后收到" for x in sd)
        o["n_rest"] = sum(x["status"] == "没出方案" for x in sd)
        mh = sum(x["status"] == "漏收" and x["self"] == "命中" for x in sd)
        mm = sum(x["status"] == "漏收" and x["self"] == "未中" for x in sd)
        o["missed_self"] = {"hits": mh, "decided": mh + mm, "hit_rate": mh / (mh + mm) if mh + mm else None}
        o["as_of"] = last
    return out


def selective_flag(cov, live):
    """没收到的日子它自报的成绩，比我们收到的日子实测的成绩好很多：可能是挑着发。只提示，不进结论。"""
    m = (cov or {}).get("missed_self") or {}
    if (m.get("decided") or 0) >= 3 and (live.get("decided") or 0) >= 3 \
            and m["hit_rate"] - live["hit_rate"] >= 0.25:
        return (f"没收到的 {m['decided']} 天它自报中 {m['hit_rate']:.0%}，"
                f"收到的日子实测只中 {live['hit_rate']:.0%}")
    return None


def overview(con):
    unit, R = unit_of(con), rules()
    plans = live_plans(con)
    xc = crosscheck(con)
    by_src_plans, by_src_xc = defaultdict(list), defaultdict(list)
    for p in plans:
        by_src_plans[p["source"]].append(p)
    for x in xc:
        by_src_xc[x["source"]].append(x)
    cov = coverage(con, plans)
    srcs = []
    for name in sources(con):
        h = hist_metrics(history_rows(con, source=name), unit, R)
        lv = live_stats(by_src_plans[name], unit)
        x = xc_counts(by_src_xc[name])
        concl, reason = conclude(lv, x["bad"], h["win_odds_lo"] or h["avg_odds_lo"], R)
        c = {k: v for k, v in cov.get(name, {}).items() if k not in ("days", "series")}
        srcs.append({"source": name, "series": series_of(con, name), "hist": h, "live": lv,
                     "xc": x, "conclusion": concl, "reason": reason, "cov": c or None,
                     "flag": selective_flag(c, lv)})
    order = {c: i for i, c in enumerate(CONCLUSIONS)}
    srcs.sort(key=lambda s: (order[s["conclusion"]], -(s["live"]["decided"] or 0),
                             -(s["hist"]["decided"] or 0)))
    days = day_list(con)
    last_recv = con.execute("SELECT MAX(received) FROM plans").fetchone()[0]
    last_check = con.execute("SELECT MAX(x) FROM (SELECT MAX(checked) x FROM match_results "
                             "UNION SELECT MAX(checked) FROM match_finals)").fetchone()[0]
    return {"unit": unit, "rules": R,
            "hist_total": evaluate(history_rows(con), unit),
            "live_total": live_stats(plans, unit), "xc_total": xc_counts(xc),
            "sources": srcs, "days": days, "last_received": last_recv, "last_check": last_check,
            "conclusion_counts": Counter(s["conclusion"] for s in srcs)}


def day_list(con):
    return [r[0] for r in con.execute(
        "SELECT sale_date FROM plans UNION SELECT sale_date FROM images ORDER BY sale_date DESC")]


def day_view(con, sale_date):
    unit = unit_of(con)
    matches = [dict(r) for r in con.execute("""
        SELECT m.mid, sl.sale_date, sl.number, m.league, m.home, m.away, m.kickoff, m.line,
               m.url, m.schedule_url, r.state, r.ft AS off_ft, r.had, r.hhad, r.ttg, r.hafu, r.crs, r.checked,
               f.ht, f.ft, f.source AS final_source, f.checked AS final_checked
          FROM match_slots sl JOIN matches m ON m.mid=sl.mid
          LEFT JOIN match_results r ON r.mid=m.mid
          LEFT JOIN match_finals f ON f.mid=m.mid
         WHERE sl.sale_date=? ORDER BY sl.number""", (sale_date,))]
    plans = live_plans(con, date=sale_date)
    by = defaultdict(list)
    for p in plans:
        by[p["source"]].append(p)
    rows = []
    for name, ps in by.items():
        s = live_stats(ps, unit)
        s["source"] = name
        rows.append(s)
    rows.sort(key=lambda s: (-s["plans"], s["source"]))
    got = set(by)
    cov = coverage(con)
    absent, new = [], []
    for name, c in cov.items():
        cell = c["days"].get(sale_date)
        if c["start"] == sale_date:
            new.append(name)
        if cell and not cell["came"]:
            k = 0                                  # 截至这天连续几天没来
            for d in sorted((x for x in c["days"] if x <= sale_date), reverse=True):
                if c["days"][d]["came"]:
                    break
                k += 1
            absent.append({"source": name, "streak": k, "status": cell["status"], "self": cell["self"],
                           "last_came": max((d for d in c["days"] if d < sale_date and c["days"][d]["came"]), default=None)})
    absent.sort(key=lambda a: (-a["streak"], a["source"]))
    basketball_count = con.execute("SELECT COUNT(*) FROM basketball_records WHERE kind IN ('当日收单','历史原帖') AND play_date=? AND json_extract(record,'$.verdict') IS NOT '待核对'",
                                   (sale_date,)).fetchone()[0]
    pending=[]
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}",sale_date or ""):
        csvfile=ROOT.parent/"日报"/sale_date/"待人工.csv"
        if csvfile.is_file():
            import csv
            with csvfile.open(encoding="utf-8-sig") as stream:
                pending=[{"id":row["原图编号"],"time":row["原帖时间"],"why":row["原因"]} for row in csv.DictReader(stream)]
    return {"sale_date": sale_date, "matches": matches, "review_pending":pending, "plans": plans, "sources": rows,
            "basketball_count": basketball_count,
            "missing": [n for n in sources(con) if n not in got],
            "absent": absent, "new": sorted(new),
            "short": {n: cov[n]["days"][sale_date]["short"] for n in got
                      if n in cov and cov[n]["days"].get(sale_date, {}).get("short")},
            "total": live_stats(plans, unit)}


def calendar(con):
    """收单日历：每家每天收到几单、赛前还是迟到、结果如何。"""
    days = sorted(day_list(con))
    cells = defaultdict(dict)
    posts = defaultdict(Counter)
    for p in live_plans(con):
        if p["elig"] == "历史原帖":
            posts[p["source"], p["sale_date"]][p["post_result"]] += 1
        c = cells[p["source"]].setdefault(p["sale_date"], Counter())
        c["n"] += 1
        c[p["elig"]] += 1
        if p["elig"] == "赛前":
            c[p["verdict"]] += 1
    cov = coverage(con)
    out = []
    for name in sources(con):
        c = cov.get(name, {})
        out.append({"source": name,
                    "cells": {d: {**dict(cells[name].get(d, {})), "posts": posts.get((name, d), {}),
                                  **(c.get("days", {}).get(d) or {"status": "未跟踪"})}
                              for d in days}})
    return {"days": days, "rows": out}


def source_detail(con, name):
    unit, R = unit_of(con), rules()
    rows = history_rows(con, source=name)
    if not rows and name not in sources(con):
        return {"error": "没有这家"}
    h = hist_metrics(rows, unit, R)
    seq = period_seq([r for r in rows if r.get("verdict")])
    strip = [{"date": r["play_date"], "series": r["series"], "raw": r["plan"], "kind": v,
              "mark": r["result_printed"], "odds": float(r["odds"][0]) if r["odds"] and v == "命中" else None}
             for r, v in seq]
    curve, cum = [], 0.0
    for r in rows:
        if not r.get("take"):
            continue
        if r["verdict"] == "未中":
            for _ in range(r["take"]):
                cum -= unit
                curve.append({"date": r["play_date"], "kind": "未中", "series": r["series"],
                              "raw": r["plan"], "net": -unit, "cum": cum, "odds": None})
        else:
            net = float(r["returns"][0] - r["cost"])
            cum += net
            curve.append({"date": r["play_date"], "kind": r["verdict"], "series": r["series"],
                          "raw": r["plan"], "net": net, "cum": cum,
                          "odds": float(r["odds"][0]) if r["odds"] else None})
    for i, p in enumerate(curve, 1):
        p["i"] = i
    series_stat = []
    for s in series_of(con, name):
        sub = hist_metrics(history_rows(con, series=s), unit, R)
        sub["series"] = s
        series_stat.append(sub)
    plans = live_plans(con, source=name)
    lv = live_stats(plans, unit)
    xc = crosscheck(con, source=name)
    x = xc_counts(xc)
    concl, reason = conclude(lv, x["bad"], h["win_odds_lo"] or h["avg_odds_lo"], R)
    hist_table = [{"date": r["play_date"], "series": r["series"], "plan": r["plan"],
                   "stake": r["stake"], "amount": r["amount"], "mark": r["result_printed"],
                   "verdict": r.get("verdict"), "n": r.get("n"), "rule": mark_rule(r),
                   "kind": r["kind"], "basis": r.get("override_basis")}
                  for r in rows][::-1]
    # 按来源、系列及期间去重，保留最近一张自报汇总，与逐单指标分开。
    periods = {}
    for ar in con.execute("SELECT series_name,period_summaries FROM image_archives WHERE source_name=? "
                          "AND period_summaries IS NOT NULL ORDER BY sale_date,seq", (name,)):
        for period in json.loads(ar["period_summaries"]):
            periods[(ar["series_name"], period["period"])] = dict(period, series=ar["series_name"])
    cv = coverage(con, plans).get(name)
    return {"source": name, "hist": h, "curve": curve, "strip": strip, "series": series_stat,
            "cov": cv, "flag": selective_flag(cv, lv),
            "period_summaries": list(periods.values()),
            "live": lv, "plans": plans[::-1], "xc": xc[::-1], "xc_counts": x,
            "conclusion": concl, "reason": reason, "hist_rows": hist_table}


def watchlist(con):
    unit = unit_of(con)
    plans = live_plans(con)
    out = []
    for f in sorted((ROOT / "观察名单").glob("*.json")):
        doc = json.loads(f.read_text())
        start = doc.get("history_through") or ""
        members = []
        for m in doc.get("members", []):
            ps = [p for p in plans if p["source"] == m["group"] and p["sale_date"] > start]
            members.append({**m, "live": live_stats(ps, unit)})
        out.append({"file": f.name, "locked": doc.get("locked"), "history_through": start,
                    "rule": doc.get("rule"), "members": members})
    return out


def rules_view(con):
    R = rules()
    rows = [r for r in history_rows(con) if r["kind"] == "方案"]
    by_rule = defaultdict(Counter)
    for r in rows:
        by_rule[mark_rule(r)][str(r["result_printed"])] += 1
    pend = [{"id": r["id"], "source": r["source"], "series": r["series"], "date": r["play_date"],
             "plan": r["plan"], "mark": r["result_printed"], "note": r["note"]}
            for r in rows if verdict_of(r)[0] == "待判"]
    ov = [{"id": r["id"], "source": r["source"], "series": r["series"], "date": r["play_date"],
           "plan": r["plan"], "mark": r["result_printed"], "verdict": r["override_verdict"],
           "n": r["override_n"], "basis": r["override_basis"]}
          for r in rows if r["override_verdict"]]
    return {"rules": R, "unit": unit_of(con),
            "marks": {k: v.most_common() for k, v in by_rule.items()},
            "pending": pend, "overrides": ov}


# ---------- 路由：服务和快照共用 ----------

def route(con, path, q=None):
    refresh_marks()
    q = q or {}
    if path == "/api/overview":
        return overview(con)
    if path == "/api/basketball":
        return [json.loads(r[0]) for r in con.execute(
            "SELECT record FROM basketball_records ORDER BY play_date DESC,series,id")]
    if path == "/api/days":
        return day_list(con)
    if path == "/api/day":
        d = q.get("date") or (day_list(con)[:1] or [None])[0]
        return day_view(con, d) if d else {"error": "库里还没有当期收单"}
    if path == "/api/calendar":
        return calendar(con)
    if path == "/api/check":
        return crosscheck(con)
    if path == "/api/source":
        return source_detail(con, q.get("name") or "")
    if path == "/api/watch":
        return watchlist(con)
    if path == "/api/rules":
        return rules_view(con)
    return None


def bundle(con):
    """快照用：把页面可能请求的每一个地址都先算好。"""
    out = {}
    for p in ("/api/overview", "/api/days", "/api/calendar", "/api/check", "/api/watch", "/api/rules", "/api/basketball"):
        out[p] = route(con, p)
    for d in out["/api/days"]:
        out[f"/api/day?date={d}"] = route(con, "/api/day", {"date": d})
    for name in sources(con):
        out[f"/api/source?name={name}"] = route(con, "/api/source", {"name": name})
    return out
