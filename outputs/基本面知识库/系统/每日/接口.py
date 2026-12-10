"""阶段 5 里 API-Football 的部分（D-031）。只用标准库，Python 3.9 能跑。

- 配对（D-032 放宽，见 pair）：同赛事、北京时间开球相差不超过 2 小时、两边都唯一；名字去掉俱乐部前后缀
  再比（club_key），两队都对上，或一边对上、另一边编号没被占也算；只对上一边的，有比分时比分要一样。
- 本机库：本机/api-football/接口.db。知识库.db 每天早上从零重建，API 的表放在这个常驻的库里，
  只用 CREATE TABLE IF NOT EXISTS，不动知识库.db 的表结构。
- 9.1 的 API 赛果写进 本机/每日/<日期>/接口赛果.json，并当一个来源并进知识库.db 的 比赛来源；
  以后重建时 入库.load_daily 会再读这些文件，结果一样。
- 出错（报错、到上限、配不上）都记进结果的"失败"，不抛给别的步骤。
"""
import csv
import io
import json
import re
import sqlite3
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unicodedata import normalize

from 每日.通用 import ROOT, local_day, now, read, replace, save
from 时间 import iso_time

SYSTEM = Path(__file__).resolve().parents[1]
API = 'API-Football'
TC, QT = '体彩官网', '球探'
PROVISIONAL = '单源（待核）'
API_DB = ROOT / '本机/api-football/接口.db'
LEAGUE_FILE = SYSTEM / '接口/赛事对照.json'
ROSTER_FILE = ROOT / '数据/球队对照表.csv'
OTHER_FILE = ROOT / '数据/非体彩球队.csv'
WINDOW = timedelta(hours=2)
DAY = timedelta(days=1)
API_BASE = 'https://v3.football.api-sports.io/'
FIXTURE_URL = API_BASE + 'fixtures?id=%d'
TZ = 'Asia/Shanghai'
DONE = {'FT', 'AET', 'PEN'}
# 免费档一场一次，按 D-031 第 6 条的顺序保额度。
ORDER = ('9.1 赛果', '9.4 首发', '9.2 编号和伤停', '赔率')

SCHEMA = '''
CREATE TABLE IF NOT EXISTS 比赛对照 (
    API比赛编号 INTEGER PRIMARY KEY, 赛事 TEXT NOT NULL, API联赛编号 INTEGER NOT NULL, 开球 TEXT,
    主队API编号 INTEGER, 客队API编号 INTEGER, 主队API名 TEXT, 客队API名 TEXT,
    主队ID TEXT, 客队ID TEXT, 体彩matchId TEXT, 库比赛ID TEXT, 全场比分 TEXT, 状态 TEXT,
    来源 TEXT NOT NULL, 获取时间 TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS 球队配对 (
    球队ID TEXT NOT NULL, API队编号 INTEGER NOT NULL, API队名 TEXT, API比赛编号 INTEGER NOT NULL,
    来源 TEXT NOT NULL, 获取时间 TEXT NOT NULL, PRIMARY KEY (球队ID, API队编号, API比赛编号));
CREATE TABLE IF NOT EXISTS 首发 (
    API比赛编号 INTEGER NOT NULL, API队编号 INTEGER NOT NULL, 队名 TEXT, 身份 TEXT NOT NULL,
    球员编号 INTEGER, 球员 TEXT NOT NULL, 号码 INTEGER, 位置 TEXT,
    来源 TEXT NOT NULL, 获取时间 TEXT NOT NULL, PRIMARY KEY (API比赛编号, API队编号, 身份, 球员));
CREATE TABLE IF NOT EXISTS 事件 (
    API比赛编号 INTEGER NOT NULL, 序号 INTEGER NOT NULL, 分钟 INTEGER, 补时 INTEGER,
    API队编号 INTEGER, 队名 TEXT, 球员编号 INTEGER, 球员 TEXT, 关联球员编号 INTEGER, 关联球员 TEXT,
    类型 TEXT, 详情 TEXT, 说明 TEXT, 来源 TEXT NOT NULL, 获取时间 TEXT NOT NULL,
    PRIMARY KEY (API比赛编号, 序号));
CREATE TABLE IF NOT EXISTS 比赛统计 (
    API比赛编号 INTEGER NOT NULL, API队编号 INTEGER NOT NULL, 队名 TEXT, 项目 TEXT NOT NULL, 数值 TEXT,
    来源 TEXT NOT NULL, 获取时间 TEXT NOT NULL, PRIMARY KEY (API比赛编号, API队编号, 项目));
CREATE TABLE IF NOT EXISTS 伤停 (
    查询日期 TEXT NOT NULL, API比赛编号 INTEGER NOT NULL, API联赛编号 INTEGER, API队编号 INTEGER NOT NULL,
    队名 TEXT, 球队ID TEXT, 球员编号 INTEGER, 球员 TEXT NOT NULL, 类型 TEXT, 原因 TEXT,
    来源 TEXT NOT NULL, 获取时间 TEXT NOT NULL, PRIMARY KEY (查询日期, API比赛编号, API队编号, 球员));
CREATE TABLE IF NOT EXISTS 赔率 (
    API比赛编号 INTEGER NOT NULL, 公司编号 INTEGER NOT NULL, 公司 TEXT, 玩法编号 INTEGER NOT NULL, 玩法 TEXT,
    选项 TEXT NOT NULL, 赔率 TEXT, 接口更新时间 TEXT, 来源 TEXT NOT NULL, 获取时间 TEXT NOT NULL,
    PRIMARY KEY (API比赛编号, 公司编号, 玩法编号, 选项, 获取时间));
'''


# ---------- 名字和配置 ----------
def key(name):
    """去重音、去大小写和标点后比较。"""
    text = ''.join(c for c in normalize('NFKD', name or '').casefold() if not re.match(r'[̀-ͯ]', c))
    return re.sub(r'[\W_]', '', text.replace('ø', 'o').replace('ł', 'l').replace('æ', 'ae').replace('ß', 'ss'))


AFFIX = {'fc', 'cf', 'afc', 'sc', 'ac', 'as', 'ss', 'ssc', 'kv', 'fa', 'cp', 'sk', 'bk', 'fk', 'if', 'sv'}


def club_key(name):
    """名字比较用（D-032）：去掉独立成词的俱乐部前后缀（FC、KV、AS 这类），Utd 当 United，再按 key 比。
    去完什么都不剩的（比如队名就叫 AC），按原名比。"""
    words = [key(w) for w in re.split(r'[\s.\-/]+', name or '')]
    words = ['united' if w == 'utd' else w for w in words if w]
    kept = [w for w in words if w not in AFFIX]
    return ''.join(kept or words)


def name_keys(names):
    """一组名字 -> 比较用的键集合（原样的 key 和去前后缀的 club_key 都放）。"""
    return {f(n) for n in names if n for f in (key, club_key) if f(n)}


def same_name(api_name, keys):
    return key(api_name) in keys or club_key(api_name) in keys


def leagues(path=LEAGUE_FILE):
    rows = read(path)['赛事']
    return {r['API联赛编号']: r['简称'] for r in rows}


def read_csv(path):
    with Path(path).open(newline='', encoding='utf-8') as f:
        return list(csv.DictReader(f))


def team_book(roster=None, others=None):
    """球队ID -> {names: 英文名键集合, api: 已确认的 API 编号或 None}。"""
    roster = read_csv(ROSTER_FILE) if roster is None else roster
    others = (read_csv(OTHER_FILE) if OTHER_FILE.is_file() else []) if others is None else others
    book = {}
    for row in roster:
        names = [row.get('football-data名字'), *row.get('football-data别名', '').split('；'), row.get('Sportsmole名字')]
        api = None
        if row.get('API-Football状态') == '确认' and row.get('API-Football编号'):
            api = int(row['API-Football编号'])
            names.append(row.get('API-Football名字'))
        book[row['体彩teamId']] = dict(names=name_keys(names), api=api)
    for row in others:
        names = [row.get('football-data名字'), *row.get('football-data别名', '').split('；')]
        book.setdefault(row['本地编号'], dict(names=name_keys(names), api=None))
    return book


# ---------- 接口响应整理 ----------
def bj(iso):
    value = iso_time(iso)
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(now().tzinfo)


def fetched(result):
    """接口客户端记的是 UTC 时间，换成北京时间存。"""
    return bj(result['时间UTC']).isoformat(timespec='seconds')


def origin(result):
    return result.get('原始文件') or result['端点']


def fixture_rows(response, known):
    """只留 23 个赛事的比赛。"""
    rows = []
    for item in response or []:
        try:
            lid = int(item['league']['id'])
            if lid not in known:
                continue
            ft = item['score']['fulltime']
            ht = item['score'].get('halftime') or {}
            state = item['fixture']['status']['short']
            score = (int(ft['home']), int(ft['away'])) if state in DONE and ft['home'] is not None else None
            half = (int(ht['home']), int(ht['away'])) if score and ht.get('home') is not None else None
            rows.append(dict(id=int(item['fixture']['id']), league=known[lid], league_id=lid,
                             kick=bj(item['fixture']['date']), state=state, score=score, half=half,
                             home_id=int(item['teams']['home']['id']), away_id=int(item['teams']['away']['id']),
                             home=item['teams']['home']['name'], away=item['teams']['away']['name']))
        except (KeyError, TypeError, ValueError):
            continue
    return rows


# ---------- 配对 ----------
NAMED, FREE = 2, 1


def side_ok(api_id, api_name, team, book, owners):
    """一边能不能对上：NAMED＝按已确认编号或名字对上；FREE＝名字对不上，但编号没被别的已确认球队占着、
    也和这队已确认的编号不矛盾（D-032，只能配另一边是 NAMED 的）；0＝对不上。"""
    info = book.get(team)
    if not info:
        return 0
    if info['api'] is not None:
        return NAMED if info['api'] == api_id else 0
    if owners.get(api_id, team) != team:
        return 0
    return NAMED if same_name(api_name, info['names']) else FREE


def pair(fixtures, games, book, check_score=True):
    """配对（D-032）。fixtures 是 fixture_rows 的结果；games 是库里或名单里的比赛：键、赛事、开球（datetime
    或 None）、日期、主队ID、客队ID、比分（元组或 None）。book 是 team_book 的结果。

    同赛事、开球相差不超过 2 小时；两边都 NAMED，或一边 NAMED 一边 FREE；只有一边对上的，两边都有比分时
    比分必须一样。两队都按名字对上的优先于只对上一边的；同一档里要唯一，一场 API 比赛也只能对一场。
    返回 (对上 [(game, fixture)], 对不上的 game（带 原因）, 比分不一致 [game 带 API])。check_score 只管
    两边都对上、比分不同的那种：True 列进比分不一致，False 照样算对上。"""
    owners = {v['api']: t for t, v in book.items() if v['api'] is not None}
    rejected = defaultdict(list)

    def level(f, g):
        if f['league'] != g['赛事']:
            return 0
        if g.get('开球'):
            if abs(f['kick'] - g['开球']) > WINDOW:
                return 0
        elif str(f['kick'].date()) != str(g['日期']):
            return 0
        sides = (side_ok(f['home_id'], f['home'], g['主队ID'], book, owners),
                 side_ok(f['away_id'], f['away'], g['客队ID'], book, owners))
        if sides == (NAMED, NAMED):
            return 2
        if NAMED in sides and FREE in sides:
            if g.get('比分') and f['score'] and tuple(g['比分']) != tuple(f['score']):
                rejected[g['键']].append(f)
                return 0
            return 1
        return 0

    by_game = {}
    for g in games:
        ranked = [(level(f, g), f) for f in fixtures]
        best = max([n for n, _ in ranked] or [0])
        by_game[g['键']] = [f for n, f in ranked if best and n == best]
    by_fixture = defaultdict(list)
    for g in games:
        for f in by_game[g['键']]:
            by_fixture[f['id']].append(g['键'])
    matched, missing, differ = [], [], []
    for g in games:
        found = by_game[g['键']]
        if len(found) != 1 or len(by_fixture[found[0]['id']]) != 1:
            if found:
                why = 'API 同场不唯一'
            elif rejected[g['键']]:
                why = '一边对上，比分不同（API %d:%d）' % rejected[g['键']][0]['score']
            else:
                why = 'API 没有同场'
            missing.append(dict(g, 原因=why))
            continue
        f = found[0]
        if check_score and g.get('比分') and f['score'] and tuple(g['比分']) != tuple(f['score']):
            differ.append(dict(g, API=f))
            continue
        matched.append((g, f))
    return matched, missing, differ


# ---------- 本机库 ----------
def open_db(path=API_DB):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.executescript(SCHEMA)
    return db


def record_pairs(db, matched, result):
    """比赛对照、球队配对。"""
    got, src = fetched(result), origin(result)
    for g, f in matched:
        score = '%d:%d' % f['score'] if f['score'] else None
        old = db.execute('SELECT 体彩matchId,库比赛ID FROM 比赛对照 WHERE API比赛编号=?', (f['id'],)).fetchone()
        sport = g.get('体彩matchId') or (old[0] if old else None)
        lib = g.get('库比赛ID') or (old[1] if old else None)
        db.execute('INSERT OR REPLACE INTO 比赛对照 VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                   (f['id'], f['league'], f['league_id'], f['kick'].isoformat(), f['home_id'], f['away_id'],
                    f['home'], f['away'], g['主队ID'], g['客队ID'], sport, lib, score, f['state'], src, got))
        for team, api_id, name in ((g['主队ID'], f['home_id'], f['home']), (g['客队ID'], f['away_id'], f['away'])):
            db.execute('INSERT OR IGNORE INTO 球队配对 VALUES (?,?,?,?,?,?)', (team, api_id, name, f['id'], src, got))


def team_status(db):
    """球队ID -> (API名字, API编号, 状态)。2 场都对上才确认；一队多个编号、一个编号多队都算冲突。"""
    rows = db.execute('SELECT 球队ID,API队编号,API队名,COUNT(DISTINCT API比赛编号) FROM 球队配对 '
                      'GROUP BY 球队ID,API队编号').fetchall()
    per_team, per_api = defaultdict(list), defaultdict(set)
    for team, api_id, name, n in rows:
        per_team[team].append((api_id, name, n))
        per_api[api_id].add(team)
    status = {}
    for team, items in per_team.items():
        if len(items) > 1 or any(len(per_api[a]) > 1 for a, _, _ in items):
            status[team] = ('', '', '冲突')
            continue
        api_id, name, n = items[0]
        status[team] = (name, str(api_id), '确认' if n >= 2 else '待核（%d 场）' % n)
    return status


def write_roster(status, path=ROSTER_FILE):
    """把编号写进对照表的三列。已确认的不改；和已确认的编号不同、或名字跟别队重名，都记冲突。"""
    from 核名自查 import check
    raw = Path(path).read_bytes()
    reader = csv.DictReader(io.StringIO(raw.decode('utf-8'), newline=''))
    fields, rows = reader.fieldnames, list(reader)
    conflicts, changed = [], 0
    for row in rows:
        team = row['体彩teamId']
        if team not in status:
            continue
        name, api_id, state = status[team]
        old = (row['API-Football名字'], row['API-Football编号'], row['API-Football状态'])
        if old[2] == '确认' and (state == '冲突' or api_id != old[1]):
            conflicts.append(dict(球队ID=team, 球队=row['简称'], 原编号=old[1], 新编号=api_id or '多个'))
            continue
        if old[2] == '确认':
            continue
        new = (name, api_id, state)
        if state == '冲突':
            conflicts.append(dict(球队ID=team, 球队=row['简称'], 原编号=old[1], 新编号='多个'))
        if new != old:
            row['API-Football名字'], row['API-Football编号'], row['API-Football状态'] = new
            try:
                check(rows)
            except ValueError as exc:
                row['API-Football名字'], row['API-Football编号'], row['API-Football状态'] = old[0], old[1], '冲突'
                conflicts.append(dict(球队ID=team, 球队=row['简称'], 原编号=old[1], 新编号=api_id, 说明=str(exc)))
            changed += (row['API-Football名字'], row['API-Football编号'], row['API-Football状态']) != old
    if changed:
        out = io.StringIO(newline='')
        w = csv.DictWriter(out, fieldnames=fields, lineterminator='\n')
        w.writeheader()
        w.writerows(rows)
        replace(Path(path), out.getvalue().encode('utf-8'))
    return changed, conflicts


# ---------- 知识库.db 里的 API 来源 ----------
def merge_api(db, items):
    """把对上且比分一致的 API 赛果当一个来源并进 比赛来源。已并过的跳过。返回升级的场数。"""
    upgraded = 0
    for item in items:
        found = db.execute('SELECT 比赛ID,赛季,全场比分 FROM 比赛 WHERE 赛事=? AND 主队ID=? AND 客队ID=? '
                           'AND 开球日期 BETWEEN ? AND ?',
                           (item['leagueId'], item['主队ID'], item['客队ID'],
                            str(date.fromisoformat(item['日期']) - DAY),
                            str(date.fromisoformat(item['日期']) + DAY))).fetchall()
        if len(found) != 1 or found[0][2] != item['全场比分']:
            continue
        mid, season, _ = found[0]
        if db.execute('SELECT 1 FROM 来源 WHERE 渠道=? AND 定位=?', (API, str(item['API比赛编号']))).fetchone():
            continue
        sid = db.execute('INSERT INTO 来源(渠道,原始链接,获取时间,定位) VALUES (?,?,?,?)',
                         (API, FIXTURE_URL % item['API比赛编号'],
                          item['获取时间'], str(item['API比赛编号']))).lastrowid
        db.execute('INSERT INTO 比赛来源 VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
                   (mid, sid, API, item['日期'], item['开球'], season, item['API赛事'], item['主队API名'],
                    item['客队API名'], item.get('半场比分'), item['全场比分'], '完'))
        before = db.execute('SELECT 状态 FROM 比赛来源 WHERE 比赛ID=? AND 渠道=?', (mid, QT)).fetchone()
        count = db.execute('SELECT COUNT(*) FROM 比赛来源 WHERE 比赛ID=? AND 全场比分=?',
                           (mid, item['全场比分'])).fetchone()[0]
        if before and before[0] == PROVISIONAL and count >= 2:
            db.execute('UPDATE 比赛来源 SET 状态=? WHERE 比赛ID=? AND 渠道=?', ('完', mid, QT))
            upgraded += 1
    return upgraded


def load_api_results(db, local):
    """重建时由 入库.load_daily 调用。"""
    for path in sorted(Path(local).glob('????-??-??/接口赛果.json')):
        merge_api(db, read(path)['入库'])


def short_names(kb):
    """球队ID -> 简称：先用库里的 球队资料.简称，没有的用对照表的简称、非体彩球队的名字。"""
    names = {}
    try:
        names.update({t: n for t, n in kb.execute('SELECT 球队ID,简称 FROM 球队资料') if n})
    except sqlite3.Error:
        pass
    try:
        for row in read_csv(ROSTER_FILE):
            names.setdefault(row['体彩teamId'], row.get('简称') or row['体彩teamId'])
        for row in (read_csv(OTHER_FILE) if OTHER_FILE.is_file() else []):
            names.setdefault(row['本地编号'], row.get('球探名字') or row.get('football-data名字') or row['本地编号'])
    except (OSError, KeyError):
        pass
    return names


def library_games(db, result_day):
    """库里赛果日前后一天的比赛，带各渠道比分。"""
    names = {lid: name for lid, name in db.execute('SELECT leagueId,中文名 FROM 赛事')}
    rows = db.execute('SELECT 比赛ID,赛事,开球日期,开球时间,主队ID,客队ID,全场比分,体彩matchId FROM 比赛 '
                      'WHERE 开球日期 BETWEEN ? AND ?',
                      (str(result_day - DAY), str(result_day + DAY))).fetchall()
    games = []
    for mid, lid, day, kick, home, away, full, sport in rows:
        if lid not in names:
            continue
        channels = {c: (s, st) for c, s, st in db.execute(
            'SELECT 渠道,全场比分,状态 FROM 比赛来源 WHERE 比赛ID=?', (mid,))}
        games.append(dict(键=mid, 库比赛ID=mid, 赛事=names[lid], leagueId=lid, 日期=day,
                          开球=iso_time(kick) if kick else None, 主队ID=home, 客队ID=away,
                          比分=tuple(map(int, full.split(':'))) if full else None,
                          体彩matchId=str(sport) if sport else None, 渠道=channels))
    return games


# ---------- 每一步 ----------
class Run:
    """一次接口运行：共用一个客户端、一个本机库，记请求数和失败。"""

    def __init__(self, client, db, budget=None):
        self.client, self.db = client, db
        self.failures, self.requests = [], 0
        self.budget = budget  # None：不另设上限，由客户端的 90 次管

    def call(self, step, endpoint, params):
        from 接口 import api_football as af
        if self.budget is not None and self.requests >= self.budget:
            self.failures.append(dict(步骤=step, 请求=endpoint, 原因='本轮额度留给前面的步骤，跳过'))
            return None
        if self.client.stopped:
            self.failures.append(dict(步骤=step, 请求=endpoint, 原因='客户端已停：' + self.client.stopped))
            return None
        try:
            self.requests += 1
            r = self.client.request(endpoint, params)
        except af.QuotaReached as exc:
            self.requests -= 1
            self.failures.append(dict(步骤=step, 请求=endpoint, 原因='到上限：' + str(exc)))
            return None
        except af.ApiError as exc:
            self.failures.append(dict(步骤=step, 请求=endpoint, 原因='接口出错：' + str(exc)))
            return None
        if not r['ok']:
            self.failures.append(dict(步骤=step, 请求=endpoint,
                                      原因='errors：' + json.dumps(r['errors'], ensure_ascii=False)[:200]))
            return None
        return r


def results_step(run, result_day, kb_path, known=None):
    """9.1：昨天的赛果，API 当第三家（体彩卖过）或第二家（体彩没卖）。"""
    known = known or leagues()
    out = dict(请求数=0, API完场=0, 对上=0, 三家一致=0, 两家一致=0, 升级=0, 不一致=[], 对不上=[])
    before = run.requests
    r = run.call('9.1 赛果', '/fixtures', {'date': str(result_day), 'timezone': TZ})
    out['请求数'] = run.requests - before
    if r is None:
        return out, [], []
    every = fixture_rows(r['response'], known)
    fixtures = [f for f in every if f['score']]
    out['API完场'] = len(fixtures)
    with sqlite3.connect(str(kb_path)) as kb:
        games = [g for g in library_games(kb, result_day) if g['比分'] and g['日期'] == str(result_day)]
        matched, missing, differ = pair(fixtures, games, team_book(), check_score=False)
        items, agreed = [], []
        for g, f in matched:
            api = '%d:%d' % f['score']
            others = {c: s for c, (s, _) in g['渠道'].items() if c in (TC, QT)}
            label = dict(比赛ID=g['库比赛ID'], 赛事=g['赛事'], 日期=g['日期'], API比赛编号=f['id'],
                         API=api, **{c: s for c, s in others.items()})
            if any(s != api for s in others.values() if s):
                out['不一致'].append(label)
                continue
            agreed.append((g, f))
            out['三家一致' if TC in others else '两家一致'] += 1
            items.append(dict(API比赛编号=f['id'], leagueId=g['leagueId'], 日期=g['日期'],
                              主队ID=g['主队ID'], 客队ID=g['客队ID'], 开球=f['kick'].isoformat(),
                              API赛事=f['league'], 主队API名=f['home'], 客队API名=f['away'],
                              全场比分=api, 半场比分='%d:%d' % f['half'] if f['half'] else None,
                              获取时间=fetched(r)))
        out['对上'] = len(agreed)
        out['不一致'] += [dict(比赛ID=g['库比赛ID'], 赛事=g['赛事'], 日期=g['日期'], API比赛编号=g['API']['id'],
                             API='%d:%d' % g['API']['score'], 库内='%d:%d' % tuple(g['比分'])) for g in differ]
        names = short_names(kb)
        out['对不上'] = [dict(比赛ID=g['库比赛ID'], 赛事=g['赛事'], 日期=g['日期'], 主队=names.get(g['主队ID'], g['主队ID']),
                             客队=names.get(g['客队ID'], g['客队ID']), 原因=g['原因']) for g in missing]
        by_id = {g['库比赛ID']: g for g in games}
        for d in out['不一致']:
            g = by_id[d['比赛ID']]
            d['主队'], d['客队'] = names.get(g['主队ID'], g['主队ID']), names.get(g['客队ID'], g['客队ID'])
        out['升级'] = merge_api(kb, items)
    record_pairs(run.db, agreed, r)
    run.db.commit()
    return out, items, every


def morning(day, result_day, client=None, kb_path=None, local=None, budget=None):
    """9.1 的接口部分。返回结果并存 本机/每日/<日期>/接口早.json。"""
    from 接口 import api_football as af
    folder = Path(local) / str(day) if local else local_day(day)
    out = dict(日期=str(day), 赛果日=str(result_day), 失败=[])
    try:
        client = client or af.Client()
    except af.ApiError as exc:
        out['失败'].append(dict(步骤='全部', 原因=str(exc)))
        save(folder / '接口早.json', out)
        return out
    db = open_db() if local is None else open_db(Path(local) / '接口.db')
    run = Run(client, db, budget)
    try:
        res, items, every = results_step(run, result_day, kb_path or ROOT / '知识库.db')
        out['9.1'] = res
        save(folder / '接口赛果.json', dict(赛果日=str(result_day), 入库=items))
    except Exception as exc:  # 不拖累别的步骤
        every = []
        out['失败'].append(dict(步骤='9.1 赛果', 原因=type(exc).__name__ + ': ' + str(exc)[:300]))
    try:  # D-032：API 并完以后重算 早更新.json 的来源计数，9.1 和 API 两节数字一致
        from 每日.入库 import recount
        out['早更新重算'] = recount(day, kb_path or ROOT / '知识库.db', folder)
    except Exception as exc:
        out['失败'].append(dict(步骤='早更新重算', 原因=type(exc).__name__ + ': ' + str(exc)[:300]))
    try:
        prev = (Path(local) / str(result_day) if local else local_day(result_day)) / '今日名单.json'
        out['9.4'] = lineups_step(run, result_day, every, prev, leagues(), today=day)
    except Exception as exc:
        out['失败'].append(dict(步骤='9.4 首发', 原因=type(exc).__name__ + ': ' + str(exc)[:300]))
    try:
        changed, conflicts = write_roster(team_status(db)) if local is None else (0, [])
        out['对照表'] = dict(改动行=changed, 冲突=conflicts)
    except Exception as exc:
        out['失败'].append(dict(步骤='对照表', 原因=type(exc).__name__ + ': ' + str(exc)[:300]))
    finally:
        db.close()
    out['失败'] += run.failures
    out['请求数'] = run.requests
    save(folder / '接口早.json', out)
    return out


# ---------- 9.4 实际首发 ----------
def store_fixture(db, item, result):
    """一场 /fixtures?id= 的首发、事件、统计进本机库。"""
    fid, got, src = int(item['fixture']['id']), fetched(result), origin(result)
    for table in ('首发', '事件', '比赛统计'):
        db.execute(f'DELETE FROM {table} WHERE API比赛编号=?', (fid,))
    for team in item.get('lineups') or []:
        tid, tname = team['team']['id'], team['team']['name']
        for role, part in (('首发', 'startXI'), ('替补', 'substitutes')):
            for p in team.get(part) or []:
                p = p.get('player') or {}
                if p.get('name'):
                    db.execute('INSERT OR REPLACE INTO 首发 VALUES (?,?,?,?,?,?,?,?,?,?)',
                               (fid, tid, tname, role, p.get('id'), p['name'], p.get('number'), p.get('pos'), src, got))
    for n, e in enumerate(item.get('events') or []):
        t, pl, ast = e.get('time') or {}, e.get('player') or {}, e.get('assist') or {}
        db.execute('INSERT INTO 事件 VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                   (fid, n, t.get('elapsed'), t.get('extra'), (e.get('team') or {}).get('id'),
                    (e.get('team') or {}).get('name'), pl.get('id'), pl.get('name'), ast.get('id'), ast.get('name'),
                    e.get('type'), e.get('detail'), e.get('comments'), src, got))
    for team in item.get('statistics') or []:
        for s in team.get('statistics') or []:
            db.execute('INSERT OR REPLACE INTO 比赛统计 VALUES (?,?,?,?,?,?,?)',
                       (fid, team['team']['id'], team['team']['name'], s.get('type'),
                        None if s.get('value') is None else str(s['value']), src, got))
    # 球员统计里上场分钟数大于 0 的替补也算登场，记成一条事件以外的补充（类型"出场"）。
    n = len(item.get('events') or [])
    for team in item.get('players') or []:
        for p in team.get('players') or []:
            games = ((p.get('statistics') or [{}])[0] or {}).get('games') or {}
            if games.get('substitute') and (games.get('minutes') or 0) > 0:
                db.execute('INSERT INTO 事件 VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                           (fid, n, None, None, team['team']['id'], team['team']['name'], p['player'].get('id'),
                            p['player'].get('name'), None, None, '出场', '球员统计', str(games.get('minutes')), src, got))
                n += 1


def lineup(db, fid, home_api, away_api):
    """赛后核对用的实际名单：{主/客: 首发、替补、替补登场、完整}；没有首发返回 None。"""
    out = {}
    for side, tid in (('主', home_api), ('客', away_api)):
        rows = db.execute('SELECT 身份,球员 FROM 首发 WHERE API比赛编号=? AND API队编号=?', (fid, tid)).fetchall()
        start = [p for r, p in rows if r == '首发']
        bench = [p for r, p in rows if r == '替补']
        if len(start) != 11:
            return None
        moved = {p for (p,) in db.execute(
            "SELECT 球员 FROM 事件 WHERE API比赛编号=? AND API队编号=? AND 类型 IN ('subst','出场') "
            "UNION SELECT 关联球员 FROM 事件 WHERE API比赛编号=? AND API队编号=? AND 类型='subst'",
            (fid, tid, fid, tid)) if p}
        has_events = db.execute('SELECT 1 FROM 事件 WHERE API比赛编号=?', (fid,)).fetchone()
        out[side] = dict(首发=start, 替补=bench, 替补登场=[p for p in bench if p in moved],
                         完整=bool(bench) and bool(has_events))
    return out


def surname(name):
    words = [w for w in re.split(r'[\s.]+', name or '') if w]
    full = [w for w in words if len(key(w)) > 1]
    return key(full[-1]) if full else key(name), key(words[0])[:1] if words else ''


def score_api(variants, actual):
    """同队按姓氏比。姓氏唯一且首字母不矛盾才算同一人；拿不准记"未核"。"""
    if not actual:
        return '未核', '未见同场已核实际名单'
    pool = actual['首发'] + actual['替补']
    found = set()
    for v in variants:
        last, first = surname(v)
        for p in pool:
            p_last, p_first = surname(p)
            if p_last == last and (not p_first or not first or p_first == first or
                                   len(re.split(r'[\s.]+', p.strip())) < 2):
                found.add(p)
    if len(found) > 1:
        return '未核', '姓氏重名，未能唯一确认'
    player = found.pop() if found else None
    if player in actual['首发']:
        return '错', '实际首发（API-Football）'
    if player in actual['替补登场']:
        return '错', '实际替补登场（API-Football）'
    if player and not actual['完整']:
        return '未核', '列于替补，缺换人事件'
    if player is None:
        if not actual['完整']:
            return '未核', '有首发、缺完整替补及上场资料'
        lasts = {surname(v)[0] for v in variants}
        words = {key(w) for v in variants for w in re.split(r'[\s.]+', v) if len(key(w)) > 2}
        if any(a in surname(p)[0] or surname(p)[0] in a for a in lasts for p in pool if len(a) > 2) or any(
                key(w) in words for p in pool for w in re.split(r'[\s.]+', p)):
            return '未核', '姓名写法不同，未能唯一确认'
    return '对', '未上场（API-Football）' if player else '同场名单无此人（API-Football）'


def api_actual(game, path=API_DB):
    """给 赛后.postmatch 用：按体彩比赛号找 API 首发。返回 (meta, actual) 或 (None, None)。"""
    if not Path(path).is_file():
        return None, None
    db = sqlite3.connect(str(path))
    try:
        row = db.execute('SELECT API比赛编号,主队API编号,客队API编号 FROM 比赛对照 WHERE 体彩matchId=?',
                         (str(game['比赛']),)).fetchone()
        if not row:
            return None, None
        got = db.execute('SELECT 获取时间 FROM 首发 WHERE API比赛编号=? LIMIT 1', (row[0],)).fetchone()
        actual = lineup(db, *row) if got else None
        if not actual:
            return None, None
        return dict(url=FIXTURE_URL % row[0], checked=got[0], channel=API), actual
    finally:
        db.close()




def list_games(path, known_names):
    """今日名单 → 配对用的比赛。键用体彩比赛号。"""
    if not Path(path).is_file():
        return []
    games = []
    for r in read(path)['场次']:
        if r['赛事'] not in known_names:
            continue
        kick = iso_time(r['开球'])
        games.append(dict(键=r['比赛'], 体彩matchId=r['比赛'], 赛事=r['赛事'], 开球=kick, 日期=str(kick.date()),
                          主队ID=r['主队ID'], 客队ID=r['客队ID'], 比分=None, 主队=r.get('主队'), 客队=r.get('客队')))
    return games


FINISH = timedelta(minutes=150)  # 开球不到 150 分钟的不请求（D-032）


def lineups_step(run, result_day, fixtures, list_path, known, today=None, clock=None):
    """9.4：昨天今日名单里打完的比赛，逐场 /fixtures?id=（D-031、D-032）。

    - 开球不到 150 分钟的不请求，记"未完场"；
    - 状态不是 FT、AET、PEN 的不存首发，记进"未打完"（带状态）；
    - 没有编号、又是今天开球的，补一次 /fixtures?date=<今天> 来配（只在有这种场次时请求）。"""
    today = today or result_day + DAY
    clock = clock or now()
    out = dict(请求数=0, 名单场数=0, 有编号=0, 有首发=0, 对不上=[], 未完场=[], 未打完=[], 补今天赛程=0)
    games = list_games(list_path, set(known.values()))
    out['名单场数'] = len(games)

    def who(g, **extra):
        return dict(比赛=g['键'], 赛事=g['赛事'], 主队=g.get('主队'), 客队=g.get('客队'), **extra)

    ripe = []
    for g in games:
        if clock - g['开球'] < FINISH:
            out['未完场'].append(who(g, 开球=g['开球'].isoformat(timespec='minutes')))
        else:
            ripe.append(g)
    ids = {}
    for g in ripe:
        row = run.db.execute('SELECT API比赛编号 FROM 比赛对照 WHERE 体彩matchId=?', (g['键'],)).fetchone()
        if row:
            ids[g['键']] = row[0]
    rest = [g for g in ripe if g['键'] not in ids]
    pool = list(fixtures or [])
    before = run.requests
    if any(g['开球'].date() == today for g in rest):
        r = run.call('9.4 首发', '/fixtures', {'date': str(today), 'timezone': TZ})
        out['补今天赛程'] = 1
        if r is not None:
            pool += fixture_rows(r['response'], known)
    if rest and pool:
        matched, missing, _ = pair(pool, rest, team_book(), check_score=False)
        for g, f in matched:
            ids[g['键']] = f['id']
        out['对不上'] = [who(g, 原因=g['原因']) for g in missing]
    elif rest:
        out['对不上'] = [who(g, 原因='没有可配对的 API 赛程') for g in rest]
    out['有编号'] = len(ids)
    for g in ripe:
        fid = ids.get(g['键'])
        if fid is None:
            continue
        r = run.call('9.4 首发', '/fixtures', {'id': fid, 'timezone': TZ})
        if r is None:
            continue
        items = r['response'] or []
        if not items:
            continue
        item = items[0]
        f = fixture_rows([item], known)
        if f:
            record_pairs(run.db, [(dict(g, 库比赛ID=None), f[0])], r)
        state = ((item.get('fixture') or {}).get('status') or {}).get('short')
        if state not in DONE:
            out['未打完'].append(who(g, API比赛编号=fid, 状态=state))
            continue
        store_fixture(run.db, item, r)
        out['有首发'] += bool(item.get('lineups'))
    run.db.commit()
    out['请求数'] = run.requests - before
    return out


# ---------- 9.2 编号、伤停、赔率 ----------
def store_injuries(db, day, response, teams, result):
    """只留今日名单的队。teams：API 队编号 -> 球队ID。返回存了几条。"""
    got, src, n = fetched(result), origin(result), 0
    for item in response or []:
        try:
            tid = int(item['team']['id'])
            if tid not in teams:
                continue
            p = item['player']
            db.execute('INSERT OR REPLACE INTO 伤停 VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
                       (str(day), int(item['fixture']['id']), (item.get('league') or {}).get('id'), tid,
                        item['team'].get('name'), teams[tid], p.get('id'), p['name'], p.get('type'),
                        p.get('reason'), src, got))
            n += 1
        except (KeyError, TypeError, ValueError):
            continue
    return n


# 赔率表只留这三种玩法（D-032），按 /odds 响应里 bets[].id 筛；API-Football 的玩法编号各家公司通用，
# 名字只作对照、不参与筛选。别的玩法只留在原始响应里。
ODDS_BETS = {1: 'Match Winner', 4: 'Asian Handicap', 5: 'Goals Over/Under'}


def store_odds(db, response, result):
    got, src, n = fetched(result), origin(result), 0
    for item in response or []:
        fid = int(item['fixture']['id'])
        for bm in item.get('bookmakers') or []:
            for bet in bm.get('bets') or []:
                try:
                    if int(bet.get('id')) not in ODDS_BETS:
                        continue
                except (TypeError, ValueError):
                    continue
                for v in bet.get('values') or []:
                    db.execute('INSERT OR REPLACE INTO 赔率 VALUES (?,?,?,?,?,?,?,?,?,?)',
                               (fid, bm['id'], bm.get('name'), bet['id'], bet.get('name'), str(v.get('value')),
                                None if v.get('odd') is None else str(v['odd']), item.get('update'), src, got))
                    n += 1
    return n


def remaining(client):
    try:
        return client.daily_limit - client.used_today()
    except AttributeError:
        return None


def midday(day, client=None, local=None):
    """9.2 的接口部分：今天、明天的赛程对编号，伤停，今日名单逐场赔率。存 接口午.json。"""
    from 接口 import api_football as af
    folder = Path(local) / str(day) if local else local_day(day)
    out = dict(日期=str(day), 失败=[], 名单场数=0, 对上=0, 对不上=[], 伤停条数=0, 赔率场数=0, 赔率跳过=0)
    try:
        client = client or af.Client()
    except af.ApiError as exc:
        out['失败'].append(dict(步骤='全部', 原因=str(exc)))
        save(folder / '接口午.json', out)
        return out
    db = open_db() if local is None else open_db(Path(local) / '接口.db')
    run = Run(client, db)
    try:
        known = leagues()
        games = list_games(folder / '今日名单.json', set(known.values()))
        out['名单场数'] = len(games)
        fixtures = []
        for d in (day, day + DAY):
            r = run.call('9.2 编号', '/fixtures', {'date': str(d), 'timezone': TZ})
            if r:
                rows = fixture_rows(r['response'], known)
                fixtures += rows
                matched, _, _ = pair(rows, games, team_book(), check_score=False)
                record_pairs(db, matched, r)
        matched, missing, _ = pair(fixtures, games, team_book(), check_score=False)
        out['对上'] = len(matched)
        out['对不上'] = [dict(比赛=g['键'], 赛事=g['赛事'], 主队=g.get('主队'), 客队=g.get('客队'), 原因=g['原因'])
                       for g in missing]
        teams = {}
        for g, f in matched:
            teams[f['home_id']], teams[f['away_id']] = g['主队ID'], g['客队ID']
        for d in (day, day + DAY):
            r = run.call('9.2 伤停', '/injuries', {'date': str(d), 'timezone': TZ})
            if r:
                out['伤停条数'] += store_injuries(db, d, r['response'], teams, r)
        db.commit()
        left = remaining(client)
        for n, (g, f) in enumerate(matched):
            if left is not None and n >= left:
                out['赔率跳过'] = len(matched) - n
                out['失败'].append(dict(步骤='赔率', 原因='额度不够，跳过 %d 场' % out['赔率跳过']))
                break
            r = run.call('赔率', '/odds', {'fixture': f['id']})
            if r and store_odds(db, r['response'], r):
                out['赔率场数'] += 1
        db.commit()
    except Exception as exc:
        out['失败'].append(dict(步骤='9.2', 原因=type(exc).__name__ + ': ' + str(exc)[:300]))
    finally:
        db.close()
    out['失败'] += run.failures
    out['请求数'] = run.requests
    save(folder / '接口午.json', out)
    return out


# ---------- 9.3 伤停短表 ----------
def injury_table(team_id, day, path=API_DB):
    """两队的 API 伤停短表（球员、类型、原因），给 9.3 的上下文。"""
    if not Path(path).is_file():
        return []
    db = sqlite3.connect(str(path))
    try:
        rows = db.execute('SELECT DISTINCT 球员,类型,原因 FROM 伤停 WHERE 球队ID=? AND 查询日期 IN (?,?) '
                          'ORDER BY 球员', (team_id, str(day), str(day + DAY))).fetchall()
    except sqlite3.Error:
        return []
    finally:
        db.close()
    return [dict(球员=p, 类型=t, 原因=r) for p, t, r in rows]
