"""按实际北京时间封存六爻，回看每日实测和指定加测的赛前原件。"""

import argparse
import json
import math
import secrets
import sqlite3
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path


BEIJING = timezone(timedelta(hours=8))
FIRST_SLOT = "10:20"
SECOND_SLOT = "14:20"
LEDGER = Path(__file__).with_name("赛前原件.sqlite3")
STEMS = "甲乙丙丁戊己庚辛壬癸"
BRANCHES = "子丑寅卯辰巳午未申酉戌亥"
PHASE = dict(zip(STEMS + BRANCHES, "木木火火土土金金水水水土木木土火火土金金土水"))
GENERATES = dict(zip("木火土金水", "火土金水木"))
CONTROLS = dict(zip("木火土金水", "土金水木火"))
LODGINGS = dict(zip(STEMS, "寅辰巳未巳未申戌亥丑"))

# 卦象的最低位是初爻。每宫按本宫至归魂的顺序排列。
TRIGRAMS = "坤震坎兑艮离巽乾"
PALACES = {
    "乾": "乾为天 天风姤 天山遁 天地否 风地观 山地剥 火地晋 火天大有",
    "坎": "坎为水 水泽节 水雷屯 水火既济 泽火革 雷火丰 地火明夷 地水师",
    "艮": "艮为山 山火贲 山天大畜 山泽损 火泽睽 天泽履 风泽中孚 风山渐",
    "震": "震为雷 雷地豫 雷水解 雷风恒 地风升 水风井 泽风大过 泽雷随",
    "巽": "巽为风 风天小畜 风火家人 风雷益 天雷无妄 火雷噬嗑 山雷颐 山风蛊",
    "离": "离为火 火山旅 火风鼎 火水未济 山水蒙 风水涣 天水讼 天火同人",
    "坤": "坤为地 地雷复 地泽临 地天泰 雷天大壮 泽天夬 水天需 水地比",
    "兑": "兑为泽 泽水困 泽地萃 泽山咸 水山蹇 地山谦 雷山小过 雷泽归妹",
}
MASKS = (0, 1, 3, 7, 15, 31, 23, 16)
SELF_LINES = (6, 1, 2, 3, 4, 5, 4, 3)
LINE_BRANCHES = {
    "乾": "子寅辰午申戌", "震": "子寅辰午申戌", "坤": "未巳卯丑亥酉",
    "巽": "丑亥酉未巳卯", "坎": "寅辰午申戌子", "离": "卯丑亥酉未巳",
    "艮": "辰午申戌子寅", "兑": "巳卯丑亥酉未",
}
HEXAGRAMS = {}
for trigram_index, trigram in enumerate(TRIGRAMS):
    pure = trigram_index | (trigram_index << 3)
    for mask, name, line in zip(MASKS, PALACES[trigram].split(), SELF_LINES):
        HEXAGRAMS[pure ^ mask] = (name, line)


def liuyao(coins):
    totals = [sum(row) for row in coins]
    original = sum((total % 2) << i for i, total in enumerate(totals))
    changed = original ^ sum((total in (6, 9)) << i for i, total in enumerate(totals))
    name, self_line = HEXAGRAMS[original]
    other_line = (self_line + 2) % 6 + 1

    def branch_at(bits, line):
        trigram = TRIGRAMS[(bits & 7) if line <= 3 else (bits >> 3)]
        return LINE_BRANCHES[trigram][line - 1]

    def read_line(line):
        moves = totals[line - 1] in (6, 9)
        return {
            "位": line, "动": moves, "本支": branch_at(original, line),
            "取支": branch_at(changed if moves else original, line),
        }

    own, other = read_line(self_line), read_line(other_line)
    home, away = PHASE[own["取支"]], PHASE[other["取支"]]
    if home == away:
        pick = "平局"
    elif CONTROLS[home] == away or GENERATES[away] == home:
        pick = "主胜"
    else:
        pick = "客胜"
    return {"三钱": coins, "六爻值": totals, "本卦": name, "变卦": HEXAGRAMS[changed][0],
            "动爻": [i + 1 for i, x in enumerate(totals) if x in (6, 9)],
            "世": own, "应": other, "判定": pick}


def draw_time(scheduled_slot=None):
    moment = datetime.now(BEIJING)
    local_time = moment.time()
    if scheduled_slot == FIRST_SLOT and local_time >= time(11):
        raise ValueError("已过首场起卦时段，跳过今日首场，已有原件仍可回看。")
    if time(11) <= local_time < time(13):
        raise ValueError("北京时间午时（11:00 至 13:00 前）禁止起卦，已有原件仍可回看。")
    if scheduled_slot and local_time < time.fromisoformat(scheduled_slot):
        raise ValueError(f"当前北京时间 {moment:%H:%M:%S}，请等到 {scheduled_slot} 再开始定时起卦。")
    return moment


# 保留旧版排课和计分函数，供复核已封存的大六壬记录。
def four_lessons(moment, general):
    # 香港天文台《2026年11月月历》载 2026-11-23 为辛丑日。实验按民用日换日。
    distance = (moment.date() - date(2026, 11, 23)).days
    stem, branch = STEMS[(7 + distance) % 10], BRANCHES[(1 + distance) % 12]
    hour = BRANCHES[((moment.hour + 1) // 2) % 12]
    offset = BRANCHES.index(general) - BRANCHES.index(hour)

    def top(base):
        return BRANCHES[(BRANCHES.index(base) + offset) % 12]

    upper_stem, upper_branch = top(LODGINGS[stem]), top(branch)
    return {"日柱": stem + branch, "月将": general, "占时": hour, "干上神": upper_stem,
            "四课": [stem + upper_stem, upper_stem + top(upper_stem),
                    branch + upper_branch, upper_branch + top(upper_branch)]}


def liuren(chart, transmissions):
    stem, branch = chart["日柱"]

    def support(side):
        score = 0
        for symbol in transmissions:
            element = PHASE[symbol]
            if element == side or GENERATES[element] == side:
                score += 1
            elif CONTROLS[element] == side:
                score -= 1
        return score

    home, away = support(PHASE[branch]), support(PHASE[stem])
    pick = "主胜" if home > away else "客胜" if away > home else "平局"
    return dict(chart, 三传=transmissions, 主分=home, 客分=away, 判定=pick)


def find_record(database, issue, number=None):
    row = database.execute("SELECT record FROM draws WHERE issue = ?", (issue,)).fetchone()
    if row:
        daily = json.loads(row[0])
        if number is None or daily["场次"]["编号"] == number:
            return daily
    if number is None:
        return None
    # 早期档案只有每日样本表。
    has_supplements = database.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'supplemental_draws'"
    ).fetchone()
    if has_supplements:
        row = database.execute(
            "SELECT record FROM supplemental_draws WHERE issue = ? AND match_num = ?", (issue, number)
        ).fetchone()
        if row:
            return json.loads(row[0])
    return None


def lock(args):
    issue = date.fromisoformat(args.issue).isoformat()
    kickoff = datetime.fromisoformat(args.kickoff)
    if kickoff.tzinfo is None:
        kickoff = kickoff.replace(tzinfo=BEIJING)
    kickoff = kickoff.astimezone(BEIJING)
    fixture = {"竞彩日期": issue, "编号": args.number, "主队": args.home, "客队": args.away,
               "开球": kickoff.isoformat(timespec="minutes")}
    with sqlite3.connect(LEDGER, timeout=15) as database:
        database.execute("CREATE TABLE IF NOT EXISTS draws (issue TEXT PRIMARY KEY, record TEXT NOT NULL)")
        database.execute("BEGIN IMMEDIATE")
        daily = find_record(database, issue)
        if not args.supplemental and daily and daily["场次"] != fixture:
            raise ValueError("当日已经封存其他场次。")
        previous = find_record(database, issue, args.number)
        if previous:
            if previous["场次"] != fixture:
                raise ValueError("此编号已封存，比赛信息与原件不符。")
            if not args.supplemental and daily is None:
                # 同场先作为加测锁定时，每日样本引用同一份原件，保留已有的加测快照。
                database.execute("INSERT INTO draws VALUES (?, ?)", (issue, json.dumps(previous, ensure_ascii=False)))
            return previous
        if bool(args.odds) != bool(args.odds_source):
            raise ValueError("赔率与其来源须一起填写。")
        if args.odds and any(not math.isfinite(x) or x <= 1 for x in args.odds):
            raise ValueError("请检查胜、平、负三项十进制平均欧赔。")
        slot = getattr(args, "scheduled_slot", None)
        now = draw_time(slot)
        if now.date().isoformat() != issue or now >= kickoff:
            raise ValueError("只可封存北京当日竞彩赛程中尚未开球的比赛。")
        coins = [[2 + secrets.randbits(1) for _ in range(3)] for _ in range(6)]
        record = {"场次": fixture, "封存": now.isoformat(timespec="seconds"),
                  "联赛": args.league, "六爻": liuyao(coins), "赛程出处": args.fixture_source,
                  "赔率": args.odds, "赔率出处": args.odds_source}
        if args.supplemental:
            category = "每日次场" if slot == SECOND_SLOT else "应邀加测"
            record.update({"类别": category, "玩法": "不让球胜平负"})
            database.execute("CREATE TABLE IF NOT EXISTS supplemental_draws "
                             "(issue TEXT NOT NULL, match_num TEXT NOT NULL, record TEXT NOT NULL, "
                             "price_snapshot TEXT, PRIMARY KEY(issue, match_num))")
            database.execute("INSERT INTO supplemental_draws (issue, match_num, record) VALUES (?, ?, ?)",
                             (issue, args.number, json.dumps(record, ensure_ascii=False)))
        else:
            database.execute("INSERT INTO draws VALUES (?, ?)", (issue, json.dumps(record, ensure_ascii=False)))
        return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    save = commands.add_parser("封存", help="开球前摇一次六爻并封存，已有原件则直接返回")
    for name in ("issue", "number", "league", "home", "away", "kickoff", "fixture_source"):
        save.add_argument(name)
    save.add_argument("--odds", type=float, nargs=3, metavar=("主胜", "平局", "客胜"))
    save.add_argument("--odds-source")
    save.add_argument("--supplemental", action="store_true", help="按日期和编号封存次场或加测")
    save.add_argument("--scheduled-slot", choices=(FIRST_SLOT, SECOND_SLOT),
                      help="北京时间首场 10:20 至 11:00 前，次场从 14:20 开始。午时禁止起卦，按实际系统时间封存")
    read = commands.add_parser("回看", help="读取指定竞彩日期的赛前原件")
    read.add_argument("issue")
    read.add_argument("number", nargs="?", help="指定编号可同时查每日和加测原件")
    args = parser.parse_args()
    if args.action == "回看":
        with sqlite3.connect(LEDGER.as_uri() + "?mode=ro", uri=True) as database:
            result = find_record(database, args.issue, args.number)
    else:
        result = lock(args)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
