#!/usr/bin/env python3
"""0.6 API-Football 实测（任务书 0.6、D-028）。只在本机 Mac 跑，要 ~/.config/zucai-kb/keys.json。

先跑 --只列计划（不发请求），再正式跑。代码里硬性封顶 80 次请求（含 /status）。
原始响应只存 本机/api-football/原始/；仓库里只写汇总 实施/证据/0.6/API-Football实测汇总.json。
"""
import argparse
import json
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from 接口 import api_football as af

ZONE = ZoneInfo('Asia/Shanghai')
CAP = 80
SEASONS = (2024, 2025, 2026)
SEASON_LEAGUES = ('英超', '韩职')
SAMPLE_LEAGUES = ('英超', '日职', '荷乙')
SAMPLE_TRIES = 3            # 每个抽测联赛最多试几季的赛程
FINISHED = {'FT', 'AET', 'PEN'}
PER_FIXTURE = (('首发', '/fixtures/lineups'), ('比赛统计', '/fixtures/statistics'),
               ('伤停', '/injuries'), ('赔率', '/odds'), ('球员统计', '/fixtures/players'))
TEAM_ENDPOINTS = (('阵容', '/players/squads', 'team'), ('教练', '/coachs', 'team'), ('球队资料', '/teams', 'id'))
SUMMARY = af.ROOT / '实施/证据/0.6/API-Football实测汇总.json'
SEASON_BLOCK = re.compile(r'season|plan', re.I)

# 附录 A 的 23 个赛事。国内联赛按名字 + 国家 + type=League 对；欧战按 type=Cup + 名字对。
# 名字列的是写法变体（完全相同才算对上），不是猜编号。对上 0 个或多个，都列进"对不上"。
COMPETITIONS = (
    ('英超', 25, ('Premier League',), ('England',)),
    ('西甲', 62, ('La Liga',), ('Spain',)),
    ('意甲', 40, ('Serie A',), ('Italy',)),
    ('德甲', 37, ('Bundesliga', 'Bundesliga 1'), ('Germany',)),
    ('法甲', 32, ('Ligue 1',), ('France',)),
    ('欧冠', 69, ('UEFA Champions League',), None),
    ('欧罗巴', 70, ('UEFA Europa League',), None),
    ('欧协联', 1033103, ('UEFA Europa Conference League', 'UEFA Conference League'), None),
    ('英冠', 20, ('Championship',), ('England',)),
    ('荷甲', 17, ('Eredivisie',), ('Netherlands',)),
    ('葡超', 55, ('Primeira Liga', 'Liga Portugal'), ('Portugal',)),
    ('沙职', 2068446, ('Pro League', 'Saudi Pro League'), ('Saudi-Arabia',)),
    ('德乙', 34, ('2. Bundesliga', 'Bundesliga 2'), ('Germany',)),
    ('法乙', 81, ('Ligue 2',), ('France',)),
    ('荷乙', 80, ('Eerste Divisie',), ('Netherlands',)),
    ('瑞超', 58, ('Allsvenskan',), ('Sweden',)),
    ('挪超', 51, ('Eliteserien',), ('Norway',)),
    ('芬超', 2064839, ('Veikkausliiga',), ('Finland',)),
    ('日职', 42, ('J1 League', 'J. League Div.1'), ('Japan',)),
    ('韩职', 48, ('K League 1',), ('South-Korea',)),
    ('澳超', 2, ('A-League', 'A-League Men'), ('Australia',)),
    ('美职', 50, ('Major League Soccer',), ('USA',)),
    ('巴甲', 6, ('Serie A',), ('Brazil',)),
)


class CapReached(af.Stopped):
    pass


class Abort(RuntimeError):
    pass


def norm(text):
    return ' '.join(str(text or '').lower().replace('-', ' ').replace('_', ' ').split())


def bj_days(today=None):
    today = today or datetime.now(ZONE).date()
    return today - timedelta(days=1), today


def as_list(value):
    return value if isinstance(value, list) else []


# ---------------- 计划 ----------------
def plan(today=None):
    yesterday, today = bj_days(today)
    rows = [dict(步骤='账号', 端点='/status', 参数='', 最少=1, 最多=1, 说明='不计额度'),
            dict(步骤='联赛对照', 端点='/leagues', 参数='（不带参数）', 最少=1, 最多=1)]
    for name in SEASON_LEAGUES:
        for s in SEASONS:
            rows.append(dict(步骤='测赛季', 端点='/standings', 参数='league=<%s编号>&season=%d' % (name, s), 最少=1, 最多=1))
    for d in (yesterday, today):
        rows.append(dict(步骤='测赛季', 端点='/fixtures', 参数='date=%s&timezone=Asia/Shanghai' % d, 最少=1, 最多=1))
    for name in SAMPLE_LEAGUES:
        rows.append(dict(步骤='抽测找比赛', 端点='/fixtures', 参数='league=<%s编号>&season=<能查到的最近一季>' % name,
                         最少=1, 最多=SAMPLE_TRIES, 说明='本赛季查不了就往前一季，最多试 %d 季' % SAMPLE_TRIES))
    for name in SAMPLE_LEAGUES:
        for label, ep in PER_FIXTURE:
            rows.append(dict(步骤='抽测 ' + name, 端点=ep, 参数='fixture=<%s抽中的比赛>' % name, 最少=1, 最多=1, 说明=label))
    rows.append(dict(步骤='批量取回', 端点='/fixtures', 参数='ids=<3 场>', 最少=1, 最多=1))
    for label, ep, p in TEAM_ENDPOINTS:
        rows.append(dict(步骤='不带赛季', 端点=ep, 参数='%s=<英超抽中比赛的主队>' % p, 最少=1, 最多=1, 说明=label))
    rows.append(dict(步骤='不带赛季', 端点='/injuries', 参数='date=%s' % today, 最少=1, 最多=1))
    return rows


def print_plan(today=None):
    rows = plan(today)
    for i, r in enumerate(rows, 1):
        n = str(r['最少']) if r['最少'] == r['最多'] else '%d～%d' % (r['最少'], r['最多'])
        print('%2d. [%s] %s %s  ×%s%s' % (i, r['步骤'], r['端点'], r['参数'], n,
                                          ('  （%s）' % r['说明']) if r.get('说明') else ''))
    lo, hi = sum(r['最少'] for r in rows), sum(r['最多'] for r in rows)
    free = sum(r['最少'] for r in rows if r['端点'] == '/status')
    print('合计 %d～%d 次（其中 /status %d 次不计额度），硬性封顶 %d 次。' % (lo, hi, free, CAP))
    return lo, hi


# ---------------- 联赛对照 ----------------
def match_leagues(items):
    """返回 (对照 {简称: 记录}, 对不上 [记录])。"""
    found, missing = {}, []
    items = [x for x in as_list(items) if isinstance(x, dict)]
    for short, tc_id, names, countries in COMPETITIONS:
        want = {norm(n) for n in names}
        cup = countries is None
        hits = []
        for x in items:
            lg, ct = x.get('league') or {}, x.get('country') or {}
            if norm(lg.get('name')) not in want:
                continue
            if cup:
                if norm(lg.get('type')) != 'cup':
                    continue
            elif norm(lg.get('type')) != 'league' or norm(ct.get('name')) not in {norm(c) for c in countries}:
                continue
            hits.append(x)
        rule = ('type=Cup，名字是 ' if cup else 'type=League，国家是 %s，名字是 ' % '/'.join(countries)) + ' 或 '.join(names)
        if len(hits) != 1:
            missing.append(dict(简称=short, 体彩leagueId=tc_id, 对照规则=rule, 命中数=len(hits),
                                候选=[brief(x) for x in hits] or clues(items, cup, countries)))
            continue
        x = hits[0]
        current = [s for s in as_list(x.get('seasons')) if isinstance(s, dict) and s.get('current') is True]
        rec = dict(简称=short, 体彩leagueId=tc_id, 对照规则=rule, **brief(x))
        if len(current) == 1:
            s = current[0]
            rec.update(本赛季=s.get('year'), 本赛季起止=[s.get('start'), s.get('end')], coverage=s.get('coverage'))
        else:
            rec.update(本赛季=None, 本赛季说明='current 为 true 的季有 %d 个' % len(current), coverage=None)
        rec['可查赛季'] = sorted(s.get('year') for s in as_list(x.get('seasons')) if isinstance(s, dict)
                              and isinstance(s.get('year'), int))
        found[short] = rec
    return found, missing


def brief(x):
    lg, ct = x.get('league') or {}, x.get('country') or {}
    return dict(联赛编号=lg.get('id'), API名称=lg.get('name'), 类型=lg.get('type'), 国家=ct.get('name'))


def clues(items, cup, countries):
    """对不上时给复核方看的线索：同国的联赛，或名字带 UEFA 的杯赛。不拿来对照。"""
    out = []
    for x in items:
        lg, ct = x.get('league') or {}, x.get('country') or {}
        if cup and 'uefa' in norm(lg.get('name')):
            out.append(brief(x))
        elif not cup and norm(ct.get('name')) in {norm(c) for c in countries} and norm(lg.get('type')) == 'league':
            out.append(brief(x))
    return out[:15]


# ---------------- 运行 ----------------
class Run:
    def __init__(self, client, today=None, cap=CAP):
        self.c = client
        self.yesterday, self.today = bj_days(today)
        self.cap = cap
        self.requests = []
        self.stop_reason = None
        self.account = None
        self.leagues, self.unmatched = {}, []
        self.season_tests, self.date_tests = [], []
        self.samples = {}
        self.batch = None
        self.no_season = {}

    def call(self, endpoint, params=None):
        if len(self.requests) >= self.cap:
            raise CapReached('本轮已发 %d 次，到程序封顶 %d 次' % (len(self.requests), self.cap))
        try:
            r = self.c.request(endpoint, params or {})
        except af.Stopped as exc:
            if exc.result is not None:
                self._record(exc.result)
            raise
        self._record(r)
        return r

    def _record(self, r):
        resp = r.get('response')
        self.requests.append(dict(
            序号=len(self.requests) + 1, 端点=r['端点'], 参数=r['参数'], HTTP状态=r['HTTP状态'],
            结果条数=r.get('results'), 实际条数=len(resp) if isinstance(resp, list) else (1 if resp else 0),
            errors=r.get('errors') if af.errors_present(r.get('errors')) else None,
            翻页=r.get('paging'), 当日剩余=(r.get('额度') or {}).get('当日剩余') or None))

    def run(self):
        try:
            self.step_account()
            self.step_leagues()
            self.step_seasons()
            self.step_samples()
            self.step_batch()
            self.step_no_season()
        except (af.Stopped, Abort) as exc:
            self.stop_reason = str(exc)
        return self.summary()

    def step_account(self):
        r = self.call('/status')
        if not r['ok']:
            raise Abort('/status 返回 errors：' + af.errors_summary(r['errors']))
        resp = r['response'] if isinstance(r['response'], dict) else {}
        sub, req = resp.get('subscription') or {}, resp.get('requests') or {}
        self.account = dict(套餐=sub.get('plan'), 到期日=sub.get('end'), 是否有效=sub.get('active'),
                            每天额度=req.get('limit_day'), 已用次数=req.get('current'))

    def step_leagues(self):
        r = self.call('/leagues')
        if not r['ok']:
            raise Abort('/leagues 返回 errors：' + af.errors_summary(r['errors']))
        self.leagues, self.unmatched = match_leagues(r['response'])
        self.league_count = len(as_list(r['response']))

    def lid(self, short):
        return (self.leagues.get(short) or {}).get('联赛编号')

    def step_seasons(self):
        for short in SEASON_LEAGUES:
            lid = self.lid(short)
            for s in SEASONS:
                if lid is None:
                    self.season_tests.append(dict(赛事=short, 赛季=s, 跳过='/leagues 没对上这个赛事'))
                    continue
                r = self.call('/standings', {'league': lid, 'season': s})
                teams = 0
                for item in as_list(r['response']):
                    for group in as_list(((item or {}).get('league') or {}).get('standings')):
                        teams += len(as_list(group))
                self.season_tests.append(dict(赛事=short, 联赛编号=lid, 赛季=s, 能查=r['ok'] and teams > 0,
                                              积分榜球队数=teams, errors=r['errors'] if not r['ok'] else None))
        ids = {self.lid(s): s for s in self.leagues}
        for d in (self.yesterday, self.today):
            r = self.call('/fixtures', {'date': d.isoformat(), 'timezone': 'Asia/Shanghai'})
            per = {}
            for f in as_list(r['response']):
                name = ids.get(((f or {}).get('league') or {}).get('id'))
                if name:
                    per[name] = per.get(name, 0) + 1
            self.date_tests.append(dict(北京日期=d.isoformat(), 能查=r['ok'], 全部场数=len(as_list(r['response'])),
                                        附录A赛事场数=per, 其中英超=per.get('英超', 0), 其中韩职=per.get('韩职', 0),
                                        errors=r['errors'] if not r['ok'] else None))

    def blocked_seasons(self):
        return {t['赛季'] for t in self.season_tests
                if t.get('errors') and SEASON_BLOCK.search(json.dumps(t['errors'], ensure_ascii=False))}

    def step_samples(self):
        blocked = self.blocked_seasons()
        for short in SAMPLE_LEAGUES:
            lid = self.lid(short)
            rec = self.samples[short] = dict(联赛编号=lid, 试过的赛季=[])
            if lid is None:
                rec['跳过'] = '/leagues 没对上这个赛事'
                continue
            top = (self.leagues[short].get('本赛季') or max(SEASONS))
            tries = [s for s in range(top, top - 6, -1) if s not in blocked][:SAMPLE_TRIES]
            for s in tries:
                r = self.call('/fixtures', {'league': lid, 'season': s})
                done = [f for f in as_list(r['response'])
                        if (((f or {}).get('fixture') or {}).get('status') or {}).get('short') in FINISHED]
                rec['试过的赛季'].append(dict(赛季=s, 能查=r['ok'], 全部场数=len(as_list(r['response'])),
                                          已完场=len(done), errors=r['errors'] if not r['ok'] else None))
                if r['ok'] and done:
                    f = max(done, key=lambda x: (x['fixture'].get('timestamp') or 0, x['fixture'].get('id') or 0))
                    rec.update(用的赛季=s, 比赛编号=f['fixture'].get('id'), 日期UTC=f['fixture'].get('date'),
                               主队=(f.get('teams') or {}).get('home'), 客队=(f.get('teams') or {}).get('away'),
                               比分=f.get('goals'), 状态=f['fixture']['status'].get('short'))
                    break
            if '比赛编号' not in rec:
                rec['跳过'] = '试过的赛季里没有能查的已完场比赛'
                continue
            rec['各项'] = {}
            for label, ep in PER_FIXTURE:
                r = self.call(ep, {'fixture': rec['比赛编号']})
                rec['各项'][label] = detail(label, ep, r)

    def step_batch(self):
        ids = [v['比赛编号'] for v in self.samples.values() if v.get('比赛编号')]
        if not ids:
            self.batch = dict(跳过='没有抽中的比赛')
            return
        r = self.call('/fixtures', {'ids': '-'.join(str(i) for i in ids)})
        rows = []
        for f in as_list(r['response']):
            f = f or {}
            rows.append(dict(比赛编号=(f.get('fixture') or {}).get('id'), 首发=len(as_list(f.get('lineups'))),
                             首发人数=[len(as_list((t or {}).get('startXI'))) for t in as_list(f.get('lineups'))],
                             事件=len(as_list(f.get('events'))), 统计=len(as_list(f.get('statistics'))),
                             球员=len(as_list(f.get('players')))))
        self.batch = dict(比赛编号=ids, 能查=r['ok'], 返回场数=len(rows), 各场=rows,
                          都带首发事件统计=bool(rows) and len(rows) == len(ids)
                          and all(x['首发'] and x['事件'] and x['统计'] for x in rows),
                          errors=r['errors'] if not r['ok'] else None)

    def step_no_season(self):
        home = (self.samples.get('英超') or {}).get('主队') or {}
        team = home.get('id')
        if team is None:
            self.no_season['跳过球队三项'] = '英超没抽中比赛，没有球队编号'
        else:
            self.no_season['用的球队'] = dict(编号=team, 名字=home.get('name'))
            for label, ep, p in TEAM_ENDPOINTS:
                r = self.call(ep, {p: team})
                self.no_season[label] = detail(label, ep, r)
        r = self.call('/injuries', {'date': self.today.isoformat()})
        self.no_season['当天伤停'] = detail('伤停', '/injuries', r)

    def summary(self):
        counted = [x for x in self.requests if x['端点'] not in af.FREE]
        last = next((x['当日剩余'] for x in reversed(self.requests) if x['当日剩余']), None)
        return {
            '说明': '0.6 API-Football 实测汇总（任务书 0.6、D-028）。只有汇总，没有 key、账号信息和整批原始数据；'
                    '原始响应在本机 本机/api-football/原始/。',
            '生成时间': datetime.now(ZONE).isoformat(timespec='seconds'),
            '北京日期': dict(昨天=self.yesterday.isoformat(), 今天=self.today.isoformat()),
            '账号': self.account,
            '请求总数': len(self.requests),
            '计额度请求数': len(counted),
            '最后一次响应头报的当日剩余': last,
            '中途停下': self.stop_reason,
            '赛事对照': dict(API返回联赛数=getattr(self, 'league_count', None), 对上=len(self.leagues),
                         对不上=len(self.unmatched), 明细=[self.leagues[s] for s, *_ in COMPETITIONS
                                                          if s in self.leagues], 对不上明细=self.unmatched),
            '测赛季': dict(积分榜=self.season_tests, 按日期赛程=self.date_tests,
                        查不了的赛季=sorted(self.blocked_seasons())),
            '抽测比赛': self.samples,
            '批量取回': self.batch,
            '不带赛季': self.no_season,
            '请求明细': self.requests,
        }


def detail(label, ep, r):
    resp = as_list(r['response'])
    out = dict(端点=ep, 有数据=r['ok'] and bool(resp), 条数=len(resp),
               errors=r['errors'] if not r['ok'] else None)
    if r.get('paging') and (r['paging'] or {}).get('total', 1) not in (0, 1):
        out['翻页'] = r['paging']
    if ep == '/fixtures/lineups':
        out['首发人数'] = [len(as_list((t or {}).get('startXI'))) for t in resp]
    elif ep == '/fixtures/statistics':
        out['统计项数'] = [len(as_list((t or {}).get('statistics'))) for t in resp]
    elif ep == '/fixtures/players':
        out['球员数'] = [len(as_list((t or {}).get('players'))) for t in resp]
    elif ep == '/odds':
        out['公司数'] = [len(as_list((x or {}).get('bookmakers'))) for x in resp]
    elif ep == '/players/squads':
        out['球员数'] = [len(as_list((x or {}).get('players'))) for x in resp]
    return out


def write_summary(data, path=SUMMARY):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    return path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--只列计划', action='store_true', help='不发请求，只打印要发的请求清单和次数')
    parser.add_argument('--每日上限', type=int, default=af.DAILY_LIMIT, help='按 UTC 日计的额度上限，默认 90')
    parser.add_argument('--汇总', type=Path, default=SUMMARY, help='汇总写到哪里')
    args = parser.parse_args(argv)
    if args.只列计划:
        print_plan()
        return 0
    lo, hi = print_plan()
    if hi > CAP:
        print('计划最多 %d 次，超过封顶 %d 次，不跑。' % (hi, CAP), file=sys.stderr)
        return 2
    client = af.Client(daily_limit=args.每日上限)
    used = client.used_today()
    if used + hi > args.每日上限:
        print('今天（UTC）本机已记 %d 次，再跑最多 %d 次会超过上限 %d 次，不跑。' % (used, hi, args.每日上限),
              file=sys.stderr)
        return 2
    run = Run(client)
    data = run.run()
    path = write_summary(data, args.汇总)
    print('汇总：%s' % path)
    print('请求 %d 次（计额度 %d 次），对上赛事 %d 个，对不上 %d 个。%s' % (
        data['请求总数'], data['计额度请求数'], data['赛事对照']['对上'], data['赛事对照']['对不上'],
        ('中途停下：' + data['中途停下']) if data['中途停下'] else '跑完'))
    return 2 if data['中途停下'] else 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except af.ApiError as exc:   # 信息里的 key 已打码
        print('出错：%s' % exc, file=sys.stderr)
        raise SystemExit(2)
