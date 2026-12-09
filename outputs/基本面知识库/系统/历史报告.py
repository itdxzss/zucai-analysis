"""从刚建好的库生成 6.3、6.4 两份可复查的报告。"""
from collections import defaultdict
from statistics import mean

from 历史来源 import FD, QT, TC


def scores(db):
    compared = dict(db.execute('''SELECT 比赛ID,count(*) FROM 比赛来源 WHERE 全场比分 IS NOT NULL
                                 GROUP BY 比赛ID HAVING count(*)>1'''))
    diff = list(db.execute('''SELECT 比赛ID, count(DISTINCT 全场比分)>1, count(DISTINCT 半场比分)>1
                          FROM 比赛来源 WHERE 全场比分 IS NOT NULL GROUP BY 比赛ID
                          HAVING count(DISTINCT 全场比分)>1 OR count(DISTINCT 半场比分)>1'''))
    halftime = db.execute('''SELECT count(*) FROM (SELECT 1 FROM 比赛来源
                          WHERE 全场比分 IS NOT NULL AND 半场比分 IS NOT NULL GROUP BY 比赛ID HAVING count(*)>1)''').fetchone()[0]
    ratio = format(len(diff)/len(compared),'.3%') if compared else '—'
    lines = ['# 比分对不上','',
             f'按同赛事、同主客队统一 ID、北京时间日期相差至多一天归并。跨渠道可核对全场 {len(compared)} 场，'
             f'其中可核对半场 {halftime} 场。全场不同 {sum(x[1] for x in diff)} 场，半场不同 {sum(x[2] for x in diff)} 场，'
             f'合计去重 {len(diff)} 场（{ratio}）。无效、取消和缺少全场比分的来源不参与核对。','',
             '各渠道按“半场 / 全场（快照定位）”列示，空值用 —。','',
             '| 北京时间日期 | 赛事 | 主队 / 客队（ID） | 体彩 | football-data.co.uk | 球探 |',
             '|---|---|---|---|---|---|']
    games = []
    for mid,_,_ in diff:
        day,league,home,host,away,guest = db.execute('''SELECT 开球日期,赛事.中文名,h.球队ID,
            coalesce(h.简称,nullif(h.球探名字,''),h."football-data名字"),a.球队ID,
            coalesce(a.简称,nullif(a.球探名字,''),a."football-data名字") FROM 比赛
            JOIN 赛事 ON 赛事.leagueId=比赛.赛事 JOIN 球队 h ON h.球队ID=主队ID JOIN 球队 a ON a.球队ID=客队ID
            WHERE 比赛ID=?''',(mid,)).fetchone()
        parts = {site:f'{half or "—"} / {final or "—"}（{ref}）' for site,half,final,ref in db.execute(
            '''SELECT 比赛来源.渠道,半场比分,全场比分,定位 FROM 比赛来源 JOIN 来源 USING(来源ID) WHERE 比赛ID=?''',(mid,))}
        games.append((day,league,f'{host}（{home}） / {guest}（{away}）',*[parts.get(k,'—') for k in (TC,FD,QT)]))
    lines.extend('| '+' | '.join(row)+' |' for row in sorted(games))
    return '\n'.join(lines)+'\n'


def avg(values,percent=False):
    if not values:
        return '—'
    return format(mean(values), '.2%' if percent else '.4f')


def pricing(db):
    # 从比分来源开始查，才能分清共同场次、体彩赔率缺失和公平价缺失。
    sql = '''SELECT 赛事.中文名,c.全场比分,o.主,o.平,o.客,b.主,b.平,b.客,a.主,a.平,a.客
             FROM 比赛来源 c JOIN 比赛来源 f ON f.比赛ID=c.比赛ID
             JOIN 比赛 m ON m.比赛ID=c.比赛ID JOIN 赛事 ON 赛事.leagueId=m.赛事
             LEFT JOIN 赔率 o ON o.来源ID=c.来源ID AND o.公司='体彩' AND o.玩法='胜平负' AND o.时点='收盘'
             LEFT JOIN 赔率 b ON b.来源ID=f.来源ID AND b.公司='BFE' AND b.玩法='胜平负' AND b.时点='收盘'
             LEFT JOIN 赔率 a ON a.来源ID=f.来源ID AND a.公司='Avg' AND a.玩法='胜平负' AND a.时点='收盘'
             WHERE c.渠道=? AND f.渠道=? AND c.全场比分 IS NOT NULL AND f.全场比分 IS NOT NULL'''
    leagues = [r[0] for r in db.execute('''SELECT 中文名 FROM 赛事 WHERE 档 IN ('一','二') ORDER BY CASE 档 WHEN '一' THEN 1 ELSE 2 END, leagueId''') ]
    data = {name:defaultdict(list) for name in leagues}
    for league,result,*odds in db.execute(sql,(TC,FD)):
        d = data[league]
        d['common'].append(1)
        tc,bfe,avgc = odds[:3],odds[3:6],odds[6:]
        if not all(v and v>=1 for v in tc):
            continue
        d['pay'].append(1/sum(1/o for o in tc))
        if all(v and v>=1 for v in bfe):
            fair,source = bfe,'BFEC'
        elif all(v and v>=1 for v in avgc):
            fair,source = avgc,'AvgC'
        else:
            continue
        d[source].append(1)
        h,a = map(int,result.split(':'))
        winner = 0 if h>a else 1 if h==a else 2
        margin = sum(1/o for o in fair)
        for i,(o,market) in enumerate(zip(tc,fair)):
            p = (1/market)/margin
            labels = ['主平客'[i]]
            if p >= 0.5-1e-12:
                labels.append('热')
            if p < 0.25-1e-12:
                labels.append('冷')
            for tag in labels:
                d[tag].append(p*o)
                d[tag+'实'].append(o if i==winner else 0)
            d['高'].append(o*p>1+1e-12)
    days = db.execute('SELECT min(日期),max(日期) FROM 比赛来源 WHERE 渠道=?',(TC,)).fetchone()
    lines = ['# 体彩定价按联赛','',
             f'体彩赛果快照区间 {days[0]} 至 {days[1]}（北京时间）。样本取与本机 football-data.co.uk 共同有有效全场比分的比赛。'
             '返奖率取每场三项体彩收盘胜平负赔率倒数之和的倒数，再按场平均。'
             '公平价优先使用三项齐全的必发交易所收盘赔率 BFEC，其次使用三项齐全的平均收盘赔率 AvgC。'
             '同一场只用一套报价，各项倒数除以三项倒数之和得到公平概率。','',
             '每注 1 元，表一列按公平概率计算的平均返还额（含本金）。主、平、客分别每场一注；'
             '公平概率 ≥50% 的选项计入热门，<25% 的计入冷门，各选项等权。高于公平价指体彩赔率严格大于公平概率的倒数。'
             '金额单位为元，横线表示分母为零。','',
             '| 赛事 | 共同场 | 体彩三项齐 | 体彩返奖率 | BFEC场 | AvgC场 | 主胜 | 平 | 客胜 | 热门（项） | 冷门（项） | 高于公平价（项/总项） |',
             '|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
    observed = ['','每注 1 元按体彩全场赛果结算的平均返还额（含本金），样本与表一公平价部分相同。','',
                '| 赛事 | 主胜 | 平 | 客胜 | 热门 | 冷门 |','|---|---:|---:|---:|---:|---:|']
    for name,d in data.items():
        share = f'{avg(d["高"],True)}（{sum(d["高"])}/{len(d["高"])}）'
        row = [name,len(d['common']),len(d['pay']),avg(d['pay'],True),len(d['BFEC']),len(d['AvgC']),
               *[avg(d[k]) for k in '主平客'],*[f'{avg(d[k])}（{len(d[k])}）' for k in '热冷'],share]
        lines.append('| '+' | '.join(map(str,row))+' |')
        observed.append('| '+' | '.join([name,*[avg(d[k+'实']) for k in '主平客热冷']])+' |')
    return '\n'.join(lines+observed)+'\n'


def reports(db):
    return {'比分对不上.md':scores(db), '体彩定价按联赛.md':pricing(db)}
