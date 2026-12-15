"""开源数据导入：把本机 本机/开源/ 下的第三方原始文件导进 知识库.db。可重复执行（先清掉本脚本上次写的内容再写）。

用法：python3 系统/开源导入.py [--db 路径] [--冲突输出 路径] [--只清理]
原始文件只放本机（本机/ 已在 .gitignore），本脚本代码可入库，数据不入库。
  本机/开源/xgabora/Matches.csv、EloRatings.csv                  （MIT；比赛部分上游是 football-data，不是独立来源）
  本机/开源/transfermarkt-datasets/players.csv.gz、clubs.csv.gz  （CC0）
  本机/开源/lottery-football/team_name_mappings.csv              （无开源许可证，只在本机库里用，不得写进入库的 CSV）
每项导入各放一个事务，失败只回滚该项。重建.py 重建出新库后，要再跑一次本脚本。
"""
import argparse
import collections
import csv
import datetime
import gzip
import html
import hashlib
import json
import os
import re
import sqlite3
import sys
import unicodedata
from pathlib import Path
from zoneinfo import ZoneInfo

csv.field_size_limit(10**9)
ROOT = Path(__file__).resolve().parents[1]
OPEN = ROOT / '本机/开源'
XG, LF, TMD = 'xgabora', 'lottery-football', 'transfermarkt-datasets'
CHANNELS = (XG, LF, TMD)
BJ, UK = ZoneInfo('Asia/Shanghai'), ZoneInfo('Europe/London')
SEASON_LO, SEASON_HI = '2024-07-01', '2025-06-30'
ELO_INFER_FROM = '2025-06-15'          # 对账报告：此日起 xgabora 的 Elo 是项目自行推算
NEW_TEAM_PREFIX = 'X'                  # 避开 数据/非体彩球队.csv 的 N0001 编号段，防以后撞号
MANUAL_TEAM = {('P1', 'Farense'): 'N0188'}   # 库里 N0188 法伦斯（葡甲，球探单源）即 Farense，待用户确认
LEAGUE_COUNTRY = {'英超': 'ENG', '英冠': 'ENG', '西甲': 'ESP', '意甲': 'ITA', '法甲': 'FRA', '法乙': 'FRA', '德甲': 'GER',
                  '德乙': 'GER', '土超': 'TUR', '荷甲': 'NED', '荷乙': 'NED', '葡超': 'POR', '葡甲': 'POR', '罗甲': 'ROM',
                  '比甲': 'BEL', '波兰超': 'POL', '希腊超': 'GRE', '瑞超': 'SWE', '挪超': 'NOR', '苏超': 'SCO',
                  '丹麦超': 'DEN', '奥甲': 'AUT', '芬超': 'FIN', '美职': 'USA', '日职': 'JPN', '巴甲': 'BRA',
                  '沙职': 'KSA', '澳超': 'AUS', '韩职': 'KOR'}
TM_COUNTRY = {'GB1': 'ENG', 'ES1': 'ESP', 'IT1': 'ITA', 'FR1': 'FRA', 'L1': 'GER', 'TR1': 'TUR', 'NL1': 'NED',
              'PO1': 'POR', 'RO1': 'ROM', 'BE1': 'BEL', 'PL1': 'POL', 'RU1': 'RUS', 'GR1': 'GRE', 'SE1': 'SWE',
              'NO1': 'NOR', 'SC1': 'SCO', 'DK1': 'DEN', 'A1': 'AUT', 'MLS1': 'USA', 'JAP1': 'JPN', 'BRA1': 'BRA',
              'SA1': 'KSA', 'AUS1': 'AUS', 'KR1': 'KOR'}
STATS = collections.OrderedDict()
NOFILL = False      # --不填球队资料：只写 球队场馆外部资料，不动 球队资料（存量自查.py 要求 球队资料 与 数据/存量 整理表逐值一致）
CJK = re.compile(r'[一-鿿]')


# ---------- 通用 ----------
def nen(s):
    s = unicodedata.normalize('NFKD', s or '').encode('ascii', 'ignore').decode().lower()
    s = re.sub(r"[^a-z0-9 ]", " ", s.replace("'", ""))
    w = [x for x in s.split() if x not in ('fc', 'cf', 'afc', 'sc', 'ac', 'fk', 'sk', 'bk', 'if', 'club', 'de', 'the', 'calcio')]
    return ''.join(w)


def nm(s):
    s = unicodedata.normalize('NFKD', s or '').encode('ascii', 'ignore').decode().lower()
    s = re.sub(r"[^a-z0-9 ]", " ", s.replace("'", ""))
    return ' '.join(s.split())


def club_key(s):
    w = [x for x in nm(s).split() if x not in ('fc', 'cf', 'afc', 'sc', 'ac', 'fk', 'football', 'club', 'futbol', 'calcio', 'de', 'the', 'sad', 'sv', 'vfl', 'vfb', 'tsg', '1', 'fsv', 'rb', 'real', 'sociedad', 'deportiva', 'association', 'sporting', 'ud', 'cd', 'rc', 'as', 'ss', 'us', 'ssc', 'bv', 'borussia')]
    return ''.join(w)


def clean(v):
    """TM 的 stadium_name 等有 HTML 实体（&#039;）和 UTF-8 被当 latin-1 读的乱码（FÃ¶rsterei）。"""
    v = html.unescape((v or '').strip())
    if 'Ã' in v or 'Â' in v:
        try:
            v = v.encode('latin-1').decode('utf-8')
        except (UnicodeEncodeError, UnicodeDecodeError):
            pass
    return v


def splitn(v):
    return [x.strip() for x in re.split(r'[;,/|、；，]', v or '') if x.strip()]


def fetched(path):
    return datetime.datetime.fromtimestamp(Path(path).stat().st_mtime, BJ).isoformat(timespec='seconds')


def rel(path):
    return str(Path(path).relative_to(ROOT.parent.parent)) if ROOT.parent.parent in Path(path).parents else str(path)


def num(v):
    v = (v or '').strip()
    return float(v) if v not in ('', 'x') else None


def integer(v):
    v = num(v)
    return None if v is None else int(v)


def score(a, b):
    a, b = integer(a), integer(b)
    return None if a is None or b is None else f'{a}:{b}'


def add_source(db, channel, link, when, locator):
    row = db.execute('SELECT 来源ID FROM 来源 WHERE 渠道=? AND 定位=?', (channel, locator)).fetchone()
    if row:
        return row[0]
    return db.execute('INSERT INTO 来源(渠道,原始链接,获取时间,定位) VALUES (?,?,?,?)', (channel, link, when, locator)).lastrowid


def rows_with_line(path, opener=open):
    with opener(path, 'rt', encoding='utf-8-sig', newline='') as f:
        reader = csv.DictReader(f)
        for r in reader:
            yield reader.line_num, r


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
        return True


# ---------- 清理上次写的内容 ----------
NEW_TABLES = {
    '开源来源说明': '''CREATE TABLE 开源来源说明 (渠道 TEXT PRIMARY KEY, 许可 TEXT, 上游 TEXT, 说明 TEXT, 本机文件 TEXT)''',
    '球队Elo': '''CREATE TABLE 球队Elo (球队ID TEXT NOT NULL REFERENCES 球队, 日期 TEXT NOT NULL, elo REAL NOT NULL, 是否推算 INTEGER NOT NULL,
                  来源ID INTEGER NOT NULL REFERENCES 来源, 原始行号 INTEGER NOT NULL, 原俱乐部名 TEXT, 原国家 TEXT, 对上方法 TEXT,
                  PRIMARY KEY (球队ID, 日期))''',
    '球员外部资料': '''CREATE TABLE 球员外部资料 (球员行号 INTEGER PRIMARY KEY, 球队ID TEXT REFERENCES 球队, 姓名 TEXT, TM球员ID TEXT NOT NULL,
                  出生日期 TEXT, 身高cm INTEGER, 惯用脚 TEXT, 位置 TEXT, TM现俱乐部 TEXT, 对上方法 TEXT NOT NULL, 置信 TEXT NOT NULL,
                  来源ID INTEGER NOT NULL REFERENCES 来源)''',
    '球队场馆外部资料': '''CREATE TABLE 球队场馆外部资料 (球队ID TEXT PRIMARY KEY REFERENCES 球队, TM俱乐部ID TEXT NOT NULL, TM俱乐部名 TEXT, 球场名 TEXT,
                  容量 INTEGER, 对上方法 TEXT NOT NULL, 来源ID INTEGER NOT NULL REFERENCES 来源, 写入球队资料主场 INTEGER NOT NULL DEFAULT 0,
                  写入球队资料容量 INTEGER NOT NULL DEFAULT 0, 原主场值 TEXT, 与库内主场名一致 TEXT)''',
    '球队英文名候选': '''CREATE TABLE 球队英文名候选 (球队ID TEXT NOT NULL REFERENCES 球队, 候选英文名 TEXT NOT NULL, 标准名 TEXT, 候选类型 TEXT, 赛事范围 TEXT,
                  来源ID INTEGER NOT NULL REFERENCES 来源, 原始行号 INTEGER, 冲突标记 TEXT, 库内是否已有fd名 INTEGER NOT NULL,
                  PRIMARY KEY (球队ID, 候选英文名, 标准名))''',
}


def clear(db):
    with Item(db, '0清理上次导入') as st:
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if '球队场馆外部资料' in tables:      # 还原上次填进 球队资料 的主场名、容量
            for tid, wh, wc, old in db.execute('SELECT 球队ID,写入球队资料主场,写入球队资料容量,原主场值 FROM 球队场馆外部资料').fetchall():
                if wc:
                    db.execute('UPDATE 球队资料 SET 容量=NULL WHERE 球队ID=?', (tid,))
                if wh:
                    db.execute('UPDATE 球队资料 SET 主场=?,主场来源=NULL WHERE 球队ID=?', (old, tid))
        for t in NEW_TABLES:
            db.execute(f'DROP TABLE IF EXISTS "{t}"')
        mark = ','.join('?' for _ in CHANNELS)
        sub = f'(SELECT 来源ID FROM 来源 WHERE 渠道 IN ({mark}))'
        db.execute(f'DELETE FROM 赔率 WHERE 来源ID IN {sub}', CHANNELS)
        db.execute(f'DELETE FROM 比赛统计 WHERE 来源ID IN {sub}', CHANNELS)
        games = [r[0] for r in db.execute('SELECT DISTINCT 比赛ID FROM 比赛来源 WHERE 渠道=?', (XG,))]
        db.execute('DELETE FROM 比赛来源 WHERE 渠道=?', (XG,))
        for mid in games:      # 只删已经没有任何其它来源的比赛
            if not db.execute('SELECT 1 FROM 比赛来源 WHERE 比赛ID=?', (mid,)).fetchone():
                db.execute('DELETE FROM 比赛 WHERE 比赛ID=?', (mid,))
        db.execute('DELETE FROM 球队 WHERE 球队ID LIKE ? AND 首见渠道=?', (NEW_TEAM_PREFIX + '%', XG))
        db.execute(f'DELETE FROM 来源 WHERE 渠道 IN ({mark})', CHANNELS)
        for t, ddl in NEW_TABLES.items():
            db.execute(ddl)
        st['已清理比赛'] = len(games)


# ---------- 球队名字索引 ----------
def team_index(db):
    names = collections.defaultdict(set)
    country = collections.defaultdict(set)
    for tid, fd, fa, api in db.execute('SELECT 球队ID,"football-data名字","football-data别名","API-Football名字" FROM 球队'):
        for v in [fd, api] + (fa or '').split('；'):
            if v:
                names[nen(v)].add(tid)
    for tid, lg in db.execute('SELECT 主队ID,中文名 FROM 比赛 b JOIN 赛事 e ON e.leagueId=b.赛事 UNION SELECT 客队ID,中文名 FROM 比赛 b JOIN 赛事 e ON e.leagueId=b.赛事'):
        if lg in LEAGUE_COUNTRY:
            country[tid].add(LEAGUE_COUNTRY[lg])
    return names, country


def pick_team(names, country, name, nation=None):
    """按名字找球队；同名多个时按国家再筛。返回 (tid 或 None, 方法)。"""
    ids = set(names.get(nen(name), ()))
    if nation:
        known = {t for t in ids if country.get(t)}
        same = {t for t in known if nation in country[t]}
        if same:
            return (same.pop(), '名字+国家') if len(same) == 1 else (None, '多个')
        unknown = ids - known
        if len(unknown) == 1 and not same:
            return unknown.pop(), '名字(国家未知,唯一)'
        return (None, '无' if not ids else '国家不符或多个')
    return (ids.pop(), '名字') if len(ids) == 1 else (None, '无' if not ids else '多个')


# ---------- 1. 法甲、葡超 2024-25 ----------
def import_games(db):
    path = OPEN / 'xgabora/Matches.csv'
    when = fetched(path)
    link = rel(path)
    names, country = team_index(db)
    league = {r[0]: r[1] for r in db.execute('SELECT 中文名,leagueId FROM 赛事')}
    divs = {'F1': league['法甲'], 'P1': league['葡超']}
    rows = [(ln, r) for ln, r in rows_with_line(path) if r['Division'] in divs and SEASON_LO <= r['MatchDate'] <= SEASON_HI]
    # 球队解析
    resolve, newteams = {}, {}
    for dv in divs:
        for n in sorted({r[k] for _, r in rows if r['Division'] == dv for k in ('HomeTeam', 'AwayTeam')}):
            if (dv, n) in MANUAL_TEAM:
                resolve[dv, n] = MANUAL_TEAM[dv, n]
                continue
            tid, how = pick_team(names, country, n, LEAGUE_COUNTRY['法甲' if dv == 'F1' else '葡超'])
            if tid is None and how == '无':
                newteams[dv, n] = None
            elif tid is None:
                raise ValueError(f'队名无法唯一确定：{dv} {n} {how}')
            else:
                resolve[dv, n] = tid
    first_day = {}
    for ln, r in rows:
        for k in ('HomeTeam', 'AwayTeam'):
            first_day.setdefault((r['Division'], r[k]), (r['MatchDate'], ln))
    for i, (dv, n) in enumerate(sorted(newteams), 1):
        tid = f'{NEW_TEAM_PREFIX}{i:04d}'
        day, ln = first_day[dv, n]
        db.execute('''INSERT INTO 球队(球队ID,本地编号,首见日期,首见渠道,首见链接,获取时间,出现过的赛事,"football-data名字",备注) VALUES (?,?,?,?,?,?,?,?,?)''',
                   (tid, tid, day, XG, f'{link}#L{ln}', when, '法甲' if dv == 'F1' else '葡超', n,
                    '单源（待核）；xgabora（上游 football-data，不是独立来源）；2024-25 降级队，开源导入.py 新建'))
        resolve[dv, n] = tid
    db.execute('INSERT OR REPLACE INTO 开源来源说明 VALUES (?,?,?,?,?)',
               (XG, 'MIT', 'football-data.co.uk（比赛、射门、角球、赔率均来自上游；不是独立第二来源）；Elo 为 xgabora 自带，2025-06-15 起为项目自行推算',
                '2024-25 法甲/葡超整季取自 Matches.csv；赔率列 OddHome/Draw/Away=football-data 的 Avg 开盘，MaxHome/Draw/Away=Max 开盘，Over25/Under25=Avg>2.5/<2.5，MaxOver25/MaxUnder25=Max>2.5/<2.5（已与本机 football-data F1_2425/P1_2425.csv 逐场核对一致）；HandiSize/HandiHome/HandiAway 与 football-data 的 AHh/AvgAHH/AvgAHA 对不上，未导入',
                rel(path)))
    stat = collections.Counter(新建球队=len(newteams))
    for ln, r in rows:
        dv = r['Division']
        h, a = resolve[dv, r['HomeTeam']], resolve[dv, r['AwayTeam']]
        local = datetime.datetime.combine(datetime.date.fromisoformat(r['MatchDate']),
                                          datetime.time.fromisoformat(r['MatchTime']), UK)
        dt = local.astimezone(BJ)
        mid = 'M' + hashlib.sha256('|'.join((str(divs[dv]), str(dt.date()), h, a)).encode()).hexdigest()[:20]
        if db.execute('SELECT 1 FROM 比赛 WHERE 比赛ID=?', (mid,)).fetchone():
            stat['已存在跳过'] += 1
            continue
        half, final = score(r['HTHome'], r['HTAway']), score(r['FTHome'], r['FTAway'])
        db.execute('INSERT INTO 比赛 VALUES (?,?,?,?,?,?,?,?,?,?)',
                   (mid, divs[dv], '2024-25', str(dt.date()), dt.isoformat(timespec='seconds'), h, a, half, final, None))
        sid = add_source(db, XG, link, when, f'{link}#L{ln}')
        db.execute('INSERT INTO 比赛来源 VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
                   (mid, sid, XG, str(dt.date()), dt.isoformat(timespec='seconds'), '2024-25', dv, r['HomeTeam'], r['AwayTeam'],
                    half, final, '完'))
        vals = [integer(r[k]) for k in ('HomeShots', 'AwayShots', 'HomeTarget', 'AwayTarget')] + [None, None] + \
               [integer(r[k]) for k in ('HomeCorners', 'AwayCorners', 'HomeYellow', 'AwayYellow', 'HomeRed', 'AwayRed', 'HomeFouls', 'AwayFouls')]
        if any(v is not None for v in vals):
            db.execute('INSERT INTO 比赛统计 VALUES (?,?,?,' + ','.join('?' for _ in vals) + ')', (mid, sid, XG, *vals))
            stat['统计'] += 1
        for company, o in (('Avg', ('OddHome', 'OddDraw', 'OddAway')), ('Max', ('MaxHome', 'MaxDraw', 'MaxAway'))):
            v = [num(r[k]) for k in o]
            if any(x is not None for x in v):
                db.execute('INSERT INTO 赔率 VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',
                           (mid, sid, XG, company, '胜平负', '开盘', *v, None, None, None, when))
                stat['赔率'] += 1
        for company, o in (('Avg', ('Over25', 'Under25')), ('Max', ('MaxOver25', 'MaxUnder25'))):
            v = [num(r[k]) for k in o]
            if any(x is not None for x in v):
                db.execute('INSERT INTO 赔率 VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',
                           (mid, sid, XG, company, '大小球', '开盘', None, None, None, 2.5, v[0], v[1], when))
                stat['赔率'] += 1
        stat['比赛_' + dv] += 1
    return dict(stat)


# ---------- 2. Elo ----------
def import_elo(db):
    path = OPEN / 'xgabora/EloRatings.csv'
    when, link = fetched(path), rel(path)
    names, country = team_index(db)
    sid = add_source(db, XG, link, when, link)
    rows = [(ln, r) for ln, r in rows_with_line(path)]
    pairs = sorted({(r['club'], r['country']) for _, r in rows})
    chosen, bad = {}, collections.Counter()
    for club, nation in pairs:
        tid, how = pick_team(names, country, club, nation)
        if tid is None:
            bad[nation] += 1
        else:
            chosen[club, nation] = (tid, how)
    owner = collections.defaultdict(list)
    for k, (tid, how) in chosen.items():
        owner[tid].append(k)
    dup = {t for t, ks in owner.items() if len(ks) > 1}      # 一个队对上多个 Elo 俱乐部，不敢用
    n = 0
    for ln, r in rows:
        k = (r['club'], r['country'])
        if k not in chosen or chosen[k][0] in dup:
            continue
        tid, how = chosen[k]
        db.execute('INSERT INTO 球队Elo VALUES (?,?,?,?,?,?,?,?,?)',
                   (tid, r['date'], float(r['elo']), 1 if r['date'] >= ELO_INFER_FROM else 0, sid, ln, r['club'], r['country'], how))
        n += 1
    teams = len({v[0] for k, v in chosen.items() if v[0] not in dup})
    return {'Elo行数': n, '对上球队数': teams, 'Elo俱乐部总数': len(pairs), '对不上的俱乐部数': sum(bad.values()),
            '一队多俱乐部放弃': {t: [list(k) for k in owner[t]] for t in dup}, '其中推算行': db.execute('SELECT COUNT(*) FROM 球队Elo WHERE 是否推算=1').fetchone()[0],
            '对不上按国家': dict(bad)}


# ---------- TM 俱乐部 ----------
def tm_clubs_for_teams(db):
    path = OPEN / 'transfermarkt-datasets/clubs.csv.gz'
    db.execute('INSERT OR REPLACE INTO 开源来源说明 VALUES (?,?,?,?,?)',
               (TMD, 'CC0', 'transfermarkt-datasets（数据已停更，最晚比赛日 2026-07-06）',
                '球员出生日期、身高、惯用脚、位置只进 球员外部资料（含对上方法与置信）；球场名、容量进 球队场馆外部资料，并只填 球队资料 里的空值',
                rel(path)))
    clubs = [(ln, r) for ln, r in rows_with_line(path, gzip.open) if int(r['last_season'] or 0) >= 2025]
    names, country = team_index(db)
    result = {}
    pool = [(club_key(r['name']), TM_COUNTRY.get(r['domestic_competition_id']), ln, r, set(nm(r['name']).split())) for ln, r in clubs]
    for tid, fd, fa, api in db.execute('SELECT 球队ID,"football-data名字","football-data别名","API-Football名字" FROM 球队'):
        raw = [v for v in [fd, api] + (fa or '').split('；') if v]
        keys = {club_key(v) for v in raw}
        keys.discard('')
        if not keys:
            continue
        known = country.get(tid)
        hits = {(ln, r['club_id']): (ln, r) for k, c, ln, r, _ in pool if k in keys and ((not known) or (c in known))}
        how = '名称' if known else '名称(国家未知)'
        if not hits and known:      # 模糊：我方名字的全部单词都出现在 TM 名字里（Newcastle→Newcastle United），同国且唯一
            toks = [set(nm(v).split()) for v in raw]
            hits = {(ln, r['club_id']): (ln, r) for k, c, ln, r, tt in pool
                    if c in known and any(t and len(''.join(t)) >= 5 and t <= tt for t in toks)}
            how = '名称模糊(同国)'
        if len(hits) == 1:
            result[tid] = (*next(iter(hits.values())), how)
    claims = collections.Counter(v[1]['club_id'] for v in result.values())
    for tid in [t for t, v in result.items() if claims[v[1]['club_id']] > 1]:     # 一个 TM 俱乐部被多个我方球队认领，全部放弃
        del result[tid]
    return result


# ---------- 3. 球员 ----------
def import_players(db):
    path = OPEN / 'transfermarkt-datasets/players.csv.gz'
    when = fetched(path)
    link = rel(path)
    tmc = tm_clubs_for_teams(db)
    tmp = [(ln, r) for ln, r in rows_with_line(path, gzip.open)]
    by_club = collections.defaultdict(list)
    by_name = collections.defaultdict(list)
    for ln, r in tmp:
        by_name[nm(r['name'])].append((ln, r))
        if int(r['last_season'] or 0) >= 2025:
            by_club[r['current_club_id']].append((ln, r))
    roster = {}
    for tid, (_, c, _) in {t: (v[0], v[1], v[2]) for t, v in tmc.items()}.items():
        full, ini = collections.defaultdict(list), collections.defaultdict(list)
        for ln, r in by_club.get(c['club_id'], ()):
            toks = nm(r['name']).split()
            full[' '.join(toks)].append((ln, r))
            if len(toks) > 1:
                ini[toks[0][0] + ' ' + toks[-1]].append((ln, r))
        roster[tid] = (full, ini)
    stat = collections.Counter()
    for rid, tid, name in db.execute('SELECT rowid,球队ID,姓名 FROM 球员').fetchall():
        toks = nm(name).split()
        if not toks:
            stat['无姓名'] += 1
            continue
        key = ' '.join(toks)
        found = None
        if tid in roster:
            full, ini = roster[tid]
            c = full.get(key, [])
            if len(c) == 1:
                found = (c[0], '名字+球队', '高')
            elif len(c) > 1:
                stat['球队内同名多人放弃'] += 1
                continue
            elif len(toks) > 1:
                c = [x for x in ini.get(toks[0][0] + ' ' + toks[-1], [])]
                if len(c) == 1 and len(nm(c[0][1]['name']).split()) > 1:
                    found = (c[0], '首字母姓+球队', '中')
                elif len(c) > 1:
                    stat['首字母姓多人放弃'] += 1
                    continue
        if found is None:
            c = by_name.get(key, [])
            if len(c) == 1:
                found = (c[0], '仅名字', '低')
        if found is None:
            stat['对不上'] += 1
            continue
        (ln, r), how, conf = found
        dob = (r['date_of_birth'] or '')[:10] or None
        if dob is None:
            stat['TM无出生日期'] += 1
            continue
        sid = add_source(db, TMD, r['url'] or link, when, f'{link}#player_id={r["player_id"]}')
        height = integer(r['height_in_cm']) or None
        pos = '/'.join(x for x in (r['position'], r['sub_position']) if x) or None
        db.execute('INSERT INTO 球员外部资料 VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
                   (rid, tid, name, r['player_id'], dob, height, r['foot'] or None, pos, r['current_club_name'] or None, how, conf, sid))
        stat[f'{how}({conf})'] += 1
    stat['球员行数'] = db.execute('SELECT COUNT(*) FROM 球员').fetchone()[0]
    stat['能对上的球队数'] = len(roster)
    return dict(stat)


# ---------- 4. 球场 ----------
def import_stadiums(db):
    path = OPEN / 'transfermarkt-datasets/clubs.csv.gz'
    when, link = fetched(path), rel(path)
    tmc = tm_clubs_for_teams(db)
    stat = collections.Counter()
    have = {r[0]: r for r in db.execute('SELECT 球队ID,主场,容量 FROM 球队资料')}
    for tid, (ln, c, how) in sorted(tmc.items()):
        seats = integer(c['stadium_seats']) or None
        stadium = clean(c['stadium_name']) or None
        if not seats and not stadium:
            stat['TM无球场信息'] += 1
            continue
        sid = add_source(db, TMD, c['url'] or link, when, f'{link}#club_id={c["club_id"]}')
        wh = wc = 0
        old_home = None
        same = None
        if tid in have and not NOFILL:
            _, home, cap = have[tid]
            old_home = home
            if stadium and (home is None or not str(home).strip()):
                db.execute('UPDATE 球队资料 SET 主场=?,主场来源=? WHERE 球队ID=?',
                           (stadium, json.dumps({'channel': TMD, 'url': c['url'], 'checked': when}, ensure_ascii=False), tid))
                wh = 1
            if seats and cap is None:
                db.execute('UPDATE 球队资料 SET 容量=? WHERE 球队ID=?', (seats, tid))
                wc = 1
            if home and stadium:
                same = '是' if nen(home) == nen(stadium) or nen(home) in nen(stadium) or nen(stadium) in nen(home) else '否'
        db.execute('INSERT INTO 球队场馆外部资料 VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                   (tid, c['club_id'], clean(c['name']), stadium, seats, how, sid, wh, wc, old_home, same))
        stat['入场馆表'] += 1
        stat['写入球队资料容量'] += wc
        stat['写入球队资料主场'] += wh
        stat['无球队资料行'] += tid not in have
    stat['库内球队数'] = db.execute('SELECT COUNT(*) FROM 球队').fetchone()[0]
    stat['未对上TM俱乐部的球队数'] = stat['库内球队数'] - len(tmc)
    stat['球队资料行数'] = len(have)
    stat['球队资料中对上TM'] = sum(1 for t in have if t in tmc)
    return dict(stat)


# ---------- 5. 英文队名候选（不写进 球队 正式字段） ----------
def import_candidates(db, conflict_out):
    path = OPEN / 'lottery-football/team_name_mappings.csv'
    when, link = fetched(path), rel(path)
    sid = add_source(db, LF, link, when, link)
    db.execute('INSERT OR REPLACE INTO 开源来源说明 VALUES (?,?,?,?,?)',
               (LF, '无开源许可证', 'github qqyg000/lottery-football', '只在本机库使用；英文队名只进 球队英文名候选，不写 球队 正式字段，不得导出到入库文件', rel(path)))
    mp = list(rows_with_line(path))
    a2s, s2a = collections.defaultdict(set), collections.defaultdict(set)
    line = {}
    meta = {}
    for ln, r in mp:
        a, s = r['alias_team_name'], r['standard_team_name']
        a2s[a].add(s)
        s2a[s].add(a)
        a2s[s].add(s)
        line.setdefault((s, a), ln)
        meta.setdefault((s, a), (r['alias_type'], r['competition']))
    strict = {a: s for a, s in a2s.items() if CJK.search(a) and len(s) > 1}
    loose = {}
    for s, al in s2a.items():
        if CJK.search(s):
            ens = {nen(x) for x in al if not CJK.search(x)}
            if len(ens) > 1:
                loose[s] = sorted(x for x in al if not CJK.search(x))
    out = []
    stat = collections.Counter()
    cols = ('中文全名', '简称', '球探名字', '球探别名', 'football-data名字', 'football-data别名', 'API-Football名字')
    for row in db.execute('SELECT 球队ID,' + ','.join(f'"{c}"' for c in cols) + ' FROM 球队').fetchall():
        tid, d = row[0], dict(zip(cols, row[1:]))
        cn = {d[c] for c in ('中文全名', '简称', '球探名字') if d[c]} | set(splitn(d['球探别名']))
        stds = set()
        for n in cn:
            stds |= a2s.get(n, set())
        fd = {nen(x) for x in ([d['football-data名字']] if d['football-data名字'] else []) + splitn(d['football-data别名'])}
        has_fd = 1 if fd else 0
        cand = {}
        for s in stds:
            for a in s2a[s]:
                if not CJK.search(a):
                    cand.setdefault((a, s), None)
        if not cand:
            continue
        stat['有候选的球队'] += 1
        stat['其中库内原本无fd名(新对上)'] += 0 if has_fd else 1
        for (a, s) in sorted(cand):
            flags = []
            via = sorted(n for n in cn if len(a2s.get(n, ())) > 1 and s in a2s[n] and CJK.search(n))
            if via:
                flags.append('严格冲突:' + '、'.join(f'{n}→{"|".join(sorted(a2s[n]))}' for n in via))
            if s in loose:
                flags.append('宽松冲突:同标准名下有' + '|'.join(loose[s][:6]))
            if fd and nen(a) not in fd:
                flags.append('与库内fd名写法不同')
            typ, comp = meta.get((s, a), ('', ''))
            db.execute('INSERT INTO 球队英文名候选 VALUES (?,?,?,?,?,?,?,?,?)',
                       (tid, a, s, typ, comp, sid, line.get((s, a)), '；'.join(flags) or None, has_fd))
            stat['候选行'] += 1
            if any(f.startswith(('严格', '宽松')) for f in flags):
                stat['冲突候选行'] += 1
                out.append([tid, d['中文全名'], d['football-data名字'] or '', d['API-Football名字'] or '', a, s,
                            '严格' if any(f.startswith('严格') for f in flags) else '', '宽松' if s in loose else '',
                            '；'.join(flags), line.get((s, a)), typ, comp])
    Path(conflict_out).parent.mkdir(parents=True, exist_ok=True)
    with open(conflict_out, 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.writer(f)
        w.writerow(['球队ID', '中文全名', '库内fd名', '库内API名', '候选英文名', '标准名', '严格冲突', '宽松冲突', '冲突说明',
                    '对照表原始行号', '类型', '赛事范围'])
        w.writerows(out)
    stat['冲突待核CSV行数'] = len(out)
    stat['冲突待核涉及球队数'] = len({r[0] for r in out})
    stat['对照表严格冲突总数'] = len(strict)
    stat['对照表宽松冲突总数'] = len(loose)
    return dict(stat)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--db', default=str(ROOT / '知识库.db'))
    p.add_argument('--冲突输出', default=os.path.expanduser('~/足彩-开源对账/报告/队名冲突待核.csv'))
    p.add_argument('--只清理', action='store_true')
    p.add_argument('--不填球队资料', action='store_true', help='不把球场名、容量写进 球队资料，只留在 球队场馆外部资料')
    a = p.parse_args()
    global NOFILL
    NOFILL = a.不填球队资料
    db = sqlite3.connect(a.db, isolation_level=None)
    db.execute('PRAGMA foreign_keys = ON')
    clear(db)
    if not a.只清理:
        with Item(db, '1法甲葡超2024-25') as st:
            st.update(import_games(db))
        with Item(db, '2Elo') as st:
            st.update(import_elo(db))
        with Item(db, '3球员外部资料') as st:
            st.update(import_players(db))
        with Item(db, '4球场名容量') as st:
            st.update(import_stadiums(db))
        with Item(db, '5英文队名候选') as st:
            st.update(import_candidates(db, a.冲突输出))
    print(json.dumps(STATS, ensure_ascii=False, indent=1))
    bad = db.execute('PRAGMA foreign_key_check').fetchall()
    print('integrity_check:', db.execute('PRAGMA integrity_check').fetchone()[0], '| foreign_key_check 行数:', len(bad))
    db.close()
    return 1 if any('失败' in v for v in STATS.values()) or bad else 0


if __name__ == '__main__':
    sys.exit(main())
