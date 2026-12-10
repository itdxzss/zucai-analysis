"""阶段 5 里 API-Football 的部分（D-031）。只用标准库，Python 3.9 能跑。

- 配对：同赛事、北京时间开球相差不超过 2 小时、双方英文名对得上（football-data 名字和别名、
  Sportsmole 名字、已确认的 API 编号），比分已出的比分也要一样，两边都唯一才算。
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
        book[row['体彩teamId']] = dict(names={key(n) for n in names if n and key(n)}, api=api)
    for row in others:
        names = [row.get('football-data名字'), *row.get('football-data别名', '').split('；')]
        book.setdefault(row['本地编号'], dict(names={key(n) for n in names if n and key(n)}, api=None))
    return book


# ---------- 接口响应整理 ----------
def bj(iso):
    value = datetime.fromisoformat(iso.replace('Z', '+00:00'))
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
def side_ok(api_id, api_name, team, book, owners):
    info = book.get(team)
    if not info:
        return False
    if info['api'] is not None:
        return info['api'] == api_id
    if owners.get(api_id, team) != team:
        return False
    return key(api_name) in info['names']


def pair(fixtures, games, book, check_score=True):
    """fixtures 是 fixture_rows 的结果；games 是库里的比赛：键、赛事、开球（datetime 或 None）、日期、
    主队ID、客队ID、比分（元组或 None）。返回 (对上, 对不上的库内比赛, 比分不一致)。"""
    owners = {v['api']: t for t, v in book.items() if v['api'] is not None}

    def fits(f, g):
        if f['league'] != g['赛事']:
            return False
        if g.get('开球'):
            if abs(f['kick'] - g['开球']) > WINDOW:
                return False
        elif str(f['kick'].date()) != str(g['日期']):
            return False
        return (side_ok(f['home_id'], f['home'], g['主队ID'], book, owners) and
                side_ok(f['away_id'], f['away'], g['客队ID'], book, owners))

    by_game = {g['键']: [f for f in fixtures if fits(f, g)] for g in games}
    by_fixture = defaultdict(list)
    for g in games:
        for f in by_game[g['键']]:
            by_fixture[f['id']].append(g['键'])
    matched, missing, differ = [], [], []
    for g in games:
        found = by_game[g['键']]
        if len(found) != 1 or len(by_fixture[found[0]['id']]) != 1:
            missing.append(dict(g, 原因='API 没有同场' if not found else 'API 同场不唯一'))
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
                         (API, 'https://v3.football.api-sports.io/fixtures?id=%d' % item['API比赛编号'],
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
                          开球=datetime.fromisoformat(kick) if kick else None, 主队ID=home, 客队ID=away,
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
        return out, []
    fixtures = [f for f in fixture_rows(r['response'], known) if f['score']]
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
        out['对不上'] = [dict(比赛ID=g['库比赛ID'], 赛事=g['赛事'], 日期=g['日期'], 原因=g['原因']) for g in missing]
        out['升级'] = merge_api(kb, items)
    record_pairs(run.db, agreed, r)
    run.db.commit()
    return out, items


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
        res, items = results_step(run, result_day, kb_path or ROOT / '知识库.db')
        out['9.1'] = res
        save(folder / '接口赛果.json', dict(赛果日=str(result_day), 入库=items))
        changed, conflicts = write_roster(team_status(db)) if local is None else (0, [])
        out['对照表'] = dict(改动行=changed, 冲突=conflicts)
    except Exception as exc:  # 不拖累别的步骤
        out['失败'].append(dict(步骤='9.1 赛果', 原因=type(exc).__name__ + ': ' + str(exc)[:300]))
    finally:
        db.close()
    out['失败'] += run.failures
    out['请求数'] = run.requests
    save(folder / '接口早.json', out)
    return out
