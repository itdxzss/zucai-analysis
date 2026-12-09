"""按球队的本季国内联赛复算近况。调用方传入仅供读取的重建库。"""
import json


def totals(rows):
    wins = sum(g['进'] > g['失'] for g in rows)
    draws = sum(g['进'] == g['失'] for g in rows)
    return dict(场=len(rows), 胜=wins, 平=draws, 负=len(rows)-wins-draws,
                进=sum(g['进'] for g in rows), 失=sum(g['失'] for g in rows),
                双源同比分=sum(g['双源同比分'] for g in rows))


def domestic(db, tid, day):
    team = db.execute('SELECT 本赛季所属联赛 FROM 球队 WHERE 球队ID=? AND 本季范围=\'是\'',(tid,)).fetchone()
    if not team:
        raise ValueError(f'{tid} 不在本季范围')
    league = team[0]
    ranking = db.execute('SELECT * FROM 赛季积分榜 WHERE 日期=? AND 球队ID=? AND 赛事=?',(day,tid,league)).fetchone()
    row = db.execute('SELECT leagueId FROM 赛事 WHERE 中文名=?',(league,)).fetchone()
    if not row:
        return dict(赛事=league, 全季=totals([]), 排名=None)
    lid=row[0]
    recent_season = db.execute('SELECT 赛季 FROM 比赛 WHERE 赛事=? AND 开球日期<? AND ? IN(主队ID,客队ID) '
                               'ORDER BY 开球日期 DESC LIMIT 1',(lid,day,tid)).fetchone()
    season=ranking['赛季'] if ranking else (recent_season[0] if recent_season else None)
    ids=set(json.loads(ranking['比赛依据'])) if ranking else None
    games=[]
    for match in db.execute('SELECT 比赛ID,开球日期,开球时间,主队ID,全场比分 FROM 比赛 '
                            'WHERE 赛事=? AND 赛季=? AND ? IN(主队ID,客队ID) AND 开球日期<? '
                            'AND 全场比分 IS NOT NULL ORDER BY 开球日期 DESC,开球时间 DESC,比赛ID',
                            (lid,season,tid,day)):
        mid,date,kick,home,score=match
        if ids is not None and mid not in ids:
            continue
        sources=list(db.execute('SELECT s.渠道,s.原始链接,s.获取时间,s.定位,m.全场比分 FROM 比赛来源 m JOIN 来源 s '
                                'USING(来源ID) WHERE m.比赛ID=? ORDER BY s.渠道',(mid,)))
        a,b=map(int,score.split(':'))
        gf,ga=(a,b) if home==tid else (b,a)
        g=dict(ID=mid,日期=date,主场=tid==home,进=gf,失=ga,双源同比分=sum(s[4]==score for s in sources)>=2,
               来源=[dict(渠道=s[0],网址=s[1],获取=s[2],定位=s[3]) for s in sources])
        values=db.execute('SELECT DISTINCT 主xG,客xG FROM 比赛统计 WHERE 比赛ID=? AND 主xG IS NOT NULL '
                          'AND 客xG IS NOT NULL',(mid,)).fetchall()
        if len(values)>1:
            raise ValueError(f'xG 同场有不同值：{mid}')
        if values:
            x,y=values[0];g.update(xG=x if home==tid else y,xGA=y if home==tid else x)
        games.append(g)
    full=totals(games)
    if ranking and any(ranking[k]!=v for k,v in full.items() if k!='双源同比分'):
        raise ValueError(f'{tid} 赛果加总和榜行不符')
    observed=[g for g in games if 'xG' in g]
    rank=None
    if ranking:
        rank=dict(下界=ranking['积分名次下界'],上界=ranking['积分名次上界'],组=ranking['分组'],积分=ranking['积分'],
                  渠道榜=json.loads(ranking['渠道榜']) if ranking['渠道榜'] else None,说明=ranking['原因'],
                  来源=json.loads(ranking['渠道来源']))
    return dict(赛事=league,赛季=season,排名=rank,全季=full,近十=totals(games[:10]),
                主场=totals([g for g in games if g['主场']]),客场=totals([g for g in games if not g['主场']]),
                xG场=len(observed),xG=round(sum(g['xG'] for g in observed),2),
                xGA=round(sum(g['xGA'] for g in observed),2),同场实际进=sum(g['进'] for g in observed),
                同场实际失=sum(g['失'] for g in observed),开球截点=day,比赛依据=[g['ID'] for g in games],
                最近一场来源=games[0]['来源'] if games else [])
