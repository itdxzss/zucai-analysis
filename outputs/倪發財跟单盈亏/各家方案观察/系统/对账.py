"""对账：把库里算出来的数字，跟《各家历史方案参考.xlsx》已经核对过的数字逐个比。

    python3 -B 系统/对账.py

全部一致才算建库成功。任何一格对不上，先别信页面。
"""
import math
import sys
from pathlib import Path

from openpyxl import load_workbook

SYS = Path(__file__).resolve().parent
ROOT = SYS.parent
sys.path.insert(0, str(SYS))

from 导入 import connect                                   # noqa: E402
from 口径 import evaluate                                   # noqa: E402

# Excel 表头 → evaluate() 的字段
COLS = {
    2: "hit_rate", 3: "avg_odds_lo", 4: "net_lo", 5: "net_hi", 6: "stake",
    7: "return_lo", 8: "computable", 9: "decided", 10: "wins", 11: "misses",
    12: "even", 13: "pending", 14: "unfunded", 15: "quotes", 16: "avg_odds_hi",
    17: "return_hi", 18: "roi_lo", 19: "row_hit_rate", 20: "row_net_lo",
    21: "rows", 22: "miss_rows",
}
SUMMARY_ONLY = {"历史汇总", "命中率榜", "模拟盈亏榜", "历史索引", "原图与说明", "扫盘分项"}


def same(a, b):
    if b is None or b == "":
        return a is None or a == ""
    if isinstance(b, (int, float)):
        return isinstance(a, (int, float)) and math.isclose(a, float(b), rel_tol=1e-9, abs_tol=1e-6)
    return a == b


def load_rows(con, where="", args=()):
    sql = ("SELECT h.*, s.name AS series, src.name AS source FROM history_rows h "
           "JOIN series s ON s.id=h.series_id JOIN sources src ON src.id=s.source_id "
           + where + " ORDER BY h.play_date, h.day_index, h.id")
    return [dict(r) for r in con.execute(sql, args)]


def prep(rows, unit):
    return evaluate(rows, unit)


def main():
    con = connect()
    wb = load_workbook(ROOT / "各家历史方案参考.xlsx", data_only=True)
    unit = wb["历史汇总"]["B4"].value
    assert unit and unit > 0, "历史汇总 B4 的每期模拟金额读不到"
    print(f"每期模拟金额 {unit} 元，口径以《各家历史方案参考.xlsx》为准\n")

    checked = bad = 0
    per_source = {}

    for name in wb.sheetnames:
        if name in SUMMARY_ONLY:
            continue
        ws = wb[name]
        rows = load_rows(con, "WHERE src.name=?", (name,))
        got = prep(rows, unit)
        per_source[name] = got
        for col, key in COLS.items():
            want, actual = ws.cell(5, col).value, got[key]
            checked += 1
            if not same(actual, want):
                bad += 1
                print(f"  ✗ {name}!{ws.cell(5,col).coordinate} {key}: 库 {actual!r} ≠ 表 {want!r}")
        # 多系列的来源，第 6 行起逐个系列
        own = {x[0] for x in con.execute(
            "SELECT s.name FROM series s JOIN sources src ON src.id=s.source_id "
            "WHERE src.name=?", (name,))}
        r = 6
        while ws.cell(r, 1).value in own:
            sname = ws.cell(r, 1).value
            sub = prep(load_rows(con, "WHERE s.name=?", (sname,)), unit)
            for col, key in COLS.items():
                want, actual = ws.cell(r, col).value, sub[key]
                checked += 1
                if not same(actual, want):
                    bad += 1
                    print(f"  ✗ {name}/{sname}!{ws.cell(r,col).coordinate} {key}: 库 {actual!r} ≠ 表 {want!r}")
            r += 1

    # 首页合计
    total = prep(load_rows(con), unit)
    sh = wb["历史汇总"]
    for col in range(2, 9):
        want, actual = sh.cell(7, col).value, total[COLS[col]]
        checked += 1
        if not same(actual, want):
            bad += 1
            print(f"  ✗ 历史汇总!{sh.cell(7,col).coordinate} {COLS[col]}: 库 {actual!r} ≠ 表 {want!r}")

    print(f"\n共比对 {checked} 格，不一致 {bad} 格。")
    if bad:
        raise SystemExit("对账未通过")
    print("对账通过：库与 Excel 完全一致。")
    print(f"合计：{total['decided']} 期已判，命中率 "
          f"{(total['hit_rate'] or 0)*100:.2f}%，模拟净盈亏下限 {total['net_lo']:,.0f} 元。")


if __name__ == "__main__":
    main()
