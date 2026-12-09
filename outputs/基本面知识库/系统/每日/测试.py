"""完全离线的口径自查。运行 python3 -m unittest 每日.测试（PYTHONPATH=系统）。"""
import unittest
from datetime import date

from 每日.采集 import selling
from 每日.近况 import compose, parse_page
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
        self.assertEqual(['1','4'],[r['比赛'] for r in v['场次']])
        self.assertEqual(['1','2'],v['球队'])
        self.assertEqual((6,1,5),(v['挂牌'],v['暂停'],v['全部在售']))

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


if __name__=='__main__':
    unittest.main()
