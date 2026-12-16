"""API-Football 存量导入：把本机 本机/api-football/原始/存量-20261215/ 的原始响应整理进 知识库.db。可重复执行
（先清掉本脚本上次写的内容再写；清理只动本脚本自己写的行）。

用法：python3 系统/API存量导入.py [--db 路径] [--统计输出 路径] [--只清理]
原始文件只放本机（本机/ 已在 .gitignore），本脚本代码可入库，数据不入库。不调用 API-Football。

做的事（每项一个事务，失败只回滚该项）：
  1 配对：API 比赛 <-> 库里 比赛（复用 每日/接口.py 的 pair，D-031/D-032 规则）；球队 表只填 "API-Football编号" 的空值；
    库里没有的已完赛 API 比赛新增 比赛 行（队对不上的新建 X 开头的球队，比赛来源状态"单源（待核）"）。
  2 比赛统计：每场新增一行，渠道 API-Football（schema 有的列）。
  3 首发：新表 比赛首发（首发 11 人+替补）、比赛阵型（阵型、教练）。
  4 球员：新表 API球员（含与 球员 表的对照）、球员逐场数据。
  5 球员赛季数据：新表。
  6 伤停：新表 API伤停。
  7 教练：新表 API教练、API教练履历。
  8 球队外部资料_API：城市、球场、容量等。
  9 API覆盖：各赛事赛季的覆盖统计。
不改 球队资料、首发、首发覆盖、伤停、教练、球员本季数据 等随日期整理的老表（存量自查.py 逐值核对它们）。
"""
import argparse
import collections
import csv
import datetime
import hashlib
import json
import re
import sqlite3
import sys
import unicodedata
from pathlib import Path
from zoneinfo import ZoneInfo

SYS = Path(__file__).resolve().parent
ROOT = SYS.parent
sys.path.insert(0, str(SYS))
from 每日.接口 import DONE, fixture_rows, key as api_key, club_key, name_keys, pair  # noqa: E402

BJ = ZoneInfo('Asia/Shanghai')
CH = 'API-Football'
LOC = 'API存量:'
RAWNAME = '存量-20261215'
RAW = ROOT / '本机/api-football/原始' / RAWNAME
RAWLINK = '本机/api-football/原始/' + RAWNAME + '/'
LEAGUE_FILE = SYS / '接口/赛事对照.json'
NEW_PREFIX = 'X'
CALENDAR = {'巴甲', '挪超', '瑞超', '芬超', '美职', '韩职'}
JP_SEASON = {2024: '2024', 2025: '2025', 2026: '2026特别', 2027: '2026/2027'}
SINGLE = '单源（待核）'
STATS = collections.OrderedDict()

MY_TABLES = ['球员逐场数据', '球员赛季数据', '比赛首发', '比赛阵型', 'API伤停', 'API教练履历', 'API教练', '球队外部资料_API',
             'API覆盖', 'API球员', 'API比赛对照', '球队API对照', 'API导入追踪']

DDL = {
    'API导入追踪': '''CREATE TABLE API导入追踪 (类型 TEXT NOT NULL, 键 TEXT NOT NULL, 值 TEXT, PRIMARY KEY (类型, 键))''',
    '球队API对照': '''CREATE TABLE 球队API对照 (API队编号 INTEGER PRIMARY KEY, 球队ID TEXT REFERENCES 球队, API队名 TEXT, 方法 TEXT NOT NULL,
        对上场数 INTEGER, 写入球队表 INTEGER NOT NULL DEFAULT 0, 备注 TEXT)''',
    'API比赛对照': '''CREATE TABLE API比赛对照 (API比赛编号 INTEGER PRIMARY KEY, 比赛ID TEXT REFERENCES 比赛, 赛事 INTEGER NOT NULL REFERENCES 赛事,
        API联赛编号 INTEGER NOT NULL, API赛季 INTEGER NOT NULL, 开球 TEXT, 状态 TEXT, 主队API编号 INTEGER, 客队API编号 INTEGER,
        主队API名 TEXT, 客队API名 TEXT, 半场比分 TEXT, 全场比分 TEXT, 对上方式 TEXT NOT NULL, 备注 TEXT, 来源ID INTEGER REFERENCES 来源)''',
    'API球员': '''CREATE TABLE API球员 (API球员编号 INTEGER PRIMARY KEY, 姓名 TEXT, 名 TEXT, 姓 TEXT, 出生日期 TEXT, 出生地 TEXT, 出生国 TEXT,
        国籍 TEXT, 身高cm INTEGER, 体重kg INTEGER, 现球队ID TEXT REFERENCES 球队, 球员行号 INTEGER, 对上方法 TEXT, 置信 TEXT, 来源 TEXT NOT NULL)''',
    '比赛阵型': '''CREATE TABLE 比赛阵型 (比赛ID TEXT NOT NULL REFERENCES 比赛, 球队ID TEXT NOT NULL REFERENCES 球队, 主客 TEXT NOT NULL, 阵型 TEXT,
        教练API编号 INTEGER, 教练 TEXT, 首发人数 INTEGER, 替补人数 INTEGER, 来源ID INTEGER NOT NULL REFERENCES 来源, PRIMARY KEY (比赛ID, 球队ID))''',
    '比赛首发': '''CREATE TABLE 比赛首发 (比赛ID TEXT NOT NULL REFERENCES 比赛, 球队ID TEXT NOT NULL REFERENCES 球队, 序号 INTEGER NOT NULL,
        身份 TEXT NOT NULL, API球员编号 INTEGER REFERENCES API球员, 球员 TEXT NOT NULL, 号码 INTEGER, 位置 TEXT, 格位 TEXT,
        来源ID INTEGER NOT NULL REFERENCES 来源, PRIMARY KEY (比赛ID, 球队ID, 序号))''',
    '球员逐场数据': '''CREATE TABLE 球员逐场数据 (比赛ID TEXT NOT NULL REFERENCES 比赛, 球队ID TEXT NOT NULL REFERENCES 球队,
        API球员编号 INTEGER NOT NULL REFERENCES API球员, 分钟 INTEGER, 评分 REAL, 号码 INTEGER, 位置 TEXT, 替补 INTEGER, 队长 INTEGER,
        射门 INTEGER, 射正 INTEGER, 进球 INTEGER, 失球 INTEGER, 助攻 INTEGER, 扑救 INTEGER, 传球 INTEGER, 关键传球 INTEGER,
        "传球准确(原值)" REAL, 抢断 INTEGER, 封堵 INTEGER, 拦截 INTEGER, 对抗 INTEGER, 对抗赢 INTEGER, 过人尝试 INTEGER, 过人成功 INTEGER,
        被过 INTEGER, 被犯规 INTEGER, 犯规 INTEGER, 黄牌 INTEGER, 红牌 INTEGER, 越位 INTEGER, 点球赢得 INTEGER, 点球犯规 INTEGER,
        点球进 INTEGER, 点球失 INTEGER, 点球扑 INTEGER, 来源ID INTEGER NOT NULL REFERENCES 来源, PRIMARY KEY (比赛ID, API球员编号))''',
    '球员赛季数据': '''CREATE TABLE 球员赛季数据 (API球员编号 INTEGER NOT NULL REFERENCES API球员, API联赛编号 INTEGER NOT NULL, API联赛名 TEXT,
        赛事 INTEGER REFERENCES 赛事, API赛季 INTEGER NOT NULL, API队编号 INTEGER NOT NULL, 球队ID TEXT REFERENCES 球队,
        出场 INTEGER, 首发场数 INTEGER, 分钟 INTEGER, 评分 REAL, 号码 INTEGER, 位置 TEXT, 队长 INTEGER, 替补上 INTEGER, 替补下 INTEGER,
        坐板凳 INTEGER, 射门 INTEGER, 射正 INTEGER, 进球 INTEGER, 失球 INTEGER, 助攻 INTEGER, 扑救 INTEGER, 传球 INTEGER, 关键传球 INTEGER,
        "传球准确(原值)" REAL, 抢断 INTEGER, 封堵 INTEGER, 拦截 INTEGER, 对抗 INTEGER, 对抗赢 INTEGER, 过人尝试 INTEGER, 过人成功 INTEGER,
        被过 INTEGER, 被犯规 INTEGER, 犯规 INTEGER, 黄牌 INTEGER, 黄红牌 INTEGER, 红牌 INTEGER, 点球赢得 INTEGER, 点球犯规 INTEGER,
        点球进 INTEGER, 点球失 INTEGER, 点球扑 INTEGER, 来源ID INTEGER NOT NULL REFERENCES 来源,
        PRIMARY KEY (API球员编号, API联赛编号, API赛季, API队编号))''',
    'API伤停': '''CREATE TABLE API伤停 (API比赛编号 INTEGER NOT NULL, 比赛ID TEXT REFERENCES 比赛, API球员编号 INTEGER, 球员 TEXT, API队编号 INTEGER,
        球队ID TEXT REFERENCES 球队, 类型 TEXT, 原因 TEXT, 比赛开球 TEXT, API联赛编号 INTEGER, API赛季 INTEGER,
        来源ID INTEGER NOT NULL REFERENCES 来源, UNIQUE (API比赛编号, API球员编号, API队编号, 类型, 原因))''',
    'API教练': '''CREATE TABLE API教练 (API教练编号 INTEGER PRIMARY KEY, 姓名 TEXT, 名 TEXT, 姓 TEXT, 出生日期 TEXT, 出生地 TEXT, 出生国 TEXT, 国籍 TEXT,
        现API队编号 INTEGER, 现球队ID TEXT REFERENCES 球队)''',
    'API教练履历': '''CREATE TABLE API教练履历 (API教练编号 INTEGER NOT NULL REFERENCES API教练, API队编号 INTEGER NOT NULL, 球队ID TEXT REFERENCES 球队,
        API队名 TEXT, 开始日期 TEXT NOT NULL, 结束日期 TEXT, 现任 INTEGER NOT NULL, 来源ID INTEGER NOT NULL REFERENCES 来源,
        PRIMARY KEY (API教练编号, API队编号, 开始日期))''',
    '球队外部资料_API': '''CREATE TABLE 球队外部资料_API (API队编号 INTEGER NOT NULL, API赛季 INTEGER NOT NULL, 球队ID TEXT REFERENCES 球队, API队名 TEXT,
        简码 TEXT, 国家 TEXT, 成立年 INTEGER, 国家队 INTEGER, 球场API编号 INTEGER, 球场名 TEXT, 球场地址 TEXT, 城市 TEXT, 容量 INTEGER,
        场地类型 TEXT, 来源ID INTEGER NOT NULL REFERENCES 来源, PRIMARY KEY (API队编号, API赛季))''',
    'API覆盖': '''CREATE TABLE API覆盖 (赛事 INTEGER NOT NULL REFERENCES 赛事, 赛季 TEXT NOT NULL, 已完赛场数 INTEGER, 有API统计场数 INTEGER,
        有API首发场数 INTEGER, 有API球员逐场场数 INTEGER, 有API伤停场数 INTEGER, 首发覆盖率 REAL, 说明 TEXT, PRIMARY KEY (赛事, 赛季))''',
}


# ---------- 通用 ----------
def bjt(iso):
    d = datetime.datetime.fromisoformat(iso)
    if d.tzinfo is None:
        d = d.replace(tzinfo=datetime.timezone.utc)
    return d.astimezone(BJ)


def bjs(iso):
    return bjt(iso).isoformat(timespec='seconds')


def nm(s):
    s = unicodedata.normalize('NFKD', s or '').encode('ascii', 'ignore').decode().lower()
    s = re.sub(r"[^a-z0-9 ]", " ", s.replace("'", ""))
    return ' '.join(s.split())


def num(v):
    if v is None or isinstance(v, bool):
        return None if v is None else int(v)
    if isinstance(v, (int, float)):
        return v
    m = re.fullmatch(r'\s*(-?\d+(?:\.\d+)?)\s*(?:%|cm|kg)?\s*', str(v))
    return float(m[1]) if m else None


def iv(v):
    n = num(v)
    return None if n is None else int(round(n))


def dig(d, *path):
    for k in path:
        if not isinstance(d, dict):
            return None
        d = d.get(k)
    return d


def load(path):
    with open(path, encoding='utf-8') as f:
        return json.load(f)


class Item:
    """一个事务；出错回滚并记下原因，不影响别的项。"""
    def __init__(self, db, name):
        self.db, self.name = db, name

    def __enter__(self):
        self.db.execute('BEGIN')
        STATS[self.name] = {}
        return STATS[self.name]

    def __exit__(self, et, ev, tb):
        if et is None:
            self.db.execute('COMMIT')
        else:
            self.db.execute('ROLLBACK')
            STATS[self.name]['失败'] = f'{et.__name__}: {ev}'
            print(f'[失败回滚] {self.name}: {et.__name__}: {ev}', file=sys.stderr)
            import traceback
            traceback.print_exception(et, ev, tb)
        return True


class Sources:
    """来源行：渠道 API-Football，定位 API存量:<文件名或 fixture=编号>，链接是原始文件，时间是请求时间（北京时间）。"""
    def __init__(self, db):
        self.db, self.memo = db, {}

    def get(self, locator, link, when):
        k = locator
        if k not in self.memo:
            self.memo[k] = self.db.execute('INSERT INTO 来源(渠道,原始链接,获取时间,定位) VALUES (?,?,?,?)',
                                           (CH, link, when, LOC + locator)).lastrowid
        return self.memo[k]


# ---------- 清理上次写的内容 ----------
def clear(db):
    with Item(db, '0清理上次导入') as st:
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        mine = f'(SELECT 来源ID FROM 来源 WHERE 定位 LIKE \'{LOC}%\')'
        db.execute(f'DELETE FROM 比赛统计 WHERE 来源ID IN {mine}')
        db.execute(f'DELETE FROM 比赛来源 WHERE 来源ID IN {mine}')
        if 'API导入追踪' in tables:
            new_games = [r[0] for r in db.execute("SELECT 键 FROM API导入追踪 WHERE 类型='新建比赛'")]
            new_teams = [r[0] for r in db.execute("SELECT 键 FROM API导入追踪 WHERE 类型='新建球队'")]
            fills = db.execute("SELECT 键,值 FROM API导入追踪 WHERE 类型='填球队编号'").fetchall()
            for t in MY_TABLES:        # 先删引用别表的明细，再删被引用的（MY_TABLES 已按此排序）
                if t != 'API导入追踪' and t in tables:
                    db.execute(f'DROP TABLE "{t}"')
            kept = 0
            for mid in new_games:
                if (db.execute('SELECT 1 FROM 比赛来源 WHERE 比赛ID=?', (mid,)).fetchone()
                        or db.execute('SELECT 1 FROM 比赛统计 WHERE 比赛ID=?', (mid,)).fetchone()
                        or db.execute('SELECT 1 FROM 赔率 WHERE 比赛ID=?', (mid,)).fetchone()):
                    kept += 1
                    continue
                db.execute('DELETE FROM 比赛 WHERE 比赛ID=?', (mid,))
            st['保留的新建比赛（别的来源已挂上）'] = kept
            for tid in new_teams:
                used = (db.execute('SELECT 1 FROM 比赛 WHERE 主队ID=? OR 客队ID=?', (tid, tid)).fetchone()
                        or db.execute('SELECT 1 FROM 球员 WHERE 球队ID=?', (tid,)).fetchone()
                        or db.execute('SELECT 1 FROM 球队资料 WHERE 球队ID=?', (tid,)).fetchone())
                if not used:
                    db.execute('DELETE FROM 球队 WHERE 球队ID=?', (tid,))
            for tid, val in fills:
                db.execute('UPDATE 球队 SET "API-Football编号"=NULL WHERE 球队ID=? AND "API-Football编号"=?', (tid, val))
            db.execute('DROP TABLE API导入追踪')
        db.execute(f'DELETE FROM 来源 WHERE 定位 LIKE \'{LOC}%\'')
        for t in MY_TABLES:
            if t in tables:
                db.execute(f'DROP TABLE IF EXISTS "{t}"')


# ---------- 读原始 ----------
def league_table():
    rows = load(LEAGUE_FILE)['赛事']
    known = {r['API联赛编号']: r['简称'] for r in rows}
    ours = {r['简称']: r['体彩leagueId'] for r in rows}
    return known, ours


def season_label(abbr, season):
    if abbr == '日职':
        return JP_SEASON[season]
    return str(season) if abbr in CALENDAR else f'{season}-{(season + 1) % 100:02d}'


def load_lists(known):
    fx = {}
    for f in sorted(RAW.glob('fixtures--league=*.json')):
        j = load(f)
        items = j['响应']['response']
        byid = {it['fixture']['id']: it for it in items}
        season, when = int(j['参数']['season']), bjs(j['请求时间UTC'])
        for r in fixture_rows(items, known):
            it = byid[r['id']]
            r.update(season=season, file=f.name, when=when, league_name=it['league'].get('name'),
                     round=it['league'].get('round'), date=str(r['kick'].date()))
            fx[r['id']] = r
    return fx


def detail_index():
    idx = {}
    with open(RAW / '清单.csv', encoding='utf-8-sig', newline='') as f:
        for r in csv.DictReader(f):
            p = json.loads(r['参数'])
            if r['端点'] == '/fixtures' and 'ids' in p:
                when = bjs(r['请求时间UTC'])
                for i in p['ids'].split('-'):
                    idx[int(i)] = (r['文件名'], when)
    return idx


def db_games(db, abbr_of):
    games = []
    for mid, lg, season, d, t, h, a, ft in db.execute(
            f'SELECT 比赛ID,赛事,赛季,开球日期,开球时间,主队ID,客队ID,全场比分 FROM 比赛 WHERE 赛事 IN ({",".join("?" * len(abbr_of))})', list(abbr_of)):
        m = re.fullmatch(r'(\d+):(\d+)', ft or '')
        games.append(dict(键=mid, 赛事=abbr_of[lg], 赛事ID=lg, 赛季=season, 日期=d, 开球=bjt(t) if t else None,
                          主队ID=h, 客队ID=a, 比分=(int(m[1]), int(m[2])) if m else None))
    return games


def build_book(db):
    names = collections.defaultdict(set)
    api = {}
    for tid, fd, fda, sm, apin, apiid in db.execute('SELECT 球队ID,"football-data名字","football-data别名","Sportsmole名字","API-Football名字","API-Football编号" FROM 球队'):
        names[tid]
        for v in [fd, sm, apin] + (fda or '').split('；'):
            if v:
                names[tid].add(v)
        if apiid:
            api[tid] = int(apiid)
    for tid, n in db.execute('SELECT 球队ID,候选英文名 FROM 球队英文名候选'):
        names[tid].add(n)
    for tid, n in db.execute("SELECT b.主队ID,s.主队原名 FROM 比赛 b JOIN 比赛来源 s ON s.比赛ID=b.比赛ID WHERE s.渠道 IN ('football-data.co.uk','xgabora')"
                             " UNION SELECT b.客队ID,s.客队原名 FROM 比赛 b JOIN 比赛来源 s ON s.比赛ID=b.比赛ID WHERE s.渠道 IN ('football-data.co.uk','xgabora')"):
        names[tid].add(n)
    return names, api


def pair_all(fx, games, book, by_league_fx):
    """按赛事、按 7 天一块配对（只比同块内的，窗口只有 ±2 小时，不影响结果）。"""
    matched, missing, differ = [], [], []
    by_g = collections.defaultdict(list)
    for g in games:
        by_g[g['赛事']].append(g)
    for lg, gs in by_g.items():
        fl = by_league_fx.get(lg, [])
        gchunk, fchunk = collections.defaultdict(list), collections.defaultdict(list)
        for g in gs:
            gchunk[datetime.date.fromisoformat(g['日期']).toordinal() // 7].append(g)
        for f in fl:
            d0 = f['kick'].date().toordinal()
            for c in {(d0 - 1) // 7, d0 // 7, (d0 + 1) // 7}:
                fchunk[c].append(f)
        for c, gg in gchunk.items():
            m, ms, df = pair(fchunk.get(c, []), gg, book)
            matched += m
            missing += ms
            differ += df
    cnt = collections.Counter(f['id'] for _, f in matched)
    dup = {i for i, n in cnt.items() if n > 1}
    if dup:
        for g, f in [x for x in matched if x[1]['id'] in dup]:
            missing.append(dict(g, 原因='API 同场不唯一（跨块）'))
        matched = [x for x in matched if x[1]['id'] not in dup]
    return matched, missing, differ


def tally(matched):
    votes = collections.defaultdict(collections.Counter)    # api -> Counter(tid)
    by_team = collections.defaultdict(collections.Counter)  # tid -> Counter(api)
    for g, f in matched:
        for tid, api in ((g['主队ID'], f['home_id']), (g['客队ID'], f['away_id'])):
            votes[api][tid] += 1
            by_team[tid][api] += 1
    return votes, by_team


def confirm(votes, by_team, fixed):
    """同一对编号 ≥2 场都对上才算确认；一个编号对多队或一队对多个编号都算冲突，不确认。"""
    ok, conflict = {}, []
    for api, c in votes.items():
        if len(c) > 1:
            conflict.append((api, dict(c)))
            continue
        tid, n = next(iter(c.items()))
        if len(by_team[tid]) > 1:
            conflict.append((api, dict(c)))
            continue
        if n >= 2:
            ok[api] = tid
    for tid, api in fixed.items():
        ok[api] = tid
    return ok, conflict


# ---------- 1 配对、球队、比赛 ----------
def step_games(db, src, fx, idx, ours, abbr_of, st):
    names, fixed = build_book(db)
    book = {t: dict(names=name_keys(ns), api=fixed.get(t)) for t, ns in names.items()}
    nameidx = collections.defaultdict(set)
    for t, ns in names.items():
        for k in name_keys(ns):
            nameidx[k].add(t)
    games = db_games(db, abbr_of)
    gid = {g['键']: g for g in games}
    by_league_fx = collections.defaultdict(list)
    for f in fx.values():
        by_league_fx[f['league']].append(f)
    rounds = []
    for _ in range(12):
        matched, missing, differ = pair_all(fx, games, book, by_league_fx)
        votes, by_team = tally(matched)
        ok, conflict = confirm(votes, by_team, {t: a for t, a in fixed.items()})
        new_api = {}
        for api, tid in ok.items():
            new_api[tid] = api
        cur = {t: v['api'] for t, v in book.items() if v['api'] is not None}
        rounds.append((len(matched), len(new_api)))
        if new_api == cur:
            break
        for t in book:
            book[t]['api'] = new_api.get(t)
    st['配对轮数'] = _ + 1
    st['每轮(配上,确认队数)'] = rounds
    st['比赛配上'] = len(matched)
    st['库里有而API没有'] = len(missing)
    st['比分不一致'] = len(differ)
    mid_of = {f['id']: g['键'] for g, f in matched}
    matched_games = {g['键'] for g, _ in matched}
    api_team = {}      # API队编号 -> (球队ID, 方法, 对上场数)
    for api, c in votes.items():
        if api in ok:
            api_team[api] = (ok[api], '已确认（≥2场对上）', sum(c.values()))
        elif len(c) == 1:
            tid, n = next(iter(c.items()))
            if len(by_team[tid]) == 1:
                api_team[api] = (tid, '单场对上', n)
    team_api = {t: a for a, (t, *_r) in api_team.items()}
    for t, a in fixed.items():
        team_api.setdefault(t, a)
    conflicts = {api for api, _ in conflict}

    def resolve(api, name):
        if api in api_team:
            return api_team[api][0]
        if api in conflicts:
            return 'conflict'
        c = set()
        for k in (api_key(name), club_key(name)):
            c |= nameidx.get(k, set())
        c = {t for t in c if team_api.get(t) in (None, api)}
        if len(c) == 1:
            return next(iter(c))
        return 'multi' if c else None

    # 宽松配对（本次存量导入加的第二步，单独标记）：库里的开球时间常和 API 差 3 小时到一天（football-data 的时间/日期有误）。
    # 同赛事、两队都按名字或已确认编号对上、比分相同、±36 小时内、两边都唯一，才算同一场；不改库里的时间。
    matched_ids = {f['id'] for _, f in matched}
    pool = collections.defaultdict(list)
    for f in fx.values():
        if f['id'] in matched_ids or f['state'] not in DONE or not f['score']:
            continue
        h, a = resolve(f['home_id'], f['home']), resolve(f['away_id'], f['away'])
        if all(x not in (None, 'multi', 'conflict') for x in (h, a)):
            pool[(f['league'], h, a)].append(f)
    claim = collections.defaultdict(list)
    for g in missing:
        if not g.get('比分'):
            continue
        for f in pool.get((g['赛事'], g['主队ID'], g['客队ID']), ()):
            near = (abs(f['kick'] - g['开球']) <= datetime.timedelta(hours=36)) if g['开球'] else \
                abs((f['kick'].date() - datetime.date.fromisoformat(g['日期'])).days) <= 1
            if near and tuple(g['比分']) == f['score']:
                claim[g['键']].append(f)
    by_f = collections.Counter(f['id'] for fs in claim.values() for f in fs)
    loose = []
    for g in missing:
        c = claim.get(g['键'], [])
        if len(c) == 1 and by_f[c[0]['id']] == 1:
            loose.append((g, c[0]))
    st['宽松配对（时间差超2小时）'] = len(loose)
    st['宽松配对样例'] = [(g['赛事'], g['日期'], g['键'], f['id']) for g, f in loose[:6]]
    loose_games = {g['键'] for g, _ in loose}
    missing = [g for g in missing if g['键'] not in loose_games]
    loose_ids = {f['id'] for _, f in loose}
    matched = matched + loose
    matched_games = {g['键'] for g, _ in matched}
    # 没对上的 API 比赛
    team_dates = collections.defaultdict(list)       # (赛事, 球队) -> [(date, 比赛ID)]
    for g in games:
        if g['键'] in matched_games:
            continue
        for t in (g['主队ID'], g['客队ID']):
            team_dates[(g['赛事'], t)].append((datetime.date.fromisoformat(g['日期']), g['键']))
    plan = {}      # fid -> (对上方式, 比赛ID, 备注)
    for g, f in matched:
        plan[f['id']] = ('已有比赛', g['键'], '宽松：时间差超2小时，同队同赛事同比分' if f['id'] in loose_ids else None)
    new_fix = []
    reasons = collections.Counter()
    for fid, f in sorted(fx.items()):
        if fid in plan:
            continue
        if f['state'] not in DONE or not f['score']:
            plan[fid] = ('未完赛未入库', None, f['state'])
            continue
        h, a = resolve(f['home_id'], f['home']), resolve(f['away_id'], f['away'])
        why = None
        if 'multi' in (h, a):
            why = '队名对应多个已有球队'
        elif 'conflict' in (h, a):
            why = '编号对应冲突'
        else:
            d0 = f['kick'].date()
            for t in (h, a):
                if t:
                    for d, gk in team_dates.get((f['league'], t), ()):
                        if abs((d - d0).days) <= 1:
                            why = f'库里同日已有该队比赛 {gk}（时间差超2小时/比分不同/名字不唯一）'
                            break
                if why:
                    break
        if why:
            plan[fid] = ('未对上', None, why)
            reasons[why.split(' ')[0]] += 1
        else:
            new_fix.append((f, h, a))
    # 新队
    max_x = max([int(r[0][1:]) for r in db.execute("SELECT 球队ID FROM 球队 WHERE 球队ID GLOB 'X[0-9]*'")] or [0])
    need = {}
    for f, h, a in new_fix:
        for api, nme, t, side in ((f['home_id'], f['home'], h, 'h'), (f['away_id'], f['away'], a, 'a')):
            if t is None:
                need.setdefault(api, dict(name=nme, leagues=set(), first=f))
                need[api]['leagues'].add(f['league'])
                if f['kick'] < need[api]['first']['kick']:
                    need[api]['first'] = f
    new_team = {}
    for api in sorted(need):
        max_x += 1
        tid = f'{NEW_PREFIX}{max_x:04d}'
        info = need[api]
        f = info['first']
        fn = idx.get(f['id'], (f['file'], f['when']))
        db.execute('''INSERT INTO 球队(球队ID,本地编号,首见日期,首见渠道,首见链接,获取时间,出现过的赛事,"API-Football名字","API-Football编号",备注)
                      VALUES (?,?,?,?,?,?,?,?,?,?)''',
                   (tid, tid, f['date'], CH, RAWLINK + f['file'], f['when'], '、'.join(sorted(info['leagues'])), info['name'], str(api),
                    f'{SINGLE}；API-Football（API队编号 {api}）；API存量导入.py 新建'))
        db.execute('INSERT INTO API导入追踪 VALUES (?,?,?)', ('新建球队', tid, str(api)))
        new_team[api] = tid
    st['新建球队'] = len(new_team)

    def team_of(api, name):
        if api in new_team:
            return new_team[api]
        t = resolve(api, name)
        return t if t not in ('multi', 'conflict') else None

    # 新增比赛
    abbr_id = ours
    label_votes = collections.defaultdict(collections.Counter)
    for g, f in matched:
        label_votes[(f['league'], f['season'])][g['赛季']] += 1
    new_games, dup_id = 0, 0
    for f, h, a in new_fix:
        ht, at = team_of(f['home_id'], f['home']), team_of(f['away_id'], f['away'])
        lid = abbr_id[f['league']]
        lv = label_votes.get((f['league'], f['season']))
        label = lv.most_common(1)[0][0] if lv else season_label(f['league'], f['season'])
        mid = 'M' + hashlib.sha256('|'.join((str(lid), f['date'], ht, at)).encode()).hexdigest()[:20]
        if db.execute('SELECT 1 FROM 比赛 WHERE 比赛ID=?', (mid,)).fetchone():
            plan[f['id']] = ('未对上', None, f'新增时比赛ID已存在 {mid}')
            dup_id += 1
            continue
        half = '%d:%d' % f['half'] if f['half'] else None
        db.execute('INSERT INTO 比赛 VALUES (?,?,?,?,?,?,?,?,?,?)',
                   (mid, lid, label, f['date'], f['kick'].isoformat(timespec='seconds'), ht, at, half, '%d:%d' % f['score'], None))
        db.execute('INSERT INTO API导入追踪 VALUES (?,?,?)', ('新建比赛', mid, str(f['id'])))
        plan[f['id']] = ('新增比赛', mid, None)
        new_games += 1
    st['新增比赛'] = new_games
    st['新增时ID重复'] = dup_id
    st['对不上的API已完赛（未新增）'] = sum(1 for v in plan.values() if v[0] == '未对上')

    # 球队编号：填空值，不覆盖
    filled, same, clash = 0, 0, []
    for api, (tid, how, n) in sorted(api_team.items()):
        if how != '已确认（≥2场对上）':
            continue
        cur = db.execute('SELECT "API-Football编号" FROM 球队 WHERE 球队ID=?', (tid,)).fetchone()[0]
        if cur is None or cur == '':
            db.execute('UPDATE 球队 SET "API-Football编号"=? WHERE 球队ID=?', (str(api), tid))
            db.execute('INSERT INTO API导入追踪 VALUES (?,?,?)', ('填球队编号', tid, str(api)))
            filled += 1
        elif str(cur) == str(api):
            same += 1
        else:
            clash.append((tid, cur, api))
    st['球队编号新填'] = filled
    st['球队编号已有且一致'] = same
    st['球队编号冲突未写'] = clash
    st['编号冲突（一对多）'] = [(a, c) for a, c in conflict][:30]
    st['编号冲突数'] = len(conflict)

    # 球队API对照、API比赛对照
    teams_seen = {}
    for f in fx.values():
        teams_seen.setdefault(f['home_id'], f['home'])
        teams_seen.setdefault(f['away_id'], f['away'])
    team_map = {}
    for api, nme in sorted(teams_seen.items()):
        if api in new_team:
            tid, how, n = new_team[api], '新建', 0
        elif api in api_team:
            tid, how, n = api_team[api]
        else:
            r = resolve(api, nme)
            tid, how, n = (r, '名字对上', 0) if r not in (None, 'multi', 'conflict') else (None, '未解析' if r is None else r, 0)
        team_map[api] = tid
        wrote = 1 if (api in new_team or (api in api_team and api_team[api][1].startswith('已确认'))) else 0
        db.execute('INSERT INTO 球队API对照 VALUES (?,?,?,?,?,?,?)', (api, tid, nme, how, n, wrote, None))
    sid_of = {}
    for fid, f in sorted(fx.items()):
        how, mid, note = plan[fid]
        sid = None
        if mid and f['state'] in DONE:
            fn, when = idx.get(fid, (f['file'], f['when']))
            sid = src.get(f'fixture={fid}', RAWLINK + fn + f'#fixture={fid}', when)
            sid_of[fid] = sid
        db.execute('INSERT INTO API比赛对照 VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                   (fid, mid, ours[f['league']], f['league_id'], f['season'], f['kick'].isoformat(timespec='seconds'), f['state'],
                    f['home_id'], f['away_id'], f['home'], f['away'], '%d:%d' % f['half'] if f['half'] else None,
                    '%d:%d' % f['score'] if f['score'] else None, how, note, sid))
    # 比赛来源（每场一行；已有 API-Football 行的不再加）
    added = 0
    for fid, f in sorted(fx.items()):
        how, mid, _ = plan[fid]
        if not mid or f['state'] not in DONE:
            continue
        if db.execute("SELECT 1 FROM 比赛来源 WHERE 比赛ID=? AND 渠道=?", (mid, CH)).fetchone():
            continue
        lab = db.execute('SELECT 赛季 FROM 比赛 WHERE 比赛ID=?', (mid,)).fetchone()[0]
        db.execute('INSERT INTO 比赛来源 VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
                   (mid, sid_of[fid], CH, f['date'], f['kick'].isoformat(timespec='seconds'), lab, f['league'], f['home'], f['away'],
                    '%d:%d' % f['half'] if f['half'] else None, '%d:%d' % f['score'], SINGLE if how == '新增比赛' else '完'))
        added += 1
    st['比赛来源新增'] = added
    st['比赛来源已有API行跳过'] = sum(1 for fid, v in plan.items() if v[1] and fx[fid]['state'] in DONE) - added
    return plan, sid_of, team_map, missing, differ


def differ_pairs(differ):
    return [(g, g['API']) for g in differ]


# ---------- 2/3/4 比赛详情 ----------
def parse_details(plan, idx, team_map, fx):
    want = {fid for fid, v in plan.items() if v[1] and fx[fid]['state'] in DONE}
    files = collections.defaultdict(set)
    for fid in want:
        if fid in idx:
            files[idx[fid][0]].add(fid)
    stats, forms, lineups, pstats, players = [], [], [], [], {}
    stat_map = [('主射门', '客射门', 'Total Shots', iv), ('主射正', '客射正', 'Shots on Goal', iv), ('主xG', '客xG', 'expected_goals', num),
                ('主角球', '客角球', 'Corner Kicks', iv), ('主黄牌', '客黄牌', 'Yellow Cards', iv), ('主红牌', '客红牌', 'Red Cards', iv),
                ('主犯规', '客犯规', 'Fouls', iv)]
    nofile = want - {i for s in files.values() for i in s}
    for fn in sorted(files):
        j = load(RAW / fn)
        for it in j['响应']['response']:
            fid = it['fixture']['id']
            if fid not in files[fn]:
                continue
            f = fx[fid]
            mid = plan[fid][1]
            home, away = f['home_id'], f['away_id']
            side = {home: 'h', away: 'a'}
            sv = {}
            for t in it.get('statistics') or []:
                sv[side.get(dig(t, 'team', 'id'))] = {s['type']: s['value'] for s in t.get('statistics') or []}
            row, anyv = [], False
            for hk, ak, typ, fn_ in stat_map:
                for s in ('h', 'a'):
                    v = fn_(sv.get(s, {}).get(typ))
                    anyv |= v is not None
                    row.append(v)
            if anyv:
                # 顺序：射门主客、射正主客、xG 主客…（与 比赛统计 列序一致）
                stats.append((fid, mid, row))
            for l in it.get('lineups') or []:
                tapi = dig(l, 'team', 'id')
                s = side.get(tapi)
                tid = team_map.get(tapi)
                if not s or not tid:
                    continue
                forms.append((fid, mid, tid, '主' if s == 'h' else '客', l.get('formation'), dig(l, 'coach', 'id'), dig(l, 'coach', 'name'),
                              len(l.get('startXI') or []), len(l.get('substitutes') or [])))
                n = 0
                for kind, key_ in (('首发', 'startXI'), ('替补', 'substitutes')):
                    for e in l.get(key_) or []:
                        p = e['player']
                        n += 1
                        lineups.append((fid, mid, tid, n, kind, p.get('id'), p.get('name'), iv(p.get('number')), p.get('pos'), p.get('grid')))
                        if p.get('id') is not None:
                            players.setdefault(p['id'], p.get('name'))
            for t in it.get('players') or []:
                tid = team_map.get(dig(t, 'team', 'id'))
                if not tid:
                    continue
                for p in t.get('players') or []:
                    pl, ss = p['player'], p.get('statistics') or []
                    if not ss or pl.get('id') is None:
                        continue
                    s = ss[0]
                    players.setdefault(pl['id'], pl.get('name'))
                    pstats.append((fid, mid, tid, pl['id'], s))
    return stats, forms, lineups, pstats, players, nofile


def step_stats(db, stats, sid_of, st):
    cols = '主射门 客射门 主射正 客射正 主xG 客xG 主角球 客角球 主黄牌 客黄牌 主红牌 客红牌 主犯规 客犯规'.split()
    n = 0
    for fid, mid, row in stats:
        # row 顺序：每项 (主, 客)，与 stat_map 一致，正好对应 cols
        db.execute(f'INSERT INTO 比赛统计(比赛ID,来源ID,渠道,{",".join(cols)}) VALUES (?,?,?,{",".join("?" * 14)})', (mid, sid_of[fid], CH, *row))
        n += 1
    st['比赛统计新增'] = n


def step_lineups(db, forms, lineups, sid_of, st):
    db.execute(DDL['比赛阵型'])
    db.execute(DDL['比赛首发'])
    for fid, mid, tid, side, form, cid, cname, ns, nb in forms:
        db.execute('INSERT OR REPLACE INTO 比赛阵型 VALUES (?,?,?,?,?,?,?,?,?)', (mid, tid, side, form, cid, cname, ns, nb, sid_of[fid]))
    st['比赛阵型'] = len(forms)
    return lineups


# ---------- 球员 ----------
def read_players(known, ours):
    reg, season_rows, team_players = {}, [], collections.defaultdict(set)
    for f in sorted(RAW.glob('players--*.json')):
        j = load(f)
        when = bjs(j['请求时间UTC'])
        for it in j['响应']['response']:
            p = it['player']
            reg.setdefault(p['id'], dict(id=p['id'], name=p.get('name'), first=p.get('firstname'), last=p.get('lastname'),
                                         birth=dig(p, 'birth', 'date'), place=dig(p, 'birth', 'place'), country=dig(p, 'birth', 'country'),
                                         nat=p.get('nationality'), height=iv(p.get('height')), weight=iv(p.get('weight')), src='players页'))
            for s in it.get('statistics') or []:
                season_rows.append((p['id'], s, f.name, when))
    return reg, season_rows


def match_roster(db, reg, season_rows, team_map):
    """API 球员 -> 球员 表（Sportsmole 名单）。只在同一支球队里比；名字全对上、或姓+名首字母唯一对上；有出生日期的要一致。"""
    roster = collections.defaultdict(list)
    birth = {r[0]: r[1] for r in db.execute('SELECT 球员行号,出生日期 FROM 球员外部资料')}
    for rid, tid, name, b in db.execute('SELECT rowid,球队ID,姓名,出生日期 FROM 球员'):
        roster[tid].append((rid, nm(name), b or birth.get(rid)))
    latest = {}
    for pid, s, fn, when in season_rows:
        yr = dig(s, 'league', 'season') or 0
        t = team_map.get(dig(s, 'team', 'id'))
        if t and (pid not in latest or yr > latest[pid][0]):
            latest[pid] = (yr, t)
    out, st = {}, collections.Counter()
    for pid, p in reg.items():
        if pid not in latest:
            continue
        tid = latest[pid][1]
        cands = roster.get(tid, [])
        full = set(nm((p['first'] or '') + ' ' + (p['last'] or '')).split())
        short = set(nm(p['name']).split())
        last = set(nm(p['last']).split())
        init = nm(p['first'])[:1] or (nm(p['name'])[:1])
        hit = []
        for rid, rn, b in cands:
            toks = set(rn.split())
            if p['birth'] and b and p['birth'] != b:
                continue
            if full and toks == full:
                hit.append((rid, '全名', b))
            elif last and last <= toks and init and any(t[:1] == init for t in toks - last):
                hit.append((rid, '姓+名首字母', b))
            elif short and len(short) > 1 and short <= toks and nm(p['name']) in rn:
                hit.append((rid, '简名包含', b))
        if len(hit) == 1:
            rid, how, b = hit[0]
            conf = '高' if (b and p['birth'] == b) or how == '全名' else '中'
            out[pid] = (rid, how, conf, tid)
            st[how + '/' + conf] += 1
        else:
            st['多个' if hit else '无'] += 1
    return out, latest, st


def step_players(db, reg, season_rows, team_map, details_players, lineups_pl, st, srcs):
    db.execute(DDL['API球员'])
    link, latest, mst = match_roster(db, reg, season_rows, team_map)
    n_pages = len(reg)
    for pid, nme in details_players.items():
        if pid not in reg:
            reg[pid] = dict(id=pid, name=nme, first=None, last=None, birth=None, place=None, country=None, nat=None, height=None,
                            weight=None, src='比赛详情（无球员页）')
    for pid, p in reg.items():
        lk = link.get(pid)
        db.execute('INSERT INTO API球员 VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                   (pid, p['name'], p['first'], p['last'], p['birth'], p['place'], p['country'], p['nat'], p['height'], p['weight'],
                    latest[pid][1] if pid in latest else None, lk[0] if lk else None, lk[1] if lk else None, lk[2] if lk else None,
                    p['src'] + f'；{RAWNAME}'))
    st['API球员'] = len(reg)
    st['其中有球员页'] = n_pages
    st['对上 球员 表'] = len(link)
    st['对照明细'] = dict(mst)


def step_player_games(db, pstats, sid_of, st):
    db.execute(DDL['球员逐场数据'])
    n = dup = 0
    for fid, mid, tid, pid, s in pstats:
        g = lambda *p: dig(s, *p)  # noqa: E731
        row = (mid, tid, pid, iv(g('games', 'minutes')), num(g('games', 'rating')), iv(g('games', 'number')), g('games', 'position'),
               None if g('games', 'substitute') is None else int(bool(g('games', 'substitute'))),
               None if g('games', 'captain') is None else int(bool(g('games', 'captain'))),
               iv(g('shots', 'total')), iv(g('shots', 'on')), iv(g('goals', 'total')), iv(g('goals', 'conceded')), iv(g('goals', 'assists')),
               iv(g('goals', 'saves')), iv(g('passes', 'total')), iv(g('passes', 'key')), num(g('passes', 'accuracy')),
               iv(g('tackles', 'total')), iv(g('tackles', 'blocks')), iv(g('tackles', 'interceptions')), iv(g('duels', 'total')),
               iv(g('duels', 'won')), iv(g('dribbles', 'attempts')), iv(g('dribbles', 'success')), iv(g('dribbles', 'past')),
               iv(g('fouls', 'drawn')), iv(g('fouls', 'committed')), iv(g('cards', 'yellow')), iv(g('cards', 'red')), iv(g('offsides')),
               iv(g('penalty', 'won')), iv(g('penalty', 'commited')), iv(g('penalty', 'scored')), iv(g('penalty', 'missed')),
               iv(g('penalty', 'saved')), sid_of[fid])
        try:
            db.execute('INSERT INTO 球员逐场数据 VALUES (' + ','.join('?' * len(row)) + ')', row)
            n += 1
        except sqlite3.IntegrityError:
            dup += 1
    st['球员逐场数据'] = n
    st['球员逐场重复丢弃'] = dup


def step_player_seasons(db, season_rows, team_map, abbr_ours, known, srcs, st):
    db.execute(DDL['球员赛季数据'])
    n = dup = 0
    for pid, s, fn, when in season_rows:
        g = lambda *p: dig(s, *p)  # noqa: E731
        lid, api_t = dig(s, 'league', 'id'), dig(s, 'team', 'id')
        if lid is None or api_t is None or dig(s, 'league', 'season') is None:
            continue
        sid = srcs.get(fn, RAWLINK + fn, when)
        row = (pid, lid, dig(s, 'league', 'name'), abbr_ours.get(known.get(lid)), g('league', 'season'), api_t, team_map.get(api_t),
               iv(g('games', 'appearences')), iv(g('games', 'lineups')), iv(g('games', 'minutes')), num(g('games', 'rating')),
               iv(g('games', 'number')), g('games', 'position'),
               None if g('games', 'captain') is None else int(bool(g('games', 'captain'))),
               iv(g('substitutes', 'in')), iv(g('substitutes', 'out')), iv(g('substitutes', 'bench')),
               iv(g('shots', 'total')), iv(g('shots', 'on')), iv(g('goals', 'total')), iv(g('goals', 'conceded')), iv(g('goals', 'assists')),
               iv(g('goals', 'saves')), iv(g('passes', 'total')), iv(g('passes', 'key')), num(g('passes', 'accuracy')),
               iv(g('tackles', 'total')), iv(g('tackles', 'blocks')), iv(g('tackles', 'interceptions')), iv(g('duels', 'total')),
               iv(g('duels', 'won')), iv(g('dribbles', 'attempts')), iv(g('dribbles', 'success')), iv(g('dribbles', 'past')),
               iv(g('fouls', 'drawn')), iv(g('fouls', 'committed')), iv(g('cards', 'yellow')), iv(g('cards', 'yellowred')), iv(g('cards', 'red')),
               iv(g('penalty', 'won')), iv(g('penalty', 'commited')), iv(g('penalty', 'scored')), iv(g('penalty', 'missed')),
               iv(g('penalty', 'saved')), sid)
        try:
            db.execute('INSERT INTO 球员赛季数据 VALUES (' + ','.join('?' * len(row)) + ')', row)
            n += 1
        except sqlite3.IntegrityError:
            dup += 1      # 欧协联 2024 的按队页和按联赛页重复的行
    st['球员赛季数据'] = n
    st['球员赛季重复丢弃'] = dup


def step_injuries(db, plan, team_map, srcs, st):
    db.execute(DDL['API伤停'])
    n = dup = nomid = 0
    for f in sorted(RAW.glob('injuries--*.json')):
        j = load(f)
        when = bjs(j['请求时间UTC'])
        sid = srcs.get(f.name, RAWLINK + f.name, when)
        for it in j['响应']['response']:
            fid = dig(it, 'fixture', 'id')
            p, t = it.get('player') or {}, it.get('team') or {}
            mid = plan.get(fid, (None, None))[1]
            nomid += mid is None
            if mid is not None and not db.execute('SELECT 1 FROM 比赛 WHERE 比赛ID=?', (mid,)).fetchone():
                mid = None
            try:
                db.execute('INSERT INTO API伤停 VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
                           (fid, mid, p.get('id'), p.get('name'), t.get('id'), team_map.get(t.get('id')), p.get('type'), p.get('reason'),
                            bjs(dig(it, 'fixture', 'date')) if dig(it, 'fixture', 'date') else None, dig(it, 'league', 'id'),
                            dig(it, 'league', 'season'), sid))
                n += 1
            except sqlite3.IntegrityError:
                dup += 1
    st['API伤停'] = n
    st['伤停重复丢弃'] = dup
    st['伤停其中比赛未入库'] = nomid


def step_coaches(db, team_map, srcs, st):
    db.execute(DDL['API教练'])
    db.execute(DDL['API教练履历'])
    coaches, careers = {}, {}
    for f in sorted(RAW.glob('coachs--*.json')):
        j = load(f)
        when = bjs(j['请求时间UTC'])
        sid = srcs.get(f.name, RAWLINK + f.name, when)
        for c in j['响应']['response']:
            cur = dig(c, 'team', 'id')
            coaches.setdefault(c['id'], (c['id'], c.get('name'), c.get('firstname'), c.get('lastname'), dig(c, 'birth', 'date'),
                                         dig(c, 'birth', 'place'), dig(c, 'birth', 'country'), c.get('nationality'), cur, team_map.get(cur)))
            for e in c.get('career') or []:
                tid_api = dig(e, 'team', 'id')
                if tid_api is None or not e.get('start'):
                    continue
                k = (c['id'], tid_api, e['start'])
                now_ = int(tid_api == cur and e.get('end') is None)
                if k not in careers or now_:
                    careers[k] = (c['id'], tid_api, team_map.get(tid_api), dig(e, 'team', 'name'), e['start'], e.get('end'), now_, sid)
    db.executemany('INSERT INTO API教练 VALUES (?,?,?,?,?,?,?,?,?,?)', coaches.values())
    db.executemany('INSERT INTO API教练履历 VALUES (?,?,?,?,?,?,?,?)', careers.values())
    st['API教练'] = len(coaches)
    st['API教练履历'] = len(careers)
    st['其中现任'] = sum(1 for v in careers.values() if v[6])


def step_team_info(db, team_map, srcs, st):
    db.execute(DDL['球队外部资料_API'])
    n = 0
    for f in sorted(RAW.glob('teams--*.json')):
        j = load(f)
        when = bjs(j['请求时间UTC'])
        sid = srcs.get(f.name, RAWLINK + f.name, when)
        season = int(j['参数']['season'])
        for it in j['响应']['response']:
            t, v = it['team'], it.get('venue') or {}
            try:
                db.execute('INSERT INTO 球队外部资料_API VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                           (t['id'], season, team_map.get(t['id']), t.get('name'), t.get('code'), t.get('country'), t.get('founded'),
                            None if t.get('national') is None else int(bool(t['national'])), v.get('id'), v.get('name'), v.get('address'),
                            v.get('city'), v.get('capacity'), v.get('surface'), sid))
                n += 1
            except sqlite3.IntegrityError:
                pass
    st['球队外部资料_API'] = n


def step_coverage(db, st):
    db.execute(DDL['API覆盖'])
    db.execute('''INSERT INTO API覆盖
        SELECT b.赛事, b.赛季, COUNT(*),
               SUM(EXISTS(SELECT 1 FROM 比赛统计 s WHERE s.比赛ID=b.比赛ID AND s.渠道='API-Football')),
               SUM((SELECT COUNT(*) FROM 比赛阵型 z WHERE z.比赛ID=b.比赛ID AND z.首发人数=11)=2),
               SUM(EXISTS(SELECT 1 FROM 球员逐场数据 p WHERE p.比赛ID=b.比赛ID)),
               SUM(EXISTS(SELECT 1 FROM API伤停 i WHERE i.比赛ID=b.比赛ID)),
               NULL, '分母＝库里有全场比分的比赛（含其他渠道的场次）；首发要两队各 11 人'
        FROM 比赛 b WHERE b.全场比分 IS NOT NULL AND EXISTS
          (SELECT 1 FROM API比赛对照 a JOIN 比赛 c ON c.比赛ID=a.比赛ID WHERE c.赛事=b.赛事 AND c.赛季=b.赛季)
        GROUP BY b.赛事, b.赛季''')
    db.execute('UPDATE API覆盖 SET 首发覆盖率=ROUND(1.0*有API首发场数/已完赛场数,4) WHERE 已完赛场数>0')
    st['API覆盖'] = db.execute('SELECT COUNT(*) FROM API覆盖').fetchone()[0]


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--db', default=str(ROOT / '知识库.db'))
    ap.add_argument('--统计输出')
    ap.add_argument('--只清理', action='store_true')
    a = ap.parse_args()
    db = sqlite3.connect(a.db, isolation_level=None)
    db.execute('PRAGMA foreign_keys=ON')
    clear(db)
    if a.只清理:
        print(json.dumps(STATS, ensure_ascii=False, indent=1))
        return
    known, ours = league_table()
    abbr_of = {v: k for k, v in ours.items()}
    abbr_ours = ours
    when_now = datetime.datetime.now(BJ).isoformat(timespec='seconds')
    fx = load_lists(known)
    idx = detail_index()
    srcs = Sources(db)
    ctx = {}
    with Item(db, '1配对、球队、新增比赛') as st:
        for t in ('API导入追踪', '球队API对照', 'API比赛对照'):
            db.execute(DDL[t])
        db.execute('INSERT INTO API导入追踪 VALUES (?,?,?)', ('导入时间', 'run', when_now))
        st['API比赛清单(全部)'] = len(fx)
        ctx['plan'], ctx['sid_of'], ctx['team_map'], ctx['missing'], ctx['differ'] = step_games(db, srcs, fx, idx, ours, abbr_of, st)
        st['API已完赛'] = sum(1 for f in fx.values() if f['state'] in DONE and f['score'])
    if 'plan' not in ctx:
        print(json.dumps(STATS, ensure_ascii=False, indent=1))
        return
    plan, sid_of, team_map = ctx['plan'], ctx['sid_of'], ctx['team_map']
    stats, forms, lineups, pstats, dplayers, nofile = parse_details(plan, idx, team_map, fx)
    STATS['2详情解析'] = dict(统计=len(stats), 阵型=len(forms), 首发替补行=len(lineups), 球员逐场行=len(pstats), 无详情文件的已入库场次=len(nofile))
    reg, season_rows = read_players(known, ours)
    with Item(db, '2比赛统计') as st:
        step_stats(db, stats, sid_of, st)
    # 4 的球员表要先于 3（首发引用 API球员）
    with Item(db, '4a球员') as st:
        step_players(db, reg, season_rows, team_map, dplayers, None, st, srcs)
    with Item(db, '3首发') as st:
        step_lineups(db, forms, lineups, sid_of, st)
        n = 0
        for fid, mid, tid, no, kind, pid, name, number, pos, grid in lineups:
            db.execute('INSERT OR IGNORE INTO 比赛首发 VALUES (?,?,?,?,?,?,?,?,?,?)', (mid, tid, no, kind, pid, name or '', number, pos, grid, sid_of[fid]))
            n += 1
        st['比赛首发行'] = n
    with Item(db, '4b球员逐场数据') as st:
        step_player_games(db, pstats, sid_of, st)
    with Item(db, '5球员赛季数据') as st:
        step_player_seasons(db, season_rows, team_map, abbr_ours, known, srcs, st)
    with Item(db, '6伤停') as st:
        step_injuries(db, plan, team_map, srcs, st)
    with Item(db, '7教练') as st:
        step_coaches(db, team_map, srcs, st)
    with Item(db, '8球队外部资料') as st:
        step_team_info(db, team_map, srcs, st)
    with Item(db, '9覆盖') as st:
        step_coverage(db, st)
    # 给自检留的材料
    extra = dict(库里有而API没有=[dict(比赛ID=g['键'], 赛事=g['赛事'], 日期=g['日期'], 原因=g['原因']) for g in ctx['missing']],
                 比分不一致=[dict(比赛ID=g['键'], 赛事=g['赛事'], 日期=g['日期'], 库=g['比分'], API=g['API']['score'], api比赛=g['API']['id'])
                         for g in ctx['differ']])
    out = dict(统计=STATS, 材料=extra)
    if a.统计输出:
        Path(a.统计输出).write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    print(json.dumps(STATS, ensure_ascii=False, indent=1, default=str))


if __name__ == '__main__':
    main()
