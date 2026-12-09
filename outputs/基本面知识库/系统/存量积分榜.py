"""按比赛计算各组胜平负及积分，另存 Sportsmole 的同季原榜和逐项差异。"""
from collections import defaultdict
from datetime import date
import json
import re
from urllib.parse import urlsplit

from 存量赛程 import ROOT, clean, csv_rows, season, source
from 阶段一取数 import snapshot, dump

KEYS = '场 胜 平 负 进 失 净 积分'.split()
EUROPE = {'欧冠','欧罗巴','欧协联'}

def rank_key(league, row):
    points=row['积分']
    if league in {'美职','巴甲'}:
        return points,row['胜'],row['净'],row['进']
    if league=='澳超':
        return points,row['净'],row['进'],row['胜']
    if league=='韩职':
        return points,row['进'],row['净'],row['胜']
    if league in EUROPE or league in {'英超','英冠','德甲','德乙','日职','瑞超','挪超'}:
        return points,row['净'],row['进']
    if league in {'法甲','法乙'}:
        return points,row['净']
    if league in {'荷甲','荷乙'}:
        return points,-row['场'],row['净'],row['进']
    return (points,)

def apply_extra(row,matches):
    result=row.copy()
    for _,gf,ga in matches:
        win,draw=int(gf>ga),int(gf==ga)
        for key,delta in zip(KEYS,[1,win,draw,int(gf<ga),gf,ga,gf-ga,3*win+draw]):
            result[key]+=delta
    return result

def positions(name, tid, values, groups):
    group=groups.get(tid)
    keys=[rank_key(name,v) for t,v in values.items() if groups.get(t)==group]
    key=rank_key(name,values[tid])
    return 1+sum(k>key for k in keys),sum(k>=key for k in keys)

def reference(league, day, slug, ledger):
    base=ROOT/'快照/Sportsmole队表'/str(day)
    name=slug
    if league in EUROPE:
        name='football_'+slug
    if league in ('瑞超','芬超'):
        name='football_'+slug.title()+f'_{day.year}_table.html'
    path=base/(name+'.html')
    if name.startswith('football_'):
        urlpath='/'+name.replace('_','/')+('/' if name=='football_'+slug else '')
    else:
        urlpath='/football/'+slug+'/table.html'
    hits=[r for r in ledger if urlsplit(r['url']).path.lower()==urlpath.lower() and r['status'] in (200,404)]
    archive=ROOT/'快照/存量'/str(day)/'Sportsmole/积分榜'
    saved=archive/(slug+'.html')
    metadata=saved.with_suffix('.meta.json')
    if not metadata.exists():
        if not hits:raise ValueError(f'缺少同日榜页请求来源：{league}')
        if path.exists() and not saved.exists():snapshot(saved,path.read_bytes())
        snapshot(metadata,dump(hits[-1]))
    meta=source(json.loads(metadata.read_text()))
    if not saved.exists():return {},meta
    return parse_reference(league, saved.read_text()),meta


def parse_reference(league, text):
    tables={}
    for m in re.finditer('<table\\b.*?</table>',text,re.S|re.I):
        heads=re.findall('<h2[^>]*>(.*?)</h2>',text[:m.start()],re.S|re.I)
        title=clean(heads[-1]) if heads else ''
        if not re.search(r'Overall Table|Regular Season|Eastern Conference|Western Conference|Championship Round|Relegation Round|20\d{2}-20\d{2} table',title):continue
        rows=re.findall('<tr\\b[^>]*>(.*?)</tr>',m[0],re.S|re.I)
        if not rows or [clean(x) for x in re.findall('<th[^>]*>(.*?)</th>',rows[0],re.S)]!=['Pos','Team','P','W','D','L','GF','GA','GD','Pts']:continue
        for row in rows[1:]:
            cells=re.findall('<td[^>]*>(.*?)</td>',row,re.S)
            if len(cells)!=10:continue
            href=re.search('href="(/football/[^"]+/)"',cells[1])
            if not href:continue
            group=title if league in ('美职','芬超') else '积分榜'
            if league=='芬超' and group=='Regular Season':continue
            tables[href[1].split('/')[2]]=dict(组=group,排名=int(clean(cells[0])),
                                                  **dict(zip(KEYS,[int(clean(x)) for x in cells[2:]])))
    return tables


def standings(db, day, daily_refs=None):
    teamrows=csv_rows('球队对照表.csv')
    scoped={r['体彩teamId']:r for r in teamrows if r['本季范围']=='是'}
    slugs={r['体彩teamId']:r['Sportsmole编号（网址标识）'] for r in teamrows}
    # 奥斯汀参加西部，球探和本机 CSV 的同场已在非体彩球队表核实。
    for r in csv_rows('非体彩球队.csv'):
        if r['football-data名字']=='Austin FC':slugs[r['本地编号']]='austin-fc'
    extra=defaultdict(list)
    if daily_refs is None:
        ledger=[json.loads(x) for x in (ROOT/'本机/访问流水/Sportsmole.jsonl').read_text().splitlines()
                if day.isoformat() in x]
        # 只用于解释两个截点的差异，不将 12 月 9 日比赛追加到 2A 已赛库。
        from 同场核名 import titan_records
        clubs={}
        for team in teamrows+csv_rows('非体彩球队.csv'):
            for n in [team['球探名字'],*team['球探别名'].split('；')]:
                if n:clubs[n]=team.get('体彩teamId') or team['本地编号']
        before=ROOT/'快照/球探日历'/str(day)
        for match in titan_records(before, {r['中文名'] for r in csv_rows('赛事.csv')}):
            if match['date']!=str(day):continue
            x,y=match['score']
            for side,gf,ga in [('home',x,y),('away',y,x)]:
                extra[match['league'],clubs.get(match[side])].append((match['ref'],gf,ga))
    penalties=defaultdict(list)
    known_names={r['简称']:r['体彩teamId'] for r in teamrows}
    seen=set()
    for entry in csv_rows('处罚扣分.csv'):
        tid=known_names[entry['球队']]
        key=(entry['赛事'],entry['赛季'],tid)
        locator=(key,entry['哪天'],entry['依据链接'])
        points=int(entry['扣几分'])
        if locator in seen or points<=0:
            raise ValueError(f'处罚重复或分值无效 {locator}')
        seen.add(locator)
        if date.fromisoformat(entry['哪天'])<=day:
            penalties[key].append((points,dict(channel=entry['渠道'],url=entry['依据链接'],checked=entry['获取时间'])))
    out=[]
    for league in csv_rows('赛事.csv'):
        name=league['中文名']
        if daily_refs is None:
            ss=season(name,day.year)
            ext,meta=reference(name,day,league['Sportsmole代码'],ledger)
        else:
            from 历史来源 import season_for
            ss=season_for(name,day) if name!='日职' or day.month not in (7,) else season(name,day.year)
            raw=daily_refs.get(name,{})
            meta={k:raw[k] for k in ('url','checked','channel') if k in raw}
            ext=parse_reference(name,(ROOT/raw['快照']).read_text(errors='replace')) if '快照' in raw else {}
        games=list(db.execute('''SELECT m.比赛ID,开球日期,主队ID,客队ID,m.全场比分,s.原赛事
            FROM 比赛 m LEFT JOIN 比赛来源 s ON s.比赛ID=m.比赛ID AND s.渠道='球探'
            WHERE m.赛事=? AND m.赛季=? AND m.全场比分 IS NOT NULL
              AND (? OR m.开球日期<?) ORDER BY 开球日期,m.开球时间,m.比赛ID''',(league['leagueId'],ss,daily_refs is None,str(day))))
        active=defaultdict(list)
        groups={}
        for mid,dt,h,a,ft,label in games:
            if name in EUROPE and dt < f'{ss[:4]}-09-01':continue
            if name=='美职' and ss=='2026' and dt>'2026-11-08':continue  # 常规赛 30 队各 34 场，之后为季后赛。
            if name=='芬超' and ss=='2026' and label=='芬超' and dt>'2026-10-01':continue  # 跨级附加赛；常规阶段已结束。
            if name in ('芬超','韩职') and label in ('韩K联冠','韩K联降','芬超冠','芬超降'):
                groups[h]=groups[a]='Championship Round' if label.endswith('冠') else 'Relegation Round'
            x,y=map(int,ft.split(':'))
            active[h].append((mid,x,y));active[a].append((mid,y,x))
        values={}
        for tid,rows in active.items():
            wins=sum(x>y for _,x,y in rows); draws=sum(x==y for _,x,y in rows)
            gf=sum(x for _,x,y in rows);ga=sum(y for _,x,y in rows)
            values[tid]=dict(zip(KEYS,[len(rows),wins,draws,len(rows)-wins-draws,gf,ga,gf-ga,3*wins+draws-sum(n for n,_ in penalties[name,ss,tid])]))
            if name=='美职':groups[tid]=ext.get(slugs.get(tid),{}).get('组','分区待核')
        updated={tid:apply_extra(row,extra.get((name,tid),())) for tid,row in values.items()}
        for tid in set(scoped).intersection(active):
            v=values[tid];group=groups.get(tid,'积分榜')
            # 依本季已核的同分细则排序。尚需附加条件的并列保留区间。
            lo,hi=positions(name,tid,values,groups)
            ref=ext.get(slugs.get(tid));diff=[]
            if not ref:diff.append('同季榜无可核对行' if ext else '同季积分榜未提供有效行')
            else:
                diff=[f'{k}：库 {v[k]}，渠道 {ref[k]}' for k in KEYS if ref[k]!=v[k]]
                if not lo<=ref['排名']<=hi:diff.append(f'名次：库 {lo}～{hi}，渠道 {ref["排名"]}')
            reason=''
            sanction=[src for _,src in penalties[name,ss,tid]] or None
            extra_refs=[]
            if diff and not ref:
                reason='Sportsmole 同季榜无有效对应行，不能核实。'
            elif diff:
                more=extra.get((name,tid),[])
                extra_refs=[r[0] for r in more]
                new_lo,new_hi=positions(name,tid,updated,groups)
                reproduced=all(updated[tid][k]==ref[k] for k in KEYS) and new_lo<=ref['排名']<=new_hi
                if more and reproduced:
                    reason='渠道已计入北京时间 12 月 9 日凌晨完场，2A 库截至 12 月 8 日。'
                elif reproduced and all(v[k]==ref[k] for k in KEYS):
                    extra_refs=sorted({refid for (lg,_),matches in extra.items() if lg==name for refid,_,_ in matches})
                    reason='本队八项统计一致。同榜计入 12 月 9 日赛果后可复现渠道名次。'
                elif name in {'荷甲','荷乙'} and all(v[k]==ref[k] for k in KEYS):
                    def by_goals(row):
                        return row['积分'],row['净'],row['进']
                    rank=1+sum(by_goals(peer)>by_goals(updated[tid]) for peer in updated.values())
                    if rank==ref['排名']:
                        reason='荷兰职业联赛规程第 17 条在赛季中同分先比较失分。渠道本轮顺序可按同分先比净胜球复现，八项统计一致。'
                if not reason:
                    reason='存在未解释的同季数字差异，保留双方原值。'
            out.append(dict(球队ID=tid,球队=scoped[tid]['简称'],赛事=name,赛季=ss,分组=group,**v,
                            积分名次下界=lo,积分名次上界=hi,渠道榜=ref,差异=diff,原因=reason,跨日证据=extra_refs,处分来源=sanction,渠道来源=meta,
                            比赛依据=[x[0] for x in active[tid]]))
    return sorted(out,key=lambda r:(r['赛事'],r['分组'],r['积分名次下界'],r['球队ID']))


def report(db):
    """公开汇总和差异说明。逐场依据、完整渠道榜只留本机。"""
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='赛季积分榜'").fetchone():
        return {}
    day = db.execute('SELECT MAX(日期) FROM 赛季积分榜').fetchone()[0]
    rows = list(db.execute('''SELECT 赛事,球队,差异,原因,积分名次下界,积分名次上界,跨日证据
        FROM 赛季积分榜 WHERE 日期=? ORDER BY 赛事,分组,积分名次下界,球队''',(day,)))
    total = len(rows)
    absent = sum('无有效对应行' in r[3] for r in rows)
    changed = sum(bool(json.loads(r[2])) for r in rows) - absent
    lines = ['# 本季积分榜核对', '', f'核对日期为 {day}（北京时间）。共 {total} 个球队与赛事的组合。'
             f'可对照 {total-absent} 行，其中 {changed} 行有数字或名次差异。另有 {absent} 行缺同季渠道榜。', '',
             '库内从有效完场比分计算场、胜、平、负、进、失、净和积分。积分按胜场乘三加平场，再减去该赛事与赛季已生效的处罚分。欧战只计联赛阶段，美职只计常规赛并按东西部分区，芬超及韩职按争冠和保级分组。比较名次时使用同组全部参赛队，包含本地编号的对手。', '',
             '本次排序按已核实的同分规则逐项比较。美职和巴甲先比胜场，日职等先比净胜球，荷兰两级在赛季中先比失分。更细的排序条件尚缺时保留区间。'
             f'{sum(r[4]==r[5] for r in rows)} 行可从赛果排出单一名次，{sum(r[4]!=r[5] for r in rows)} 行保留区间。渠道名次另存于本机，未将它当作库算名次。'
             ' [荷兰足协职业联赛规程第 17 条](https://www.knvb.nl/downloads/bestand/18811/reglementen-betaald-voetbal-seizoen-2026-27#page=55)', '',
             '| 赛事 | 球队 | 差异 | 核对依据 |', '|---|---|---|---|']
    for league, club, raw, cause, lo, hi, evidence in rows:
        differences = json.loads(raw)
        if differences:
            lines.append(f'| {league} | {club} | {"；".join(differences)} | {cause} |')
    lines.extend(['', '完整逐行核对保存在本机日期整理表和数据库的“赛季积分榜”。每行可查渠道链接、北京时间、库内比赛编号，跨日场次及扣分公告另有定位。', ''])
    return {'积分榜核对.md':'\n'.join(lines)}
