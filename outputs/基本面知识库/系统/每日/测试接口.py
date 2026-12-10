"""D-031 接口部分的离线测试。运行：PYTHONPATH=系统 python3 -m unittest 每日.测试接口

测试数据按 API-Football 的响应格式自己造，不联网、不读 key、不用真实响应。
"""
import csv
import io
import sqlite3
import unittest
from datetime import date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from 每日 import 接口 as J
from 每日.通用 import read
from 时间 import iso_time

SYSTEM = Path(__file__).resolve().parents[1]
KNOWN = {39: '英超', 40: '英冠'}


def fx(fid, league, when, home, away, score=None, state='FT', half=None):
    """造一条 /fixtures 的 response 元素。"""
    (hid, hname), (aid, aname) = home, away
    ft = dict(home=score[0], away=score[1]) if score else dict(home=None, away=None)
    ht = dict(home=half[0], away=half[1]) if half else dict(home=None, away=None)
    return dict(fixture=dict(id=fid, date=when, status=dict(short=state if score else 'NS')),
                league=dict(id=league), teams=dict(home=dict(id=hid, name=hname), away=dict(id=aid, name=aname)),
                goals=dict(home=None, away=None), score=dict(fulltime=ft, halftime=ht))


BOOK = {'1': dict(names={J.key('Arsenal')}, api=None), '2': dict(names={J.key('Man United'), J.key('Manchester United')}, api=None),
        '3': dict(names={J.key('Leeds')}, api=None), '4': dict(names={J.key('Hull')}, api=None)}


def game(k, league, kick, home, away, score=None):
    t = iso_time(kick)
    return dict(键=k, 赛事=league, 开球=t, 日期=str(t.date()), 主队ID=home, 客队ID=away, 比分=score)


class FakeClient:
    def __init__(self, answers):
        self.answers, self.stopped, self.calls = answers, None, []

    def request(self, endpoint, params):
        params = {k: str(v) for k, v in params.items()}  # 和真客户端一样
        self.calls.append((endpoint, params))
        body = self.answers[(endpoint, tuple(sorted(params.items())))]
        return dict(ok=not body.get('errors'), errors=body.get('errors') or [], response=body.get('response'),
                    端点=endpoint, 参数=params, 时间UTC='2026-12-10T01:00:00.000+00:00', 原始文件=None)


def kb(path):
    db = sqlite3.connect(path)
    db.executescript((SYSTEM / 'schema.sql').read_text())
    for lid, name in ((25, '英超'), (26, '英冠')):
        db.execute('INSERT INTO 赛事(leagueId,中文名,全称,档,代码依据,体彩来源,获取时间) VALUES (?,?,?,?,?,?,?)',
                   (lid, name, name, '一', 'x', 'x', 'x'))
    for t in '1234':
        db.execute('INSERT INTO 球队(球队ID) VALUES (?)', (t,))
    return db


def add_game(db, mid, lid, day, kick, home, away, sources):
    db.execute('INSERT INTO 比赛 VALUES (?,?,?,?,?,?,?,?,?,?)',
               (mid, lid, '2026-27', day, kick, home, away, None, sources[0][1], sources[0][3]))
    for site, full, state, ref in sources:
        sid = db.execute('INSERT INTO 来源(渠道,原始链接,获取时间,定位) VALUES (?,?,?,?)',
                         (site, 'x', 'x', mid + site)).lastrowid
        db.execute('INSERT INTO 比赛来源 VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
                   (mid, sid, site, day, kick, '2026-27', 'x', 'h', 'a', None, full, state))


class PairTest(unittest.TestCase):
    def test_key_folds_accents_and_punctuation(self):
        self.assertEqual(J.key('Atlético Madrid'), J.key('atletico-madrid'))
        self.assertEqual(J.key('Bodø/Glimt'), J.key('Bodo Glimt'))

    def test_fixture_rows_uses_fulltime_not_goals(self):
        item = fx(9, 39, '2026-12-09T20:00:00+08:00', (42, 'Arsenal'), (33, 'Manchester United'), (1, 1))
        item['goals'] = dict(home=2, away=1)  # 含加时，不用
        item['fixture']['status']['short'] = 'AET'
        rows = J.fixture_rows([item, fx(10, 999, '2026-12-09T20:00:00+08:00', (1, 'x'), (2, 'y'), (0, 0))], KNOWN)
        self.assertEqual([(9, (1, 1), '英超')], [(r['id'], r['score'], r['league']) for r in rows])

    def test_pair_window_names_and_uniqueness(self):
        f = J.fixture_rows([
            fx(1, 39, '2026-12-09T21:30:00+08:00', (42, 'Arsenal'), (33, 'Manchester United'), (2, 0)),
            fx(2, 40, '2026-12-09T20:00:00+08:00', (63, 'Leeds'), (64, 'Hull City'), (1, 0)),
        ], KNOWN)
        games = [game('a', '英超', '2026-12-09T20:00:00+08:00', '1', '2', (2, 0)),
                 game('b', '英冠', '2026-12-09T20:00:00+08:00', '3', '4', (1, 0))]
        matched, missing, differ = J.pair(f, games, BOOK)
        # Hull City 不在名字里，但 Leeds 对上、编号 64 没被占、比分一样，D-032 起也算对上
        self.assertEqual([('a', 1), ('b', 2)], [(g['键'], x['id']) for g, x in matched])
        self.assertEqual([], missing)
        far = [game('a', '英超', '2026-12-09T23:31:00+08:00', '1', '2')]
        self.assertEqual(1, len(J.pair(f, far, BOOK)[1]))  # 超过 2 小时

    def test_pair_ambiguous_and_score(self):
        f = J.fixture_rows([
            fx(1, 39, '2026-12-09T20:00:00+08:00', (42, 'Arsenal'), (33, 'Man United'), (2, 0)),
            fx(2, 39, '2026-12-09T21:00:00+08:00', (42, 'Arsenal'), (33, 'Man United'), (2, 0)),
        ], KNOWN)
        g = [game('a', '英超', '2026-12-09T20:30:00+08:00', '1', '2', (2, 0))]
        self.assertEqual('API 同场不唯一', J.pair(f, g, BOOK)[1][0]['原因'])
        g = [game('a', '英超', '2026-12-09T20:00:00+08:00', '1', '2', (1, 0))]
        self.assertEqual(1, len(J.pair(f[:1], g, BOOK)[2]))
        self.assertEqual(1, len(J.pair(f[:1], g, BOOK, check_score=False)[0]))

    def test_confirmed_id_beats_name(self):
        book = dict(BOOK, **{'1': dict(names={J.key('Arsenal')}, api=42)})
        f = J.fixture_rows([fx(1, 39, '2026-12-09T20:00:00+08:00', (99, 'Arsenal'), (33, 'Man United'), (0, 0))], KNOWN)
        g = [game('a', '英超', '2026-12-09T20:00:00+08:00', '1', '2')]
        self.assertEqual([], J.pair(f, g, book)[0])
        # 编号 42 已确认给 1 号队，名字对得上别的队也不算
        book['3'] = dict(names={J.key('Gunners')}, api=None)
        f = J.fixture_rows([fx(1, 40, '2026-12-09T20:00:00+08:00', (42, 'Gunners'), (64, 'Hull'), (0, 0))], KNOWN)
        self.assertEqual([], J.pair(f, [game('b', '英冠', '2026-12-09T20:00:00+08:00', '3', '4')], book)[0])


class LooserPairTest(unittest.TestCase):
    """D-032：试跑里没配上的真名字。"""
    LEAGUES = {2: '欧冠', 3: '欧罗巴', 848: '欧协联', 40: '英冠'}
    BOOK = {t: dict(names=J.name_keys(n), api=None) for t, n in (
        ('aek', ['AEK Athens']), ('gal', ['Galatasaray']), ('nap', ['Napoli']), ('bru', ['Club Brugge']),
        ('bay', ['Bayern Munich']), ('sla', ['Slavia Prague']), ('rom', ['Roma']),
        ('spo', ['Sporting Lisbon', 'Sp Lisbon']), ('vil', ['Villarreal']), ('sab', ['Sabah']),
        ('mil', ['Millwall']), ('she', ['Sheffield United']))}

    def test_club_key(self):
        for a, b in (('AEK Athens FC', 'AEK Athens'), ('Club Brugge KV', 'Club Brugge'), ('AS Roma', 'Roma'),
                     ('Sabah FA', 'Sabah'), ('Sheffield Utd', 'Sheffield United'), ('Sporting CP', 'Sporting')):
            self.assertEqual(J.club_key(a), J.club_key(b), a)
        self.assertNotEqual(J.club_key('Bayern München'), J.club_key('Bayern Munich'))
        self.assertEqual('ac', J.club_key('AC'))  # 去完不剩就按原名

    def test_trial_names(self):
        rows = [
            (101, 2, (1001, 'AEK Athens FC'), (1002, 'Galatasaray'), (2, 2), ('aek', 'gal')),
            (102, 2, (1003, 'Napoli'), (1004, 'Club Brugge KV'), (1, 0), ('nap', 'bru')),
            (103, 2, (1005, 'Bayern München'), (1006, 'Slavia Praha'), (3, 0), ('bay', 'sla')),
            (104, 3, (1007, 'AS Roma'), (1008, 'Sporting CP'), (1, 1), ('rom', 'spo')),
            (105, 848, (1009, 'Villarreal'), (1010, 'Sabah FA'), (4, 1), ('vil', 'sab')),
            (106, 40, (1011, 'Millwall'), (1012, 'Sheffield Utd'), (0, 2), ('mil', 'she')),
        ]
        f = J.fixture_rows([fx(i, lid, '2026-12-09T04:00:00+08:00', h, a, sc) for i, lid, h, a, sc, _ in rows],
                           self.LEAGUES)
        games = [game('g%d' % i, self.LEAGUES[lid], '2026-12-09T04:00:00+08:00', t[0], t[1], sc)
                 for i, lid, _, _, sc, t in rows]
        matched, missing, differ = J.pair(f, games, self.BOOK)
        self.assertEqual(['g101', 'g102', 'g104', 'g105', 'g106'], [g['键'] for g, _ in matched])
        self.assertEqual([('g103', 'API 没有同场')], [(g['键'], g['原因']) for g in missing])
        self.assertEqual([], differ)

    def test_one_side_needs_same_score_and_free_id(self):
        f = J.fixture_rows([fx(201, 40, '2026-12-09T23:00:00+08:00', (1011, 'Millwall'), (1012, 'Sheffield Wed'),
                               (1, 0))], self.LEAGUES)
        g = [game('x', '英冠', '2026-12-09T23:00:00+08:00', 'mil', 'she', (2, 1))]
        matched, missing, _ = J.pair(f, g, self.BOOK, check_score=False)
        self.assertEqual([], matched)
        self.assertEqual('一边对上，比分不同（API 1:0）', missing[0]['原因'])
        # 没比分的（名单）不比比分；另一边的编号被别的已确认球队占着就不配
        g = [game('y', '英冠', '2026-12-09T23:00:00+08:00', 'mil', 'she')]
        self.assertEqual(1, len(J.pair(f, g, self.BOOK)[0]))
        book = dict(self.BOOK, other=dict(names=set(), api=1012))
        self.assertEqual([], J.pair(f, g, book)[0])
        # 这队自己已确认了别的编号，也不配
        book = dict(self.BOOK, she=dict(names=J.name_keys(['Sheffield United']), api=77))
        self.assertEqual([], J.pair(f, g, book)[0])

    def test_two_names_beat_one_side(self):
        f = J.fixture_rows([
            fx(301, 40, '2026-12-09T23:00:00+08:00', (1011, 'Millwall'), (1012, 'Sheffield Utd')),
            fx(302, 40, '2026-12-09T23:30:00+08:00', (1011, 'Millwall'), (1099, 'Someone')),
        ], self.LEAGUES)
        g = [game('z', '英冠', '2026-12-09T23:00:00+08:00', 'mil', 'she')]
        self.assertEqual([301], [x['id'] for _, x in J.pair(f, g, self.BOOK)[0]])


class StoreTest(unittest.TestCase):
    def test_team_status_needs_two_games(self):
        with TemporaryDirectory() as tmp:
            db = J.open_db(Path(tmp) / 'a.db')
            J.open_db(Path(tmp) / 'a.db').close()  # IF NOT EXISTS，重开不坏
            rows = [('1', 42, 'Arsenal', 1), ('1', 42, 'Arsenal', 2), ('2', 33, 'Man Utd', 1),
                    ('3', 63, 'Leeds', 1), ('3', 70, 'Leeds U', 2), ('4', 80, 'Hull', 3), ('9', 80, 'Hull', 4)]
            db.executemany('INSERT INTO 球队配对 VALUES (?,?,?,?,"t","t")', rows)
            s = J.team_status(db)
            self.assertEqual(('Arsenal', '42', '确认'), s['1'])
            self.assertEqual(('Man Utd', '33', '待核（1 场）'), s['2'])
            self.assertEqual('冲突', s['3'][2])
            self.assertEqual('冲突', s['4'][2])

    def test_write_roster_keeps_format_and_flags_conflicts(self):
        head = '体彩teamId,中文全名,简称,球探名字,球探别名,football-data名字,football-data别名,Sportsmole名字,API-Football名字,API-Football编号,API-Football状态\n'
        body = ('1,阿森纳,阿森纳,阿森纳,,Arsenal,,Arsenal,,,等 key\n'
                '2,曼联,曼联,曼联,,Man United,,Manchester United,Man Utd,33,确认\n'
                '3,利兹,利兹,利兹,,Leeds,,Leeds United,,,等 key\n')
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'r.csv'
            path.write_text(head + body)
            status = {'1': ('Arsenal', '42', '确认'), '2': ('Man Utd', '34', '确认'), '3': ('Arsenal', '63', '待核（1 场）')}
            changed, conflicts = J.write_roster(status, path)
            rows = list(csv.DictReader(io.StringIO(path.read_text())))
            self.assertEqual(['Arsenal', '42', '确认'], [rows[0][k] for k in ('API-Football名字', 'API-Football编号', 'API-Football状态')])
            self.assertEqual('33', rows[1]['API-Football编号'])  # 已确认的不改
            self.assertEqual('冲突', rows[2]['API-Football状态'])  # 名字和别队重名
            self.assertEqual({'2', '3'}, {c['球队ID'] for c in conflicts})
            self.assertTrue(path.read_text().startswith(head))
            self.assertNotIn('\r\n', path.read_text())


class MorningTest(unittest.TestCase):
    def test_results_three_way_two_way_and_upgrade(self):
        with TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            db = kb(tmp / '知识库.db')
            k = '2026-12-09T20:00:00+08:00'
            add_game(db, 'M1', 25, '2026-12-09', k, '1', '2', [(J.TC, '2:0', '完', 1001), (J.QT, '2:0', '完', None)])
            add_game(db, 'M2', 26, '2026-12-09', k, '3', '4', [(J.QT, '1:1', J.PROVISIONAL, None)])
            add_game(db, 'M3', 26, '2026-12-09', '2026-12-09T22:00:00+08:00', '4', '3', [(J.QT, '0:1', J.PROVISIONAL, None)])
            db.commit()
            db.close()
            resp = [fx(11, 39, k, (42, 'Arsenal'), (33, 'Manchester United'), (2, 0)),
                    fx(12, 40, k, (63, 'Leeds'), (64, 'Hull'), (1, 1), half=(0, 1)),
                    fx(13, 40, '2026-12-09T22:00:00+08:00', (64, 'Hull'), (63, 'Leeds'), (0, 2)),
                    fx(14, 40, k, (65, 'Nobody'), (66, 'Else'), (3, 3))]
            client = FakeClient({('/fixtures', (('date', '2026-12-09'), ('timezone', J.TZ))): dict(response=resp)})
            run = J.Run(client, J.open_db(tmp / '接口.db'))
            orig = J.team_book
            J.team_book = lambda: BOOK
            try:
                out, items, _ = J.results_step(run, date(2026, 12, 9), tmp / '知识库.db', KNOWN)
                again, _, _ = J.results_step(run, date(2026, 12, 9), tmp / '知识库.db', KNOWN)
            finally:
                J.team_book = orig
            self.assertEqual((1, 1, 1, 2), (out['三家一致'], out['两家一致'], out['升级'], out['对上']))
            self.assertEqual(['M3'], [d['比赛ID'] for d in out['不一致']])
            self.assertEqual(0, again['升级'])  # 再跑不重复并
            db = sqlite3.connect(tmp / '知识库.db')
            self.assertEqual([('M2', '完')], db.execute(
                "SELECT 比赛ID,状态 FROM 比赛来源 WHERE 渠道=? AND 比赛ID='M2'", (J.QT,)).fetchall())
            self.assertEqual([('M3', J.PROVISIONAL)], db.execute(
                "SELECT 比赛ID,状态 FROM 比赛来源 WHERE 渠道=? AND 比赛ID='M3'", (J.QT,)).fetchall())
            self.assertEqual(2, db.execute('SELECT COUNT(*) FROM 比赛来源 WHERE 渠道=?', (J.API,)).fetchone()[0])
            self.assertEqual(('0:1',), db.execute("SELECT 半场比分 FROM 比赛来源 WHERE 比赛ID='M2' AND 渠道=?", (J.API,)).fetchone())
            # 重建：接口赛果.json 再并一次，结果一样
            db.close()
            db = kb(tmp / '新.db')
            add_game(db, 'M2', 26, '2026-12-09', k, '3', '4', [(J.QT, '1:1', J.PROVISIONAL, None)])
            (tmp / '每日/2026-12-10').mkdir(parents=True)
            (tmp / '每日/2026-12-10/接口赛果.json').write_text(__import__('json').dumps(dict(入库=items)))
            J.load_api_results(db, tmp / '每日')
            self.assertEqual(('完',), db.execute("SELECT 状态 FROM 比赛来源 WHERE 渠道=?", (J.QT,)).fetchone())
            pairs = run.db.execute('SELECT 球队ID,API队编号 FROM 球队配对 ORDER BY 1').fetchall()
            self.assertEqual([('1', 42), ('2', 33), ('3', 63), ('4', 64)], pairs)

    def test_failure_is_recorded_not_raised(self):
        with TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            kb(tmp / '知识库.db').close()
            client = FakeClient({('/fixtures', (('date', '2026-12-09'), ('timezone', J.TZ))):
                                 dict(errors={'plan': 'Free plans do not have access to this date'})})
            out = J.morning(date(2026, 12, 10), date(2026, 12, 9), client, tmp / '知识库.db', tmp)
            self.assertEqual(1, out['请求数'])
            self.assertEqual('9.1 赛果', out['失败'][0]['步骤'])
            self.assertTrue(read(tmp / '2026-12-10/接口早.json')['失败'])

    def test_budget_skips_and_records(self):
        run = J.Run(FakeClient({}), None, budget=0)
        self.assertIsNone(run.call('赔率', '/odds', {'fixture': 1}))
        self.assertIn('跳过', run.failures[0]['原因'])


def detail(fid, home=(42, 'Arsenal'), away=(33, 'Manchester United')):
    """造一条 /fixtures?id= 的 response 元素：首发、替补、换人事件、统计、球员。"""
    item = fx(fid, 39, '2026-12-09T20:00:00+08:00', home, away, (1, 0))
    def team(t, prefix):
        start = [dict(player=dict(id=i, name='%s. Start%d' % (prefix, i), number=i, pos='M')) for i in range(1, 12)]
        bench = [dict(player=dict(id=100 + i, name='%s. Bench%d' % (prefix, i), number=20 + i, pos='F')) for i in range(1, 4)]
        return dict(team=dict(id=t[0], name=t[1]), startXI=start, substitutes=bench)
    item['lineups'] = [team(home, 'A'), team(away, 'B')]
    item['lineups'][0]['startXI'][0]['player']['name'] = 'B. Saka'
    item['lineups'][0]['substitutes'][0]['player']['name'] = 'G. Jesus'
    item['events'] = [dict(time=dict(elapsed=60, extra=None), team=dict(id=42, name='Arsenal'),
                           player=dict(id=1, name='B. Saka'), assist=dict(id=101, name='G. Jesus'),
                           type='subst', detail='Substitution 1', comments=None)]
    item['statistics'] = [dict(team=dict(id=42, name='Arsenal'), statistics=[dict(type='expected_goals', value='1.20')])]
    item['players'] = [dict(team=dict(id=33, name='Manchester United'), players=[
        dict(player=dict(id=102, name='B. Bench2'), statistics=[dict(games=dict(minutes=5, substitute=True))])])]
    return item


class LineupTest(unittest.TestCase):
    def actual(self, tmp):
        db = J.open_db(Path(tmp) / '接口.db')
        J.store_fixture(db, detail(77), dict(时间UTC='2026-12-10T01:00:00+00:00', 端点='/fixtures'))
        J.store_fixture(db, detail(77), dict(时间UTC='2026-12-10T01:00:00+00:00', 端点='/fixtures'))  # 重跑不重复
        db.execute("INSERT INTO 比赛对照(API比赛编号,赛事,API联赛编号,主队API编号,客队API编号,体彩matchId,来源,获取时间) "
                   "VALUES (77,'英超',39,42,33,'5001','t','2026-12-10T09:00:00+08:00')")
        db.commit()
        self.assertEqual(1, db.execute("SELECT COUNT(*) FROM 事件 WHERE 类型='subst'").fetchone()[0])
        self.assertEqual(('1.20',), db.execute("SELECT 数值 FROM 比赛统计 WHERE 项目='expected_goals'").fetchone())
        db.close()
        return J.api_actual(dict(比赛='5001'), Path(tmp) / '接口.db')

    def test_lineup_and_subs(self):
        with TemporaryDirectory() as tmp:
            meta, actual = self.actual(tmp)
            self.assertEqual('https://v3.football.api-sports.io/fixtures?id=77', meta['url'])
            self.assertEqual(11, len(actual['主']['首发']))
            self.assertEqual(['G. Jesus'], actual['主']['替补登场'])  # 换人事件
            self.assertEqual(['B. Bench2'], actual['客']['替补登场'])  # 球员统计有分钟
            self.assertTrue(actual['主']['完整'])
            self.assertEqual((None, None), J.api_actual(dict(比赛='9999'), Path(tmp) / '接口.db'))

    def test_score_by_surname(self):
        with TemporaryDirectory() as tmp:
            _, actual = self.actual(tmp)
            home = actual['主']
            self.assertEqual('错', J.score_api(['Bukayo Saka'], home)[0])  # 首发
            self.assertEqual('错', J.score_api(['Gabriel Jesus'], home)[0])  # 替补登场
            self.assertEqual('对', J.score_api(['A. Bench2'], home)[0])  # 替补没上
            self.assertEqual('对', J.score_api(['Martin Odegaard'], home)[0])  # 名单里没有
            self.assertEqual('未核', J.score_api(['Bob Sakamoto'], home)[0])  # 写法相近，拿不准
            mono = dict(home, 首发=home['首发'][1:] + ['Rodrygo'])
            self.assertEqual('错', J.score_api(['Rodrygo'], mono)[0])
            self.assertEqual('未核', J.score_api(['Rodrygo Goes'], mono)[0])  # 只有一个名字，拿不准
            self.assertEqual('未核', J.score_api(['Saka'], None)[0])
            twins = dict(home, 首发=home['首发'] + ['K. Saka'])
            self.assertEqual('未核', J.score_api(['Saka'], twins)[0])  # 同姓两人
            self.assertEqual('错', J.score_api(['Bukayo Saka'], twins)[0])  # 首字母分得开

    def test_lineups_step_pairs_from_date_response(self):
        with TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / 'list.json').write_text(__import__('json').dumps(dict(场次=[
                dict(比赛='5001', 赛事='英超', 开球='2026-12-09T20:00:00+08:00', 主队ID='1', 客队ID='2'),
                dict(比赛='5002', 赛事='英超', 开球='2026-12-09T20:00:00+08:00', 主队ID='3', 客队ID='4')])))
            client = FakeClient({('/fixtures', (('id', '77'), ('timezone', J.TZ))): dict(response=[detail(77)])})
            run = J.Run(client, J.open_db(tmp / '接口.db'))
            fixtures = J.fixture_rows([detail(77)], KNOWN)
            orig = J.team_book
            J.team_book = lambda: BOOK
            try:
                out = J.lineups_step(run, date(2026, 12, 9), fixtures, tmp / 'list.json', KNOWN)
            finally:
                J.team_book = orig
            self.assertEqual((2, 1, 1, 1), (out['名单场数'], out['有编号'], out['有首发'], out['请求数']))
            self.assertEqual(['5002'], [m['比赛'] for m in out['对不上']])
            self.assertEqual(('5001',), run.db.execute('SELECT 体彩matchId FROM 比赛对照 WHERE API比赛编号=77').fetchone())


class FinishedOnlyTest(unittest.TestCase):
    def test_only_finished_and_today_date_once(self):
        """D-032：不到 150 分钟不请求；非 FT/AET/PEN 不存首发；今天开球没编号的补一次今天的赛程。"""
        import json
        from datetime import timedelta, timezone
        bj = timezone(timedelta(hours=8))
        with TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / 'list.json').write_text(json.dumps(dict(场次=[
                dict(比赛='a', 赛事='英超', 开球='2026-12-09T20:00:00+08:00', 主队ID='1', 客队ID='2', 主队='阿森纳', 客队='曼联'),
                dict(比赛='b', 赛事='英冠', 开球='2026-12-09T22:00:00+08:00', 主队ID='3', 客队ID='4', 主队='利兹', 客队='赫尔'),
                dict(比赛='c', 赛事='英超', 开球='2026-12-10T04:00:00+08:00', 主队ID='3', 客队ID='4', 主队='利兹', 客队='赫尔'),
                dict(比赛='d', 赛事='英超', 开球='2026-12-10T07:00:00+08:00', 主队ID='1', 客队ID='4', 主队='阿森纳', 客队='赫尔'),
            ])), encoding='utf-8')
            yesterday = J.fixture_rows([detail(71), fx(72, 40, '2026-12-09T22:00:00+08:00', (63, 'Leeds'), (64, 'Hull'))],
                                       KNOWN)
            postponed = detail(72, (63, 'Leeds'), (64, 'Hull'))
            postponed['fixture']['status']['short'] = 'PST'
            postponed['league']['id'] = 40
            today = fx(73, 39, '2026-12-10T04:00:00+08:00', (63, 'Leeds'), (64, 'Hull'), (0, 0))
            done_today = detail(73, (63, 'Leeds'), (64, 'Hull'))
            T = lambda **k: tuple(sorted((a, str(b)) for a, b in dict(k, timezone=J.TZ).items()))
            client = FakeClient({('/fixtures', T(id=71)): dict(response=[detail(71)]),
                                 ('/fixtures', T(id=72)): dict(response=[postponed]),
                                 ('/fixtures', T(date='2026-12-10')): dict(response=[today]),
                                 ('/fixtures', T(id=73)): dict(response=[done_today])})
            run = J.Run(client, J.open_db(tmp / '接口.db'))
            orig = J.team_book
            J.team_book = lambda: BOOK
            try:
                out = J.lineups_step(run, date(2026, 12, 9), yesterday, tmp / 'list.json', KNOWN,
                                     today=date(2026, 12, 10), clock=datetime(2026, 12, 10, 9, 0, tzinfo=bj))
            finally:
                J.team_book = orig
            self.assertEqual([('/fixtures', {'date': '2026-12-10', 'timezone': J.TZ})],
                             [c for c in client.calls if 'date' in c[1]])
            self.assertEqual(['71', '72', '73'], [c[1]['id'] for c in client.calls if 'id' in c[1]])
            self.assertEqual((4, 3, 2, 4, 1), (out['名单场数'], out['有编号'], out['有首发'], out['请求数'], out['补今天赛程']))
            self.assertEqual([('d', '阿森纳', '赫尔')], [(x['比赛'], x['主队'], x['客队']) for x in out['未完场']])
            self.assertEqual([('b', 'PST', '利兹')], [(x['比赛'], x['状态'], x['主队']) for x in out['未打完']])
            self.assertEqual(0, run.db.execute('SELECT COUNT(*) FROM 首发 WHERE API比赛编号=72').fetchone()[0])
            self.assertEqual(28, run.db.execute('SELECT COUNT(*) FROM 首发 WHERE API比赛编号=73').fetchone()[0])

    def test_no_today_request_when_nothing_needs_it(self):
        with TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / 'list.json').write_text(__import__('json').dumps(dict(场次=[
                dict(比赛='d', 赛事='英超', 开球='2026-12-10T08:00:00+08:00', 主队ID='1', 客队ID='4')])))
            client = FakeClient({})
            run = J.Run(client, J.open_db(tmp / '接口.db'))
            out = J.lineups_step(run, date(2026, 12, 9), [], tmp / 'list.json', KNOWN, today=date(2026, 12, 10),
                                 clock=datetime.fromisoformat('2026-12-10T09:00:00+08:00'))
            self.assertEqual([], client.calls)
            self.assertEqual((0, 0, 1), (out['请求数'], out['补今天赛程'], len(out['未完场'])))


class MiddayTest(unittest.TestCase):
    def test_ids_injuries_odds_and_quota_order(self):
        with TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / '2026-12-10').mkdir()
            (tmp / '2026-12-10/今日名单.json').write_text(__import__('json').dumps(dict(场次=[
                dict(比赛='6001', 赛事='英超', 开球='2026-12-10T20:00:00+08:00', 主队ID='1', 客队ID='2'),
                dict(比赛='6002', 赛事='英冠', 开球='2026-12-11T03:00:00+08:00', 主队ID='3', 客队ID='4')])))
            today = [fx(81, 39, '2026-12-10T20:00:00+08:00', (42, 'Arsenal'), (33, 'Man United'))]
            tomorrow = [fx(82, 40, '2026-12-11T03:00:00+08:00', (63, 'Leeds'), (64, 'Hull'))]
            inj = [dict(player=dict(id=5, name='B. Saka', type='Missing Fixture', reason='Knee Injury'),
                        team=dict(id=42, name='Arsenal'), fixture=dict(id=81), league=dict(id=39)),
                   dict(player=dict(id=6, name='X. Other', type='Questionable', reason='Illness'),
                        team=dict(id=999, name='Other'), fixture=dict(id=90), league=dict(id=39))]
            odds = [dict(fixture=dict(id=81), update='2026-12-10T03:00:00+00:00', bookmakers=[
                dict(id=4, name='Pinnacle', bets=[dict(id=1, name='Match Winner', values=[
                    dict(value='Home', odd='1.80'), dict(value='Draw', odd='3.60'), dict(value='Away', odd='4.50')])])])]
            P = lambda **k: tuple(sorted((a, str(b)) for a, b in k.items()))
            client = FakeClient({
                ('/fixtures', P(date='2026-12-10', timezone=J.TZ)): dict(response=today),
                ('/fixtures', P(date='2026-12-11', timezone=J.TZ)): dict(response=tomorrow),
                ('/injuries', P(date='2026-12-10', timezone=J.TZ)): dict(response=inj),
                ('/injuries', P(date='2026-12-11', timezone=J.TZ)): dict(response=[]),
                ('/odds', P(fixture=81)): dict(response=odds),
                ('/odds', P(fixture=82)): dict(response=[]),
            })
            client.daily_limit, client.used_today = 90, lambda: 89  # 只剩 1 次：赔率只跑 1 场
            orig = J.team_book
            J.team_book = lambda: BOOK
            try:
                out = J.midday(date(2026, 12, 10), client, tmp)
            finally:
                J.team_book = orig
            self.assertEqual((2, 2, 1, 1, 1), (out['名单场数'], out['对上'], out['伤停条数'], out['赔率场数'], out['赔率跳过']))
            self.assertEqual('赔率', out['失败'][0]['步骤'])
            self.assertEqual(5, out['请求数'])
            db = sqlite3.connect(tmp / '接口.db')
            self.assertEqual(3, db.execute('SELECT COUNT(*) FROM 赔率').fetchone()[0])
            self.assertEqual({('6001',), ('6002',)}, set(db.execute('SELECT 体彩matchId FROM 比赛对照')))
            db.close()
            short = J.injury_table('1', date(2026, 12, 10), tmp / '接口.db')
            self.assertEqual([dict(球员='B. Saka', 类型='Missing Fixture', 原因='Knee Injury')], short)
            self.assertEqual([], J.injury_table('2', date(2026, 12, 10), tmp / '接口.db'))


class OddsTest(unittest.TestCase):
    def test_only_three_bets(self):
        """D-032：只留胜平负(1)、亚盘(4)、大小球(5)，按玩法编号筛。"""
        bets = [dict(id=1, name='Match Winner', values=[dict(value='Home', odd='1.80')]),
                dict(id=4, name='Asian Handicap', values=[dict(value='Home -0.5', odd='1.95')]),
                dict(id=5, name='Goals Over/Under', values=[dict(value='Over 2.5', odd='2.00')]),
                dict(id=8, name='Both Teams Score', values=[dict(value='Yes', odd='1.70')]),
                dict(id=10, name='Exact Score', values=[dict(value='1:0', odd='7.00')]),
                dict(name='No Id', values=[dict(value='x', odd='1.01')])]
        odds = [dict(fixture=dict(id=81), update='2026-12-10T03:00:00+00:00',
                     bookmakers=[dict(id=8, name='Bet365', bets=bets)])]
        r = dict(时间UTC='2026-12-10T01:00:00Z', 端点='/odds', 原始文件=None)
        with TemporaryDirectory() as tmp:
            db = J.open_db(Path(tmp) / '接口.db')
            self.assertEqual(3, J.store_odds(db, odds, r))
            self.assertEqual([1, 4, 5], [x for (x,) in db.execute('SELECT DISTINCT 玩法编号 FROM 赔率 ORDER BY 1')])
            db.close()


class ConsistentReportTest(unittest.TestCase):
    """D-032 第 3 条：API 并完以后重算 早更新.json；对不上的写两队简称。"""

    def test_recount_after_api(self):
        import json
        from unittest.mock import patch
        from 每日 import 入库
        with TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            sqlite3.connect(tmp / '知识库.db').close()
            singles = [dict(球探场次='q1', 赛事='英冠'), dict(球探场次='q2', 赛事='英冠')]
            (tmp / '入库批次.json').write_text(json.dumps(dict(双源=[], 单源入库=[], 球探单源=singles)))
            early = dict(入库=3, 双源一致=1, 来源计数={'体彩加球探': 1, J.PROVISIONAL: 2}, 球探单源=singles, 其中新增=3)
            (tmp / '早更新.json').write_text(json.dumps(early, ensure_ascii=False))
            after = {'t1': ('M1', [J.TC, J.QT]), 'q1': ('M2', [J.QT, J.API]), 'q2': ('M3', [J.QT])}
            with patch.object(入库, 'stored_results', lambda db, games: after):
                out = 入库.recount(date(2026, 12, 10), tmp / '知识库.db', tmp)
            new = read(tmp / '早更新.json')
            self.assertTrue(out['改动'])
            self.assertEqual(2, new['双源一致'])
            self.assertEqual({'体彩加球探': 1, 'API加球探': 1, J.PROVISIONAL: 1}, new['来源计数'])
            self.assertEqual(['q2'], [r['球探场次'] for r in new['球探单源']])
            self.assertEqual(1, new['接口并入后重算']['原双源一致'])
            self.assertEqual(3, new['其中新增'])  # 别的字段不动
            self.assertIsNone(入库.recount(date(2026, 12, 10), tmp / '知识库.db', tmp / '没有'))

    def test_results_missing_have_short_names(self):
        with TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            db = kb(tmp / '知识库.db')
            db.execute('CREATE TABLE 球队资料 (球队ID TEXT, 简称 TEXT)')
            db.executemany('INSERT INTO 球队资料 VALUES (?,?)', [('1', '阿森纳'), ('3', '利兹')])
            add_game(db, 'M9', 25, '2026-12-09', '2026-12-09T20:00:00+08:00', '1', '3', [(J.QT, '1:0', J.PROVISIONAL, None)])
            db.commit()
            db.close()
            client = FakeClient({('/fixtures', (('date', '2026-12-09'), ('timezone', J.TZ))): dict(response=[])})
            run = J.Run(client, J.open_db(tmp / '接口.db'))
            orig = J.team_book
            J.team_book = lambda: BOOK
            try:
                out, _, _ = J.results_step(run, date(2026, 12, 9), tmp / '知识库.db', KNOWN)
            finally:
                J.team_book = orig
            self.assertEqual([('M9', '阿森纳', '利兹')], [(d['比赛ID'], d['主队'], d['客队']) for d in out['对不上']])
            from 每日.日报 import api_section
            text = '\n'.join(api_section(dict(请求数=1, 失败=[], **{'9.1': out}), None))
            self.assertIn('阿森纳－利兹', text)


class ReportTest(unittest.TestCase):
    def test_report_has_failures_and_no_odds(self):
        from 每日.日报 import api_section
        self.assertEqual([], api_section(None, None))
        text = '\n'.join(api_section(dict(请求数=1, 失败=[dict(步骤='9.1 赛果', 请求='/fixtures', 原因='到上限')]),
                                      dict(请求数=2, 名单场数=1, 对上=0, 伤停条数=0, 赔率场数=0, 赔率跳过=0,
                                           对不上=[dict(比赛='6001', 赛事='英超', 原因='API 没有同场')], 失败=[])))
        self.assertIn('共请求 3 次', text)
        self.assertIn('### 失败', text)
        self.assertIn('到上限', text)
        self.assertIn('6001', text)  # 名单里没写主客队时才退回编号
        text = '\n'.join(api_section(None, dict(请求数=1, 名单场数=1, 对上=0, 伤停条数=0, 赔率场数=0, 赔率跳过=0, 失败=[],
                                                对不上=[dict(比赛='6001', 赛事='英超', 主队='阿森纳', 客队='曼联', 原因='x')])))
        self.assertIn('英超 阿森纳－曼联（x）', text)
        text = '\n'.join(api_section(dict(请求数=1, 失败=[], **{'9.4': dict(
            名单场数=2, 有编号=1, 有首发=0, 补今天赛程=1, 对不上=[],
            未完场=[dict(比赛='a', 赛事='英超', 主队='阿森纳', 客队='曼联', 开球='2026-12-10T08:00+08:00')],
            未打完=[dict(比赛='b', 赛事='英冠', 主队='利兹', 客队='赫尔', 状态='PST')])}), None))
        self.assertIn('未完场：英超 阿森纳－曼联', text)
        self.assertIn('未打完：英冠 利兹－赫尔，状态 PST', text)


if __name__ == '__main__':
    unittest.main()
