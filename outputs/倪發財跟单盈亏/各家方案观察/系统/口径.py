"""判定口径。

历史部分逐字移植自 维护/复核历史汇总.py 的 odds()、judge()、expected()，
当期部分移植自 维护/生成观察表.mjs 的 judgeOne() 与整单判定优先级。
改这里的规则等于改口径，改完必须跑一次 对账.py。
"""
import re
from decimal import Decimal as D, ROUND_HALF_UP

# 各家原图末栏的“中”字。带 .0 的是系列名，缺 .0 的按来源名兜底。
WIN_MARK = dict(
    粉萝="粉萝", 风拾铃="风拾铃", 钢索球="钢索", 刺梨足球="刺梨", 惊鸿="惊鸿",
    柠檬="柠檬", 东方明珠="东方明珠", 皇冠进球="皇冠", 人工智能="人工智能",
    五彩石="五彩石", 玉指环="玉指环", 特殊指数足球="指数", 高速公路足球="ETC",
    利柏足球="利柏", 水花儿足球="水花儿", 宝利足球="宝利", 金桔足球="金桔",
    胡子哥足球="胡子哥扫盘", 千分楼="中",
)
WIN_MARK["龙吟3.0"] = "龙吟"
WIN_MARK.update({
    "双平喜报足球": "喜报", "菊花足球": "菊花足球", "皇室体育足球": "皇室",
    "阿水文": "中", "阿民财": "吃肉", "斗梦楼": "收米", "年货足球": "红火",
    "百财门": "财", "断刀糖": "断刀糖", "天冒火": "天冒火", "四六货": "中",
    "三目桥": "中", "八足哥": "中", "斗星堂": "斗星堂", "上山龙": "上山龙",
    "红心城": "红心", "好财运": "好财运", "彩红": "彩红",
})

AMOUNT_RANGE = re.compile(r"([0-9]+(?:\.[0-9]+)?)(?:[–—～-]([0-9]+(?:\.[0-9]+)?))?")
MISS_MARK = re.compile(r"(?:否)?([1-9][0-9]*)")


def cents(x):
    return x.quantize(D("0.01"), rounding=ROUND_HALF_UP)


def odds_of(row):
    """含本金赔率区间。只有“方案”行且投入、金额都在时才可折算。"""
    stake, amount = row.get("stake"), row.get("amount")
    if row.get("kind") != "方案" or not stake or amount is None:
        return None
    m = AMOUNT_RANGE.fullmatch(str(amount).strip())
    if not m:
        return None
    lo, hi = D(m[1]) / D(str(stake)), D(m[2] or m[1]) / D(str(stake))
    return (lo, hi) if 1 <= lo <= hi else None


def verdict_of(row):
    """回读原图末栏得到 (判定, 连续未中期数)。"""
    mark = str(row.get("result_printed") or "")
    if row.get("kind") != "方案":
        return "休息", 0
    if row.get("sweep_grade") in ("命中", "未中"):
        return row["sweep_grade"], 1
    if mark == WIN_MARK.get(row.get("series"), WIN_MARK.get(row.get("source"))):
        return "命中", 1
    if mark == "人工保本":
        return "保本", 1
    if mark == "否":
        return "未中", 1
    m = MISS_MARK.fullmatch(mark)
    return ("未中", int(m[1])) if m else ("待判", 0)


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
    """按一家（或一系列）的全部行算统计量。返回 dict，字段与 Excel 各列同名。"""
    unit = D(str(unit))
    for r in recs:
        r["verdict"], r["n"] = verdict_of(r)
        r["odds"] = odds_of(r)

    # 原表口径：有没有报价按“系列”判断，不是按来源。整系列一条报价都没有，
    # 该系列一律不计资——否则会拿别家的赔率去推这个系列。
    by_series = {}
    for r in recs:
        by_series.setdefault(r.get("series"), []).append(r)
    for group in by_series.values():
        priced = any(r["odds"] for r in group)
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
    count = sum(r["take"] for r in sim)
    cost = sum(r["cost"] for r in sim) if sim else None
    ret = [sum(r["returns"][k] for r in sim) if sim else None for k in (0, 1)]
    net = [v - cost if sim else None for v in ret]

    def num(x):
        return float(x) if isinstance(x, D) else x

    decided = wins + miss + even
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
        "roi_lo": num(net[0] / cost) if sim else None,
        "row_net_lo": num(cents(ret[0]) - unit * len(sim)) if sim else None,
        "rows": sum(r["kind"] == "方案" for r in recs),
        "funded_rows": len(sim),
        "priced": priced,
    }


# ---------- 当期：按官方赛果判逐腿与整单 ----------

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


def judge_plan(leg_verdicts):
    for v in PLAN_PRIORITY:
        if v in leg_verdicts:
            return v
    return "命中"
