"""API-Football 模块和 0.6 实测程序的离线测试，不联网，用假的 HTTP 响应和假时钟。

运行（在 outputs/基本面知识库/系统 下）：
    /usr/bin/python3 -m unittest 接口.测试 -v
"""
import csv
import importlib.util
import json
import unittest
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import URLError

from 接口 import api_football as af

KEY = 'f' * 8 + '0123456789abcdef' + 'e' * 8   # 假 key，32 位十六进制，和真的同形
T0 = datetime(2026, 12, 10, 3, 0, 0, tzinfo=timezone.utc).timestamp()


class FakeClock:
    def __init__(self, t=T0):
        self.t = t
        self.sleeps = []

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.sleeps.append(s)
        self.t += s


def body(response=None, errors=None, results=None):
    response = [] if response is None else response
    return {'get': 'x', 'parameters': {}, 'errors': [] if errors is None else errors,
            'results': len(response) if results is None else results,
            'paging': {'current': 1, 'total': 1}, 'response': response}


class FakeHTTP:
    """按 (端点, 参数) 回假响应；没登记的回空 response。记下每次调用的时间和请求头。"""

    def __init__(self, clock, routes=None, default=None, cost=0.5, remaining=None):
        self.clock = clock
        self.routes = routes or {}
        self.default = default
        self.cost = cost
        self.calls = []
        self.remaining = remaining

    def __call__(self, url, headers, timeout):
        self.calls.append((self.clock(), url, dict(headers)))
        self.clock.t += self.cost
        path = url[len(af.BASE):]
        endpoint, _, query = path.partition('?')
        item = self.routes.get((endpoint, query), self.routes.get(endpoint, self.default))
        if callable(item):
            item = item(endpoint, query)
        if item is None:
            item = body()
        if isinstance(item, Exception):
            raise item
        status, payload = item if isinstance(item, tuple) else (200, item)
        head = {'X-RateLimit-Limit': '10', 'X-RateLimit-Remaining': '9'}
        if self.remaining is not None:
            head.update({'x-ratelimit-requests-limit': '100', 'x-ratelimit-requests-remaining': str(self.remaining)})
        raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        return status, head, raw


def make(tmp, routes=None, **kw):
    clock = FakeClock()
    http = FakeHTTP(clock, routes, remaining=kw.pop('remaining', None))
    logs = []
    c = af.Client(key=KEY, local=Path(tmp) / '本机', transport=http, clock=clock, sleep=clock.sleep,
                  log=logs.append, **kw)
    return c, http, clock, logs


def usage_rows(tmp):
    with (Path(tmp) / '本机/用量.csv').open(newline='', encoding='utf-8') as f:
        return list(csv.DictReader(f))


def all_text(folder):
    return '\n'.join(p.read_text(errors='replace') for p in Path(folder).rglob('*') if p.is_file())


STATUS = {'get': 'status', 'parameters': [], 'errors': [], 'results': 1, 'paging': {'current': 1, 'total': 1},
          'response': {'account': {'firstname': '某', 'lastname': '人', 'email': 'someone@example.com'},
                       'subscription': {'plan': 'Free', 'end': '2027-12-10T00:00:00+00:00', 'active': True},
                       'requests': {'current': 3, 'limit_day': 100}}}


class ClientTest(unittest.TestCase):
    def test_key_redacted_everywhere(self):
        self.assertEqual('a *** b', af.redact('a %s b' % KEY, KEY))
        with TemporaryDirectory() as tmp:
            routes = {'/teams': (200, body([{'echo': KEY}]))}
            c, http, _, logs = make(tmp, routes)
            r = c.request('/teams', {'id': 33})
            self.assertEqual(KEY, http.calls[0][2]['x-apisports-key'])
            self.assertNotIn(KEY, http.calls[0][1])           # key 只在请求头里，不在地址里
            self.assertNotIn(KEY, all_text(tmp))               # 原始响应、用量表都没有 key
            self.assertTrue(r['ok'])
            # 网络错误信息里带了 key，也要打码，而且不挂在异常链上
            http.routes['/teams'] = URLError('connect failed for key=%s' % KEY)
            with self.assertRaises(af.Stopped) as ctx:
                c.request('/teams', {'id': 34})
            self.assertNotIn(KEY, str(ctx.exception))
            self.assertIn('***', str(ctx.exception))
            self.assertIsNone(ctx.exception.__cause__)
            self.assertTrue(ctx.exception.__suppress_context__ or ctx.exception.__context__ is None)
            self.assertNotIn(KEY, all_text(tmp))
            self.assertFalse(any(KEY in line for line in logs))

    def test_read_key_never_echoes_key(self):
        with TemporaryDirectory() as tmp:
            p = Path(tmp) / 'keys.json'
            p.write_text(json.dumps({'api_football': ' %s\n' % KEY, 'other': 'x'}))
            self.assertEqual(KEY, af.read_key(p))
            p.write_text(json.dumps({'other': KEY}))
            with self.assertRaises(af.ApiError) as ctx:
                af.read_key(p)
            self.assertNotIn(KEY, str(ctx.exception))
            p.write_text('{"api_football": "%s"' % KEY)    # 坏 JSON
            with self.assertRaises(af.ApiError) as ctx:
                af.read_key(p)
            self.assertNotIn(KEY, str(ctx.exception))
            self.assertIsNone(ctx.exception.__context__ if not ctx.exception.__suppress_context__ else None)

    def test_status_account_removed(self):
        with TemporaryDirectory() as tmp:
            c, _, _, _ = make(tmp, {'/status': json.loads(json.dumps(STATUS))})
            r = c.request('/status')
            self.assertNotIn('account', r['response'])
            self.assertEqual('Free', r['response']['subscription']['plan'])
            text = all_text(tmp)
            self.assertNotIn('someone@example.com', text)
            self.assertNotIn('firstname', text)
            self.assertEqual({'response': [{'x': 1}]}, af.strip_account({'response': [{'x': 1, 'account': {}}]}))
            self.assertIsNone(af.strip_account(None))

    def test_daily_limit_stops_at_90(self):
        with TemporaryDirectory() as tmp:
            c, http, _, _ = make(tmp, interval=0)
            for i in range(89):
                c.request('/teams', {'id': i})
            c.request('/status')                               # /status 不计额度
            self.assertEqual(89, c.used_today())
            c.request('/teams', {'id': 89})
            self.assertEqual(90, c.used_today())
            n = len(http.calls)
            with self.assertRaises(af.QuotaReached):
                c.request('/teams', {'id': 90})
            self.assertEqual(n, len(http.calls))               # 到上限后没再发出去
            # 换一个新客户端（另一个进程）也认用量表
            c2, http2, _, _ = make(tmp, interval=0)
            with self.assertRaises(af.QuotaReached):
                c2.request('/teams', {'id': 91})
            self.assertEqual([], http2.calls)

    def test_limit_is_configurable_and_counts_by_utc_day(self):
        with TemporaryDirectory() as tmp:
            c, http, clock, _ = make(tmp, interval=0, daily_limit=2)
            c.request('/teams', {'id': 1})
            c.request('/teams', {'id': 2})
            with self.assertRaises(af.QuotaReached):
                c.request('/teams', {'id': 3})
            c2, http2, clock2, _ = make(tmp, interval=0, daily_limit=2)
            clock2.t = T0 + 86400                              # 下一个 UTC 日，重新计
            c2.request('/teams', {'id': 4})
            self.assertEqual(1, len(http2.calls))

    def test_server_reported_usage_counts(self):
        with TemporaryDirectory() as tmp:
            c, http, _, _ = make(tmp, interval=0, remaining=10)   # 服务器说已用 90
            c.request('/teams', {'id': 1})
            self.assertEqual(90, c.used_today())
            with self.assertRaises(af.QuotaReached):
                c.request('/teams', {'id': 2})
            self.assertEqual(1, len(http.calls))
            rows = usage_rows(tmp)
            self.assertEqual('10', rows[0]['当日剩余'])
            self.assertEqual('9', rows[0]['分钟剩余'])

    def test_seven_second_gap_with_fake_clock(self):
        with TemporaryDirectory() as tmp:
            c, http, clock, _ = make(tmp)
            for i in range(4):
                c.request('/teams', {'id': i})
            starts = [t for t, _, _ in http.calls]
            for a, b in zip(starts, starts[1:]):
                self.assertGreaterEqual(b - a, 7.0)
            self.assertEqual(3, len(clock.sleeps))
            # 新进程接着发，也要等够 7 秒（从用量表最后一行算）
            clock2 = FakeClock(clock.t + 1)
            http2 = FakeHTTP(clock2)
            c2 = af.Client(key=KEY, local=Path(tmp) / '本机', transport=http2, clock=clock2,
                           sleep=clock2.sleep, log=lambda s: None)
            c2.request('/teams', {'id': 9})
            self.assertGreaterEqual(http2.calls[0][0] - starts[-1], 7.0)
            # 已经隔了很久的，不用等
            clock3 = FakeClock(clock2.t + 100)
            c3 = af.Client(key=KEY, local=Path(tmp) / '本机', transport=FakeHTTP(clock3), clock=clock3,
                           sleep=clock3.sleep, log=lambda s: None)
            c3.request('/teams', {'id': 10})
            self.assertEqual([], clock3.sleeps)

    def test_errors_both_shapes(self):
        self.assertFalse(af.errors_present([]))
        self.assertFalse(af.errors_present({}))
        self.assertFalse(af.errors_present(None))
        self.assertTrue(af.errors_present(['bad']))
        self.assertTrue(af.errors_present({'plan': 'x'}))
        plan = {'plan': 'Free plans do not have access to this season, try from 2022 to 2024.'}
        routes = {('/standings', 'league=39&season=2026'): body(errors=plan),
                  ('/standings', 'league=39&season=2025'): body(errors=['Something went wrong']),
                  ('/standings', 'league=39&season=2024'): body([{'league': {}}])}
        with TemporaryDirectory() as tmp:
            c, _, _, _ = make(tmp, routes, interval=0)
            r = c.request('/standings', {'league': 39, 'season': 2026})
            self.assertFalse(r['ok'])
            self.assertEqual(plan, r['errors'])                # 原文留下
            r = c.request('/standings', {'league': 39, 'season': 2025})
            self.assertFalse(r['ok'])
            self.assertEqual(['Something went wrong'], r['errors'])
            with self.assertRaises(af.Failed) as ctx:
                c.get('/standings', {'league': 39, 'season': 2026})
            self.assertEqual(plan, ctx.exception.result['errors'])
            self.assertTrue(c.get('/standings', {'league': 39, 'season': 2024})['ok'])
            self.assertIsNone(c.stopped)                       # 普通 errors 不停
            rows = usage_rows(tmp)
            self.assertIn('Free plans', rows[0]['errors摘要'])
            self.assertIn('Something went wrong', rows[1]['errors摘要'])

    def test_429_stops_without_retry(self):
        with TemporaryDirectory() as tmp:
            c, http, _, _ = make(tmp, {'/teams': (429, body(errors={'rateLimit': 'Too many requests'}))})
            with self.assertRaises(af.Stopped):
                c.request('/teams', {'id': 1})
            self.assertEqual(1, len(http.calls))
            with self.assertRaises(af.Stopped):
                c.request('/leagues')                          # 停下后什么都不再发
            self.assertEqual(1, len(http.calls))

    def test_5xx_and_rate_limit_in_errors_stop(self):
        for item in [(500, b'<html>oops</html>'), (503, body()), (200, body(errors={'rateLimit': 'Too many'})),
                     (200, body(errors={'requests': 'You have reached the request limit for the day'})),
                     (200, body(errors={'token': 'Error/Missing application key.'}))]:
            with TemporaryDirectory() as tmp:
                c, http, _, _ = make(tmp, {'/teams': item})
                with self.assertRaises(af.Stopped):
                    c.request('/teams', {'id': 1})
                with self.assertRaises(af.Stopped):
                    c.request('/teams', {'id': 2})
                self.assertEqual(1, len(http.calls))

    def test_raw_saved_under_utc_day(self):
        with TemporaryDirectory() as tmp:
            c, _, _, _ = make(tmp, {'/teams': body([{'team': {'id': 33}}])})
            r = c.request('/teams', {'id': 33})
            p = Path(r['原始文件'])
            self.assertEqual('2026-12-10', p.parent.name)
            self.assertEqual(Path(tmp) / '本机/原始/2026-12-10', p.parent)
            saved = json.loads(p.read_text())
            self.assertEqual({'id': '33'}, saved['参数'])
            self.assertEqual(33, saved['响应']['response'][0]['team']['id'])


# ---------------- 实测0.6.py ----------------
def load_runner():
    path = Path(__file__).resolve().parent / '实测0.6.py'
    spec = importlib.util.spec_from_file_location('实测06', path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


R = load_runner()
PLAN_ERR = {'plan': 'Free plans do not have access to this season, try from 2022 to 2024.'}


def league(i, name, country, typ='League', current=2026, years=(2022, 2023, 2024, 2025, 2026)):
    cov = {'fixtures': {'events': True, 'lineups': True, 'statistics_fixtures': True, 'statistics_players': True},
           'standings': True, 'players': True, 'injuries': i != 89, 'odds': True}
    return {'league': {'id': i, 'name': name, 'type': typ}, 'country': {'name': country},
            'seasons': [{'year': y, 'start': '%d-08-01' % y, 'end': '%d-05-30' % (y + 1), 'current': y == current,
                         'coverage': cov} for y in years]}


LEAGUES = [league(39, 'Premier League', 'England'), league(140, 'La Liga', 'Spain'),
           league(135, 'Serie A', 'Italy'), league(78, 'Bundesliga', 'Germany'), league(61, 'Ligue 1', 'France'),
           league(2, 'UEFA Champions League', 'World', 'Cup'), league(3, 'UEFA Europa League', 'World', 'Cup'),
           league(848, 'UEFA Europa Conference League', 'World', 'Cup'), league(40, 'Championship', 'England'),
           league(88, 'Eredivisie', 'Netherlands'), league(94, 'Primeira Liga', 'Portugal'),
           league(307, 'Pro League', 'Saudi-Arabia'), league(79, '2. Bundesliga', 'Germany'),
           league(62, 'Ligue 2', 'France'), league(89, 'Eerste Divisie', 'Netherlands'),
           league(113, 'Allsvenskan', 'Sweden'), league(103, 'Eliteserien', 'Norway'),
           league(98, 'J1 League', 'Japan'), league(292, 'K League 1', 'South-Korea'),
           league(188, 'A-League', 'Australia'), league(253, 'Major League Soccer', 'USA'),
           league(71, 'Serie A', 'Brazil'),
           # 干扰项：同名不同国、同国的杯赛、芬超故意不给（应列进"对不上"）
           league(218, 'Bundesliga', 'Austria'), league(45, 'FA Cup', 'England', 'Cup'),
           league(244, 'Ykkonen', 'Finland')]


def fixture(i, league_id, ts, short='FT'):
    return {'fixture': {'id': i, 'date': 'x', 'timestamp': ts, 'status': {'short': short}},
            'league': {'id': league_id}, 'teams': {'home': {'id': league_id * 10, 'name': 'H%d' % league_id},
                                                    'away': {'id': league_id * 10 + 1, 'name': 'A'}},
            'goals': {'home': 1, 'away': 0}}


def route(endpoint, query):
    q = dict(x.split('=', 1) for x in query.split('&')) if query else {}
    if endpoint == '/status':
        return json.loads(json.dumps(STATUS))
    if endpoint == '/leagues':
        return body(LEAGUES)
    if endpoint == '/standings':
        if q['season'] in ('2025', '2026'):
            return body(errors=PLAN_ERR)
        return body([{'league': {'standings': [[{'rank': n} for n in range(20)]]}}])
    if endpoint == '/fixtures' and 'date' in q:
        return body(errors=PLAN_ERR)
    if endpoint == '/fixtures' and 'ids' in q:
        rows = []
        for i in q['ids'].split('-'):
            f = fixture(int(i), 0, 0)
            f.update(lineups=[{'startXI': [1] * 11}] * 2, events=[1, 2, 3], statistics=[1, 2], players=[1, 2])
            rows.append(f)
        return body(rows)
    if endpoint == '/fixtures':
        lid, season = int(q['league']), q['season']
        if lid == 98 and season == '2024':
            return body([fixture(9800, 98, 5, 'NS')])         # 没有已完场的，往前一季
        if season in ('2025', '2026'):
            return body(errors=PLAN_ERR)
        return body([fixture(lid * 100 + 1, lid, 10), fixture(lid * 100 + 2, lid, 20), fixture(lid * 100 + 3, lid, 30, 'NS')])
    if endpoint == '/fixtures/lineups':
        return body([{'startXI': [1] * 11}, {'startXI': [1] * 11}])
    if endpoint == '/odds':
        return body([])                                        # 往季的赔率通常查不到
    if endpoint == '/players/squads':
        return body([{'players': [1] * 25}])
    return body([{'x': 1}])


def runner(tmp, routes=None, cap=R.CAP):
    clock = FakeClock()
    http = FakeHTTP(clock, routes or {}, default=route)
    c = af.Client(key=KEY, local=Path(tmp) / '本机', transport=http, clock=clock, sleep=clock.sleep,
                  log=lambda s: None)
    from datetime import date
    return R.Run(c, today=date(2026, 12, 10), cap=cap), http


class RunnerTest(unittest.TestCase):
    def test_plan_counts(self):
        rows = R.plan()
        self.assertEqual((33, 39), (sum(r['最少'] for r in rows), sum(r['最多'] for r in rows)))
        self.assertLessEqual(sum(r['最多'] for r in rows), R.CAP)

    def test_summary_from_sample_responses(self):
        with TemporaryDirectory() as tmp:
            run, http = runner(tmp)
            data = run.run()
            self.assertIsNone(data['中途停下'])
            self.assertEqual(len(http.calls), data['请求总数'])
            self.assertEqual(data['请求总数'] - 1, data['计额度请求数'])
            # 1+1+6+2 + 抽测赛程(英超1、日职2、荷乙1) + 15 + 1 + 4
            self.assertEqual(34, data['请求总数'])
            self.assertEqual({'套餐': 'Free', '到期日': '2027-12-10T00:00:00+00:00', '是否有效': True,
                              '每天额度': 100, '已用次数': 3}, data['账号'])
            m = data['赛事对照']
            self.assertEqual((22, 1), (m['对上'], m['对不上']))
            self.assertEqual('芬超', m['对不上明细'][0]['简称'])
            self.assertEqual([244], [x['联赛编号'] for x in m['对不上明细'][0]['候选']])
            by = {x['简称']: x for x in m['明细']}
            self.assertEqual(78, by['德甲']['联赛编号'])           # 不是奥地利的 Bundesliga
            self.assertEqual(71, by['巴甲']['联赛编号'])
            self.assertEqual(848, by['欧协联']['联赛编号'])
            self.assertEqual(2026, by['英超']['本赛季'])
            self.assertFalse(by['荷乙']['coverage']['injuries'])
            self.assertEqual([2025, 2026], data['测赛季']['查不了的赛季'])
            st = data['测赛季']['积分榜']
            self.assertEqual(PLAN_ERR, [x for x in st if x['赛季'] == 2026][0]['errors'])
            self.assertTrue([x for x in st if x['赛季'] == 2024][0]['能查'])
            self.assertEqual(PLAN_ERR, data['测赛季']['按日期赛程'][0]['errors'])
            s = data['抽测比赛']
            self.assertEqual((2024, 3902), (s['英超']['用的赛季'], s['英超']['比赛编号']))   # 最近的已完场
            self.assertEqual([2024, 2023], [x['赛季'] for x in s['日职']['试过的赛季']])
            self.assertEqual(2023, s['日职']['用的赛季'])
            self.assertEqual([11, 11], s['英超']['各项']['首发']['首发人数'])
            self.assertFalse(s['荷乙']['各项']['赔率']['有数据'])
            self.assertTrue(s['荷乙']['各项']['伤停']['有数据'])
            self.assertTrue(data['批量取回']['都带首发事件统计'])
            self.assertEqual('3902-9802-8902', '-'.join(str(i) for i in data['批量取回']['比赛编号']))
            self.assertEqual(390, data['不带赛季']['用的球队']['编号'])
            self.assertEqual([25], data['不带赛季']['阵容']['球员数'])
            self.assertTrue(data['不带赛季']['当天伤停']['有数据'])
            self.assertTrue(http.calls[-1][1].endswith('/injuries?date=2026-12-10'))
            self.assertIn('/fixtures?date=2026-12-09&timezone=Asia%2FShanghai', [u[len(af.BASE):] for _, u, _ in http.calls])
            # 写出来的汇总不带 key、账号信息
            path = R.write_summary(data, Path(tmp) / '汇总.json')
            text = path.read_text()
            self.assertNotIn(KEY, text)
            self.assertNotIn('someone@example.com', text)
            self.assertNotIn('firstname', text)
            self.assertEqual(data['请求总数'], len(json.loads(text)['请求明细']))

    def test_hard_cap(self):
        with TemporaryDirectory() as tmp:
            run, http = runner(tmp, cap=5)
            data = run.run()
            self.assertEqual(5, len(http.calls))
            self.assertEqual(5, data['请求总数'])
            self.assertIn('封顶', data['中途停下'])

    def test_429_midway_stops_and_is_recorded(self):
        with TemporaryDirectory() as tmp:
            run, http = runner(tmp, {'/odds': (429, body(errors={'rateLimit': 'Too many requests'}))})
            data = run.run()
            self.assertIn('HTTP 429', data['中途停下'])
            self.assertEqual(429, data['请求明细'][-1]['HTTP状态'])
            self.assertEqual('/odds', data['请求明细'][-1]['端点'])
            self.assertEqual(len(http.calls), data['请求总数'])
            self.assertTrue(http.calls[-1][1].startswith(af.BASE + '/odds'))

    def test_status_failure_aborts(self):
        with TemporaryDirectory() as tmp:
            run, http = runner(tmp, {'/status': body(errors=['Something'])})
            data = run.run()
            self.assertEqual(1, len(http.calls))
            self.assertIn('/status', data['中途停下'])


if __name__ == '__main__':
    unittest.main()
