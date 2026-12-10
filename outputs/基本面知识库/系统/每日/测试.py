"""完全离线的口径自查。运行 python3 -m unittest 每日.测试（PYTHONPATH=系统）。"""
import json
import shlex
import sqlite3
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from 每日.采集 import result_rows, selling
from 每日.入库 import FD, QT, TC, PROVISIONAL, Blocker, result_groups, merge_result
from 每日.近况 import child_metrics, compose, match_records, parse_page, published_at, refresh_command, select_games
from 每日.轻量护栏 import LIMITS, pre_tool, read_command, reserve
from 每日.通用 import read
from 每日.赛后 import score_one
from 阶段一取数 import allowed, groups


class DailyTest(unittest.TestCase):
    def test_robots_uses_each_agents_longest_rule(self):
        r=groups('''User-agent: *
Disallow: /
User-agent: ChatGPT-User
Disallow: /league
Allow: /league/one
User-agent: Claude-Web
Allow: /
User-agent: Claude-User
Allow: /league/one
Disallow: /league/one/private
''')
        self.assertTrue(allowed('/league/one/fixture',r))
        self.assertFalse(allowed('/league/one/private',r))

    def test_selling_intersection_and_boundary(self):
        day=date(2026,12,10)
        def row(i,date_str,time,state=1,away=2):
            return dict(matchStatus='Selling',sellStatus=state,matchId=str(i),matchDate=date_str,
                        matchTime=time,homeTeamId=1,awayTeamId=away,leagueAbbName='测试')
        payload=dict(matchInfoList=[dict(subMatchList=[
            row(1,'2026-12-10','12:00:00'),row(2,'2026-12-10','11:59:59'),
            row(3,'2026-12-11','12:00:00'),row(4,'2026-12-11','11:59:59'),
            row(5,'2026-12-10','15:00:00',state=2),row(6,'2026-12-10','16:00:00',away=3)])])
        v=selling(payload,{'1':{'简称':'甲'},'2':{'简称':'乙'}},day)
        self.assertEqual(['1','5','4'],[r['比赛'] for r in v['场次']])
        self.assertEqual(['在售','暂停销售','在售'],[r['销售状态'] for r in v['场次']])
        self.assertEqual(['1','2'],v['球队'])
        self.assertEqual((6,1,5),(v['挂牌'],v['暂停'],v['全部在售']))

    def test_empty_official_page(self):
        class Empty:
            @staticmethod
            def required(url):
                return {},dict(pageNo=0,pages=0,total=0,matchResult=[])
        self.assertEqual([],result_rows(Empty(),date(2026,12,10)))

    def test_refresh_session_settings(self):
        args=refresh_command()
        self.assertEqual({
            'model=gpt-6.2-sol',
            'model_reasoning_effort=xhigh',
            'sandbox_workspace_write.network_access=true',
            'model_auto_compact_token_limit=160000',
            'approval_policy=never',
        },{args[i+1] for i,arg in enumerate(args) if arg=='-c'})
        self.assertNotIn('resume',args)

    def test_only_new_refresh_session_counts(self):
        thread='01a25bba-0000-0000-0000-123456789abc'
        def sample(amount,percent):
            total=dict(input_tokens=amount-2,cached_input_tokens=1,output_tokens=2,total_tokens=amount)
            return dict(timestamp='2026-12-10T01:00:00+08:00',
                        payload=dict(type='token_count',info=dict(total_token_usage=total),
                                     rate_limits=dict(secondary=dict(window_minutes=10080,used_percent=percent))))
        def write(path, rows):
            path.write_text(''.join(json.dumps(row)+'\n' for row in rows))
        with TemporaryDirectory() as folder:
            home=Path(folder)
            sessions=home/'.codex/sessions'
            sessions.mkdir(parents=True)
            write(sessions/'rollout-other.jsonl',[sample(400,90)])
            write(sessions/f'rollout-date-{thread}.jsonl',[sample(12,46),sample(12,46),sample(23,47)])
            event=dict(type='item.completed',
                       item=dict(type='web_search',id='web',action=dict(type='search',queries=['A','B'])))
            standalone = dict(type='item.completed',
                              item=dict(type='web_search',id='exec-1',
                                        action=dict(type='search',query='C'),
                                        results=[dict(title=str(i)) for i in range(7)]))
            write(home/'会话.jsonl',[dict(type='thread.started',thread_id=thread),event,standalone])
            with patch('每日.近况.Path.home',return_value=home):
                metrics=child_metrics(home)
        self.assertEqual(2,metrics['模型调用'])
        self.assertEqual(2,metrics['网页检索词数'])
        self.assertEqual(['C'],metrics['函数检索'])
        self.assertEqual(['0','1','2','3','4'],metrics['前五标题']['C'])
        self.assertEqual(23,metrics['累计令牌'])
        self.assertEqual(21,metrics['令牌']['input_tokens'])
        self.assertEqual(46,metrics['周额度开始']['周额度已用'])
        self.assertEqual(47,metrics['周额度结束']['周额度已用'])

    def test_match_search_limit_and_no_unchecked_web_open(self):
        with TemporaryDirectory() as folder:
            work = Path(folder)
            for i in range(LIMITS['检索']):
                event = dict(tool_name='webrun',tool_input={'search_query':[{'q':f'football club {i} news'}]})
                self.assertEqual('allow',pre_tool(work,event)['hookSpecificOutput']['permissionDecision'])
            self.assertEqual('deny',pre_tool(work,event)['hookSpecificOutput']['permissionDecision'])
            for args in ({'open':[{'ref_id':'https://example.com/'}]},
                         {'search_query':[{'q':'club A'},{'q':'club B'}]}):
                event = dict(tool_name='webrun',tool_input=args)
                self.assertEqual('deny',pre_tool(work,event)['hookSpecificOutput']['permissionDecision'])
            state = read(work/'计数.json')
            self.assertEqual(8,len(state['检索']))
            self.assertIn('检索上限',state['缺口'][0])

    def test_model_and_read_caps_reserve_before_action(self):
        with TemporaryDirectory() as folder:
            work = Path(folder)
            for kind in ('读页','模型'):
                slots = LIMITS[kind]
                self.assertTrue(reserve(work,kind,['first']*slots))
                self.assertFalse(reserve(work,kind,['overflow']))
                self.assertEqual(slots,len(read(work/'计数.json')[kind]))

    def test_read_hook_rewrites_to_fixed_argv(self):
        with TemporaryDirectory() as folder:
            work = Path(folder)
            url = 'https://example.com/a?x=1&y=2'
            event = dict(tool_name='Bash',tool_input={'command':shlex.join(read_command(work))+' '+url})
            result = pre_tool(work,event)['hookSpecificOutput']
            self.assertEqual('allow',result['permissionDecision'])
            self.assertEqual(shlex.join(read_command(work,[url])),result['updatedInput']['command'])
            event['tool_input']['command'] += ' && env'
            self.assertEqual('deny',pre_tool(work,event)['hookSpecificOutput']['permissionDecision'])

    def test_whole_games_fit_the_unique_team_limit(self):
        games = [{'比赛':str(i),'开球':f't{i}','主队ID':a,'客队ID':b}
                 for i,(a,b) in enumerate([('a','b'),('c','d'),('a','e')])]
        result, waiting = select_games(games,3)
        self.assertEqual(['0','2'],[g['比赛'] for g in result])
        self.assertEqual(2,waiting)

    def test_mandatory_pages_must_match_read_receipts(self):
        preview = 'https://example.com/preview'
        club = 'https://example.org/news'
        def item(news):
            return dict(更新={},摘要='',引用核句={},缺阵=[],检索=[],缺口=[],
                        必读={'赛前稿':preview,'官网新闻列表':news})
        records = {'1':item(club),'2':item('https://example.net/news')}
        result = match_records([{'ID':'1'},{'ID':'2'}],records,{'检索':[]},{},
                               {preview:{},club:{}})
        self.assertNotIn('官网新闻列表缺已读正文记录',result['1']['缺口'])
        self.assertIn('官网新闻列表缺已读正文记录',result['2']['缺口'])
        self.assertNotIn('赛前稿缺已读正文记录',result['2']['缺口'])

    def test_preview_published_time_keeps_timezone(self):
        self.assertEqual('2026-12-08T13:14:00+00:00',published_at(
            b'<meta property="article:published_time" content="2026-12-08T13:14:00Z">'))
        self.assertEqual('2026-12-08T21:14:00+08:00',published_at(
            b'{"datePublished":"2026-12-08T21:14:00+08:00"}'))
        self.assertIsNone(published_at(b'{"datePublished":"2026-12-08T13:14:00"}'))

    @staticmethod
    def fixture(site, day, ref, home='1', away='2'):
        return dict(site=site,league='英超',raw_league='英超',date=day,kick=day+'T01:30:00+08:00',
                    home_id=home,away_id=away,home='甲',away='乙',score=(2,1),half=(1,0),
                    season='2026-27',ref=ref,id=ref,url='https://example.com/'+ref,checked=day,
                    raw={})

    def test_neighbouring_day_and_single_source(self):
        target='2026-12-09'
        before='2026-12-08'
        one=self.fixture(QT,target,'qt1')
        two=self.fixture(QT,target,'qt2','3','4')
        three=self.fixture(QT,target,'qt3','5','6')
        fd=self.fixture(FD,before,'fd1','3','4')
        official=dict(leagueId=99,leagueName='英超',matchDate=before,homeTeamId=1,awayTeamId=2,matchId=100,
                      sectionsNo999='2:1',sectionsNo1='1:0',allHomeTeam='甲',allAwayTeam='乙',
                      来源=dict(url='https://example.com/tc',checked=before))
        capture=dict(赛果日期=target,体彩各日={before:[official],target:[],'2026-12-10':[]})
        with (patch('每日.入库.calendar_results',return_value=[one,two,three]),
                patch('每日.入库.local_results',return_value={('英超','3','4'):[fd]}),
                patch('每日.入库.LEAGUES',{99:'英超'}),patch('每日.入库.ROSTER',{'1':{},'2':{}})):
            batch=result_groups(capture,None)
            official['sectionsNo999']='3:1'
            disagreement=result_groups(capture,None)
        self.assertEqual([{QT,TC},{QT,FD}],[set(g) for g in batch['双源']])
        self.assertEqual(target,batch['双源'][0][QT]['date'])
        self.assertEqual(before,batch['双源'][0][TC]['date'])
        self.assertEqual(PROVISIONAL,batch['单源入库'][0][QT]['state'])
        self.assertEqual('全场比分不同',disagreement['差异'][0]['原因'])
        self.assertEqual(['qt3'],[g[QT]['id'] for g in disagreement['单源入库']])

    def test_new_football_data_upgrades_previous_daily_match(self):
        qt=self.fixture(QT,'2026-12-09','qt')
        fd=self.fixture(FD,'2026-12-08','fd')
        leagues={'英超':1}
        db=sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.executescript((Path(__file__).resolve().parents[1]/'schema.sql').read_text())
        db.execute("INSERT INTO 赛事(leagueId,中文名,全称,档,代码依据,体彩来源,获取时间) "
                   "VALUES (1,'英超','英超','A','示例','示例','2026-12-09')")
        db.executemany('INSERT INTO 球队(球队ID) VALUES(?)',[('1',),('2',)])
        provisional={QT:dict(qt,state=PROVISIONAL)}
        merge_result(db,leagues,provisional)
        self.assertEqual([(PROVISIONAL,)],db.execute('SELECT 状态 FROM 比赛来源').fetchall())
        # 模拟下一次重建先读到用户刚补进本机的第二来源，再回放旧日更批次。
        db.execute('DELETE FROM 比赛来源')
        db.execute('DELETE FROM 来源')
        db.execute('DELETE FROM 比赛')
        from 重建 import load_games
        load_games(db,[{FD:fd}],leagues)
        merge_result(db,leagues,provisional)
        merge_result(db,leagues,provisional)
        self.assertEqual([('2026-12-09','2:1')],db.execute('SELECT 开球日期,全场比分 FROM 比赛').fetchall())
        self.assertEqual([(FD,'完'),(QT,'完')],db.execute(
            'SELECT 渠道,状态 FROM 比赛来源 ORDER BY 渠道').fetchall())
        with self.assertRaises(Blocker):
            merge_result(db,leagues,{QT:dict(qt,score=(1,1))})

    def test_reserve_is_not_same_as_used(self):
        v=dict(首发=['Player One'],替补=['Player Two','Player Three'],
               替补登场=['Player Three'],完整=False)
        self.assertEqual('错',score_one(['Player One'],v)[0])
        self.assertEqual('错',score_one(['Player Three'],v)[0])
        self.assertEqual('未核',score_one(['Player Two'],v)[0])
        self.assertEqual('对',score_one(['Player Two'],dict(v,完整=True))[0])
        self.assertEqual('未核',score_one(['Player One'],None)[0])

    def test_unchanged_page_updates_timestamp_only(self):
        old='''# 示例队

**摘要：** 积分榜首（确认）。

更新于 2026-12-09 16:00（北京时间）。

## 本季走势

积分榜首。

## 教练

未见。

## 阵容变化

未见。

## 长期伤停

未见。

## 场外

未见。
'''
        out,changes=compose(old,'措辞不同的数据趋势。',{},'','2026-12-10 12:30',same_trend=True)
        self.assertEqual(old.replace('2026-12-09 16:00','2026-12-10 12:30'),out)
        self.assertEqual([],changes)
        out,changes=compose(old,'排名第二（确认）。',{'教练':'今天换帅（待核）。'},
                            '今天换帅（待核）。','2026-12-10 12:30')
        self.assertEqual({'本季走势','教练'},set(changes))
        self.assertEqual('今天换帅（待核）。',parse_page(out)['教练'])
        self.assertNotIn('## 教练\n\n\n',out)
        unformatted = old.replace('## 教练\n\n','## 教练\n\n\n')
        out,changes = compose(unformatted,'走势。',{},'','2026-12-10 12:30',same_trend=True)
        self.assertNotIn('## 教练\n\n\n',out)
        self.assertEqual([],changes)


if __name__=='__main__':
    unittest.main()


class IsoTimeTest(unittest.TestCase):
    """D-032：/usr/bin/python3 3.9 的 fromisoformat 不认 Z，统一走 时间.iso_time。"""

    def test_iso_time(self):
        from datetime import datetime, timedelta, timezone
        from 时间 import iso_time
        utc = datetime(2026, 12, 10, 1, 2, 3, tzinfo=timezone.utc)
        self.assertEqual(utc, iso_time('2026-12-10T01:02:03Z'))
        self.assertEqual(utc, iso_time(b'2026-12-10T01:02:03z'))
        self.assertEqual(utc.replace(microsecond=123000), iso_time('2026-12-10T01:02:03.123Z'))
        self.assertEqual(utc.replace(microsecond=123456), iso_time('2026-12-10T01:02:03.1234567Z'))
        self.assertEqual(utc.replace(microsecond=100000), iso_time('2026-12-10T01:02:03.1+00:00'))
        self.assertEqual(timedelta(hours=8), iso_time('2026-12-10T09:02:03+08:00').utcoffset())
        self.assertIsNone(iso_time('2026-12-10T09:02:03').tzinfo)

    def test_report_reads_z_samples(self):
        from 每日 import 日报
        m = {'模型调用': 3, '令牌': {'input_tokens': 10, 'output_tokens': 2, 'cached_input_tokens': 1}, '累计令牌': 12,
             '周额度开始': {'采样': '2026-12-10T01:02:03.123Z', '周额度已用': 5.0, '重置': 100},
             '周额度结束': {'采样': '2026-12-10T02:02:03Z', '周额度已用': 6.0, '重置': 100}}
        rows = [dict(主队='A', 客队='B', 用时秒=1, 检索=1, 读页=1, 读取正文=1, 发布=1, 缺口=[], 模型=m)]
        text = '\n'.join(日报.light_usage_report(dict(逐场=rows, 计划场数=1, 用时秒=1, 检索数=1, 读页=1, 核查页=[],
                                                     缺阵=0), None))
        self.assertIn('09:02:03 已用 5%', text)
        self.assertIn('10:02:03 已用 6%', text)
