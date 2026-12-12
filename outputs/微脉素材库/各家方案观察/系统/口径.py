"""判定口径。所有"怎么算"的规则都在这里，页面和对账都从这里取。

改这里的规则等于改口径，改完必须跑一次 对账.py。

两类数据，分开看：
- 自报历史：各家战绩图上的往期记录。没有赛前证据，一律当"存疑"，只作参考。
- 实测：我们赛前收到的单，按体彩官方赛果判定。真假只能靠这部分验证。
"""
import json
import math
import re
from decimal import Decimal as D, ROUND_HALF_UP
from pathlib import Path

# ---------- 自报历史：原图末栏怎么读 ----------

# 标记与 Excel 共用。本机常驻看板在每次请求开始时检查，新增来源无需重启服务。
MARKS_FILE = Path(__file__).resolve().parents[1] / "维护" / "历史末栏标记.json"
_marks_version = None
WIN_MARK, WIN_ALIAS, MISS_WORDS = {}, {}, {}


def refresh_marks():
    global _marks_version, WIN_MARK, WIN_ALIAS, MISS_WORDS
    stat = MARKS_FILE.stat()
    version = (stat.st_ino, stat.st_mtime_ns, stat.st_size)
    if version != _marks_version:
        marks = json.loads(MARKS_FILE.read_text(encoding="utf-8"))
        WIN_MARK, WIN_ALIAS, MISS_WORDS = marks["wins"], marks["aliases"], marks["misses"]
        _marks_version = version


refresh_marks()

# 用户口径（12-07）：末栏出现数字的，数字是几，就是连续几期没中（"否2""周6"同理）。
DIGITS = re.compile(r"[1-9][0-9]*")
AMOUNT_RANGE = re.compile(r"([0-9]+(?:\.[0-9]+)?)(?:[–—～-]([0-9]+(?:\.[0-9]+)?))?")


def cents(x):
    return x.quantize(D("0.01"), rounding=ROUND_HALF_UP)


def odds_of(row):
    """含本金赔率区间。只有"方案"行且投入、金额都在时才可折算。"""
    stake, amount = row.get("stake"), row.get("amount")
    if row.get("kind") != "方案" or not stake or amount is None:
        return None
    m = AMOUNT_RANGE.fullmatch(str(amount).strip())
    if not m:
        return None
    lo, hi = D(m[1]) / D(str(stake)), D(m[2] or m[1]) / D(str(stake))
    return (lo, hi) if 1 <= lo <= hi else None


def verdict_of(row):
    """回读原图末栏，得到 (判定, 期数)。判定：命中 / 未中 / 保本 / 待判 / 休息。"""
    if row.get("kind") != "方案":
        return "休息", 0
    if row.get("override_verdict"):
        v = row["override_verdict"]
        return v, int(row.get("override_n") or (1 if v != "待判" else 0))
    if row.get("sweep_grade") in ("命中", "未中"):
        return row["sweep_grade"], 1
    mark = str(row.get("result_printed") or "").strip()
    source = row.get("source")
    if mark == WIN_MARK.get(source) \
            or mark in WIN_ALIAS.get(source, ()):
        return "命中", 1
    if mark == "人工保本":
        return "保本", 1
    if mark in MISS_WORDS:
        return "未中", MISS_WORDS[mark]
    if re.fullmatch(r"[0-9]+球", mark):
        return "待判", 0
    m = DIGITS.search(mark)
    if m:
        return "未中", int(m[0])
    return "待判", 0


def mark_rule(row):
    """给"口径说明"页用：这一行末栏是按哪条规则读的。"""
    if row.get("kind") != "方案":
        return "休息行"
    if row.get("override_verdict"):
        return "补判"
    if row.get("sweep_grade") in ("命中", "未中"):
        return "扫盘复盘"
    mark = str(row.get("result_printed") or "").strip()
    source = row.get("source")
    if mark == WIN_MARK.get(source):
        return "本家中字"
    if mark in WIN_ALIAS.get(source, ()):
        return "笔误按中"
    if mark == "人工保本":
        return "保本"
    if mark in MISS_WORDS:
        return "数字=连挂期数" if MISS_WORDS[mark] > 1 else "没中字样"
    if DIGITS.search(mark):
        return "数字=连挂期数"
    return "待判"


def _assign_take(r, priced, unit):
    """单行是否计资、计多少。priced 必须按系列判断，见 evaluate()。"""
    s, n, q = r["verdict"], r["n"], r["odds"]
    take = n if priced and (s in ("未中", "保本") or (s == "命中" and q)) else 0
    r["take"] = take
    r["cost"] = cents(unit * take) if take else None
    if not take:
        r["returns"] = None
    elif s == "未中":
        r["returns"] = (D(0), D(0))
    elif s == "保本":
        r["returns"] = (r["cost"], r["cost"])
    else:
        r["returns"] = tuple(cents(unit * v) for v in q)


def evaluate(recs, unit):
    """按一家（或一系列）的全部自报行算统计量。"""
    unit = D(str(unit))
    for r in recs:
        r["verdict"], r["n"] = verdict_of(r)
        r["odds"] = odds_of(r)

    # 有没有报价按"系列"判断，不是按来源。整系列一条报价都没有，
    # 该系列一律不计资——否则会拿别家的赔率去推这个系列。
    by_series = {}
    for r in recs:
        by_series.setdefault((r.get("source"), r.get("series")), []).append(r)
    any_priced = False
    for group in by_series.values():
        priced = any(r["odds"] for r in group)
        any_priced = any_priced or priced
        for r in group:
            _assign_take(r, priced, unit)

    wins = sum(r["verdict"] == "命中" for r in recs)
    miss = sum(r["n"] for r in recs if r["verdict"] == "未中")
    miss_rows = sum(r["verdict"] == "未中" for r in recs)
    even = sum(r["verdict"] == "保本" for r in recs)
    pending = sum(r["verdict"] == "待判" for r in recs)
    sim = [r for r in recs if r["take"]]
    quotes = [r["odds"] for r in recs if r["odds"]]
    avg = [sum(q[k] for q in quotes) / len(quotes) if quotes else None for k in (0, 1)]
    # 中的那些期的赔率：命中率 × 它 = 每投 1 元回多少（与按图示金额模拟一致），保本线 = 1 ÷ 它
    won = sorted(r["odds"][0] for r in recs if r["verdict"] == "命中" and r["odds"])
    count = sum(r["take"] for r in sim)
    cost = sum(r["cost"] for r in sim) if sim else None
    ret = [sum(r["returns"][k] for r in sim) if sim else None for k in (0, 1)]
    net = [v - cost if sim else None for v in ret]

    def num(x):
        return float(x) if isinstance(x, D) else x

    decided = wins + miss + even
    dates = [r["play_date"] for r in recs if r.get("kind") == "方案" and r.get("play_date")]
    return {
        "hit_rate": num(wins / (wins + miss) if wins + miss else None),
        "row_hit_rate": num(wins / (wins + miss_rows) if wins + miss_rows else None),
        "avg_odds_lo": num(avg[0]),
        "avg_odds_hi": num(avg[1]),
        "net_lo": num(net[0]),
        "net_hi": num(net[1]),
        "stake": num(cost),
        "return_lo": num(ret[0]),
        "return_hi": num(ret[1]),
        "computable": count,
        "decided": decided,
        "wins": wins,
        "misses": miss,
        "miss_rows": miss_rows,
        "even": even,
        "pending": pending,
        "unfunded": decided - count,
        "quotes": len(quotes),
        "win_odds_lo": num(sum(won) / len(won)) if won else None,
        "win_quotes": len(won),
        "win_odds_min": num(won[0]) if won else None,
        "win_odds_med": num(_median(won)) if won else None,
        "win_odds_max": num(won[-1]) if won else None,
        "ret_per_unit": num(ret[0] / cost) if sim and cost else None,
        "roi_lo": num(net[0] / cost) if sim else None,
        "row_net_lo": num(cents(ret[0]) - unit * len(sim)) if sim else None,
        "rows": sum(r["kind"] == "方案" for r in recs),
        "funded_rows": len(sim),
        "priced": any_priced,
        "first_date": min(dates) if dates else None,
        "last_date": max(dates) if dates else None,
    }


def _median(xs):
    n = len(xs)
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2


def period_seq(recs):
    """evaluate() 之后调用。把逐行记录摊成逐期：未中写 N 的摊成 N 期。按日期排好序传进来。"""
    out = []
    for r in recs:
        if r["verdict"] in ("命中", "保本"):
            out.append((r, r["verdict"]))
        elif r["verdict"] == "未中":
            out.extend((r, "未中") for _ in range(r["n"]))
    return out


def recent_rate(recs, k=30):
    """最近 k 期（摊开后）的命中率，保本不进分母。"""
    seq = [v for _, v in period_seq(recs) if v != "保本"][-k:]
    if not seq:
        return None, 0
    return sum(v == "命中" for v in seq) / len(seq), len(seq)


def recent_odds(recs, k=30):
    """最近 k 期（摊开后）里，中的那些期的平均赔率（含本金）。"""
    seq = [(r, v) for r, v in period_seq(recs) if v != "保本"][-k:]
    q = [float(r["odds"][0]) for r, v in seq if v == "命中" and r.get("odds")]
    return sum(q) / len(q) if q else None


# ---------- 实测：按官方赛果判逐腿与整单 ----------

WDL = lambda x, y: "胜" if x > y else "平" if x == y else "负"   # noqa: E731
CRS_LISTED = {
    "胜": {"1:0", "2:0", "2:1", "3:0", "3:1", "3:2", "4:0", "4:1", "4:2", "5:0", "5:1", "5:2"},
    "平": {"0:0", "1:1", "2:2", "3:3"},
    "负": {"0:1", "0:2", "1:2", "0:3", "1:3", "2:3", "0:4", "1:4", "2:4", "0:5", "1:5", "2:5"},
}


def markets_from_score(ht, ft, line):
    """常规时间半场、全场比分和主队让球数 → 各玩法结果。正式开奖出来以前用。"""
    h, a = map(int, ft.split(":"))
    hh, ha = map(int, ht.split(":"))
    had = WDL(h, a)
    crs = f"{h}:{a}"
    if crs not in CRS_LISTED[had]:
        crs = had + "其他"
    out = {"HAD": had, "TTG": str(h + a) if h + a < 7 else "7+",
           "HAFU": WDL(hh, ha) + had, "CRS": crs}
    if line is not None:
        out["HHAD"] = WDL(h + float(line), a)
    return out


def judge_leg(leg, markets, state):
    if state == "无效":
        return "无效"
    if state != "已开奖":
        return "待开奖"
    main = leg.get("main") or []
    cover = leg.get("cover") or []

    def hit(opts):
        return any(str(markets.get(k, "")) == str(v) for k, v in opts)

    if hit(main):
        return "命中"
    if cover and hit(cover):
        return "仅防守"
    used = list(main) + list(cover)
    if any(markets.get(k) in (None, "") for k, _ in used):
        return "待核对"
    return "未中"


PLAN_PRIORITY = ["无效", "待核对", "待开奖", "未中", "仅防守"]


def judge_plan(leg_verdicts, minimum_hits=None):
    if minimum_hits is not None:
        if not 0<minimum_hits<=len(leg_verdicts):raise ValueError("过关数错误")
        if all(v in ("命中","未中") for v in leg_verdicts):
            return "命中" if leg_verdicts.count("命中")>=minimum_hits else "未中"
    for v in PLAN_PRIORITY:
        if v in leg_verdicts:
            return v
    return "命中"


def elig_of(received, kickoffs):
    """赛前 / 迟到 / 时间待证。收到时间早于各腿里最早的开球，才算赛前单。"""
    if not received or not kickoffs or any(not k for k in kickoffs):
        return "时间待证"
    return "赛前" if str(received)[:16] < min(str(k)[:16] for k in kickoffs) else "迟到"


def wilson(k, n, z=1.645):
    """命中率的 90% 区间（Wilson）。样本少时区间很宽，别只看中间那个数。"""
    if not n:
        return None, None
    p = k / n
    den = 1 + z * z / n
    mid = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return max(0.0, mid - half), min(1.0, mid + half)


# ---------- 每家每天：收没收到 ----------
# 一个系列从我们第一次收到它的单那天起开始跟踪，之后每个销售日都有一个状态。
# 只有"赛前收到"的单进实测。没收到的那天，等它后来的战绩图来补：
#   图上这天有方案            → 漏收（它自报的中/挂只用来对比，不进实测、不进结论）
#   图上这天写休息，或前后都有记录唯独没这天 → 没出方案
#   还没有后来的战绩图         → 待确认
# 末栏写数字 N 的一行代表连挂 N 期，前面那 N-1 期不单列，所以紧挨着它前面的空白天也算"漏收·挂"。

DAY_STATUS = ["赛前收到", "赛后收到", "漏收", "没出方案", "待确认"]


def _days_between(a, b):
    import datetime as _dt
    return (_dt.date.fromisoformat(b) - _dt.date.fromisoformat(a)).days


def day_status(day, pre, late, rows):
    """一个系列某个销售日的状态。

    pre / late：这天我们收到的赛前单、赛后单；rows：这个系列全部自报行（已判过 verdict、n），按日期排好。
    返回 (状态, 它自报的判定或 None, 说明)。
    """
    if pre:
        return "赛前收到", None, ""
    if late:
        return "赛后收到", None, "收到时已经开赛，只展示，不进实测"
    same = [r for r in rows if r["play_date"] == day]
    plans = [r for r in same if r["kind"] == "方案"]
    if plans:
        vs = [r["verdict"] for r in plans]
        v = "命中" if "命中" in vs else "未中" if "未中" in vs else vs[0]
        txt = "；".join(f"{r['plan'] or ''}「{r['result_printed'] or ''}」" for r in plans)
        return "漏收", v, f"它后来的战绩图上这天：{txt}"
    if same:
        return "没出方案", None, "它后来的战绩图上这天写的是休息"
    later = [r for r in rows if r["play_date"] > day]
    if later:
        nxt = later[0]
        if nxt["kind"] == "方案" and nxt["verdict"] == "未中" and (nxt["n"] or 1) > 1 \
                and _days_between(day, nxt["play_date"]) <= nxt["n"] - 1:
            return "漏收", "未中", f"{nxt['play_date']} 那行写「{nxt['result_printed']}」= 连挂 {nxt['n']} 期，这天在里面"
        if any(r["play_date"] < day for r in rows):
            return "没出方案", None, "它后来的战绩图前后都有记录，唯独没有这一天"
    return "待确认", None, "还没收到它之后的战绩图"


# ---------- 结论：值不值得跟 ----------

CONCLUSIONS = ["可跟", "观察中", "样本不足", "不跟", "存疑", "没收到单"]


def conclude(live, xc_bad, hist_odds, rules):
    """只用实测和对账下结论。自报历史不参与，只在页面上并排给参考。

    返回 (结论, 理由)。
    """
    n = live.get("decided") or 0
    if xc_bad:
        return "存疑", f"战绩图与我们赛前收到的单有 {xc_bad} 处对不上"
    if not live.get("plans"):
        return "没收到单", "还没有收到过它的赛前单"
    if n < rules["minLive"]:
        return "样本不足", f"赛前单已判 {n} 单，满 {rules['minLive']} 单再下结论"
    # 保本线 = 1 ÷ 中的那些单的平均赔率（命中率 × 它 = 每投 1 元回多少）；还没中过就用全部报价的平均
    odds = live.get("win_odds") or live.get("avg_odds") or hist_odds
    if not odds:
        return "观察中", "没有报价，算不出保本线，只能看命中率"
    be = 1 / odds
    if live.get("net") is not None and live["net"] <= 0:
        return "不跟", f"实测按图示金额模拟是亏的（{live['net']:,.0f} 元）"
    if live["hit_rate"] < be:
        return "不跟", f"实测命中率 {live['hit_rate']:.0%} 低于保本需要的 {be:.0%}"
    if live["lo"] >= be:
        return "可跟", f"实测命中率区间下限 {live['lo']:.0%} 也高于保本线 {be:.0%}"
    return "观察中", f"实测在保本线 {be:.0%} 以上，但区间下限 {live['lo']:.0%} 还没过线"
