"""按球队、具体比赛和球员核对赛前伤停。保留每个渠道的用词及判断。"""
import json
import re
import unicodedata
from collections import defaultdict
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from 存量赛程 import clean, source

GERMAN = dict(zip('Hamburg Schalke Dortmund Augsburg Stuttgart Union Cologne Leipzig Paderborn Elversberg Gladbach Frankfurt Mainz Freiburg Hoffenheim Bayern Bremen Leverkusen'.split(),
                  '汉堡 沙尔克04 多特蒙德 奥格斯堡 斯图加特 柏林联合 科隆 RB莱比锡 帕德博恩 埃尔沃斯贝格 门兴格拉德巴赫 法兰克福 美因茨 弗赖堡 霍芬海姆 拜仁慕尼黑 云达不莱梅 勒沃库森'.split()))
UEFA = {'Real Betis':'皇家贝蒂斯','Como':'科莫','Slovan Bratislava':'布拉迪斯拉发','Shakhtar':'顿涅茨克矿工',
        'Arsenal':'阿森纳','Real Madrid':'皇家马德里','Dortmund':'多特蒙德','Inter':'国际米兰',
        'LASK':'LASK林茨','Fenerbahçe':'费内巴切','Liverpool':'利物浦','Porto':'波尔图',
        'PSV':'埃因霍温','Atleti':'马德里竞技','Atlético de Madrid':'马德里竞技','Lens':'朗斯','Bodø/Glimt':'博德闪耀','Stuttgart':'斯图加特','Lille':'里尔'}
EPL={'BHA':'布莱顿','FUL':'富勒姆','LIV':'利物浦','NEW':'纽卡斯尔联','SUN':'桑德兰'}
FRANCE=dict(zip('AJA TFC PSG PFC SCO RCSA SB29 ESTAC HAC LMFC OGCN RCL FCL LOSC SRFC ASM OL OM'.split(),
                '欧塞尔 图卢兹 巴黎圣日耳曼 巴黎FC 昂热 斯特拉斯堡 布雷斯特 特鲁瓦 勒阿弗尔 勒芒 尼斯 朗斯 洛里昂 里尔 雷恩 摩纳哥 里昂 马赛'.split()))


def normalized(name):
    return ' '.join(''.join(c for c in unicodedata.normalize('NFKD',name.casefold())
                            if not unicodedata.combining(c)).replace('ø','o').split())


def read_meta(p):
    return source(json.loads(p.with_suffix('.meta.json').read_text()))

def same_name(full, short):
    full,short=normalized(full),normalized(short)
    if full==short or full.endswith(' '+short):
        return True
    first,sep,last=short.partition('. ')
    return bool(sep and len(first)==1 and full.startswith(first) and full.endswith(' '+last))


def injury_record(tid, mid, g):
    states={i['情况'] for i in g};sites={i['来源']['channel'] for i in g}
    status='冲突' if len(states)>1 else '确认' if len(sites)>1 else '待核'
    reasons=list(dict.fromkeys(i['原因'] for i in g if i['原因']))
    starts=[m[1] for s in reasons if (m:=re.search('自([^，。]+?)起',s))]
    returns=list(dict.fromkeys(i['预计复出'] for i in g if i['预计复出']))
    return dict(球队ID=tid,比赛标识=mid,球员=g[0]['姓名'],核对状态=status,
                        情况=next(iter(states)) if len(states)==1 else None,
                        原因='；'.join(reasons) or None,开始日期='；'.join(starts) or None,
                        预计复出='；'.join(returns) or None,各家记录=g)


def injuries(scope,games,folder,review):
    asof=datetime.fromisoformat(read_meta(folder/'球探'/('Next_'+folder.name.replace('-','')+'.htm'))['checked'])
    upcoming={g['比赛标识']:g for g in games if g['状态']!='已赛' and asof<=datetime.fromisoformat(g['开球时间'])<asof+timedelta(days=7)}
    teams={r['体彩teamId'] for r in scope}
    slugs={r['体彩teamId']:r['Sportsmole编号（网址标识）'] for r in scope}
    checks=defaultdict(list);facts=defaultdict(list)
    def record(mid,side,n,reason,state,src,back=None):
        tid=upcoming[mid][side+'ID']
        if tid in teams:facts[mid,tid].append(dict(姓名=n,情况=state,原因=reason or None,预计复出=back or None,来源=src))
    def verified(mid,side,src):
        tid=upcoming[mid][side+'ID']
        if tid in teams and src not in checks[mid,tid]:checks[mid,tid].append(src)
    def pair(league,team):
        hits=[(m,side) for m,g in upcoming.items() if g['赛事']==league for side in ('主队','客队') if g[side]==team]
        if len(hits)!=1:raise ValueError(f'{league} {team} 官网页场次不唯一：{hits}')
        return hits[0]
    directory=folder/'Sportsmole/赛前稿'
    previews={}
    for p in sorted(directory.glob('*.html')):
        mid=p.stem
        if mid not in upcoming:raise ValueError(f'赛前稿不在七天范围：{mid}')
        s=p.read_text()
        raw=re.search(r'<div class="date">([^<]+)</div>',s)
        if not raw:raise ValueError(f'赛前稿缺比赛日期：{mid}')
        local=raw[1].replace('. ', ' ').replace('.','').strip()
        for fmt in ('%b %d, %Y %I%M%p','%b %d, %Y %I%p'):
            try:dt=datetime.strptime(local,fmt).replace(tzinfo=ZoneInfo('Europe/London'));break
            except ValueError:continue
        else:raise ValueError(f'无法匹配比赛日期：{mid} {raw[1]}')
        if abs((dt-datetime.fromisoformat(upcoming[mid]['开球时间'])).total_seconds())>3600:
            raise ValueError(f'赛前稿开球与球探不符：{mid} {raw[1]}')
        clubs=re.findall(r'<div class="team-title">\s*<a href="/football/([^"/]+)/">',s)
        if len(clubs)<2:raise ValueError(f'赛前稿缺主客队标识：{mid}')
        for side,club in zip(('主队','客队'),clubs[:2]):
            expected=slugs.get(upcoming[mid][side+'ID'])
            if expected and expected.casefold()!=club.casefold():
                raise ValueError(f'赛前稿球队不符：{mid} {expected} / {club}')
        previews[mid]=read_meta(p)
        for side in ('主队','客队'):verified(mid,side,previews[mid])
    for line in review.read_text().splitlines():
        if not line or line.startswith('#'):continue
        ref,side,state,body=line.split(' ',3);mid='QT'+ref
        for item in body.split(';'):
            name,why,back=(item.split('/')+['',''])[:3]
            record(mid,{'H':'主队','A':'客队'}[side],name,why,state,previews[mid],back)
    def listed(mid,side,items,state,src):
        for name,why in re.findall(r'([^,()]+?)\s*\(([^()]+)\)',items):
            record(mid,side,name.strip(),why.strip(),state,src)

    p=folder/'欧足联官网/伤停.html'
    if p.exists():
        section=p.read_text().split('Wednesday 9 December</b></h3>')[1].split('<h3>')[0];src=read_meta(p)
        for para in re.findall(r'<p>(.*?)</p>',section,re.S):
            bits=[clean(s).strip('\ufeff ') for s in re.split(r'<br\s*/?>',para)]
            if len(bits)<3 or not bits[1].startswith('Out'):continue
            team=bits[0].split(':')[0].strip()
            mid,side=pair('欧冠',UEFA[team]); verified(mid,side,src)
            for bit in bits[1:]:
                label,_,body=bit.partition(':')
                if label.strip() in ('Out','Doubtful'):listed(mid,side,body,'缺阵' if label.strip()=='Out' else '存疑',src)
    p=folder/'德甲官网/伤停.html'
    if p.exists():
        body=json.loads(re.search(r'"articleBody"\s*:\s*("(?:(?:\\.)|[^"\\])*")',p.read_text(),re.S)[1]);src=read_meta(p)
        for line in body.splitlines():
            if 'Out:' not in line:continue
            mid,side=pair('德甲',GERMAN[line.split(':')[0]])
            verified(mid,side,src)
            listed(mid,side,line.split('Out:')[1].split('Doubtful:')[0],'缺阵',src)
            listed(mid,side,line.split('Doubtful:')[1].split('Coach:')[0],'存疑',src)
    p=folder/'英超官网/4425344.html'
    if p.exists():
        src=read_meta(p)
        for m,g in upcoming.items():
            if g['赛事']=='英超':
                for side in ('主队','客队'):
                    verified(m,side,src)
                    verified(m,side,read_meta(folder/'英超官网/latest-player-injuries.html'))
        table=re.search('<table.*?</table>',p.read_text(),re.S)[0]
        for row in re.findall(r'<tr\b[^>]*>(.*?)</tr>',table,re.S):
            cells=[clean(x) for x in re.findall(r'<t[dh]\b[^>]*>(.*?)</t[dh]>',row,re.S)]
            if len(cells)==4 and cells[-1]=='GW15':
                mid,side=pair('英超',EPL[cells[1]]);record(mid,side,cells[0],'联赛第15轮停赛','缺阵',src)
    # 利物浦欧冠稿明确提及另两名球员的英超停赛。
    if 'QT3073117' in previews:
        mid,side=pair('英超','利物浦')
        for name in ('Alexis Mac Allister','Bradley Barcola'):
            record(mid,side,name,'联赛停赛','缺阵',previews['QT3073117'])
            verified(mid,side,previews['QT3073117'])
    p=folder/'意甲官网/停赛.html'
    if p.exists() and 'due giornate Kolo Muani (Juventus)' in clean(p.read_text()):
        mid,side=pair('意甲','尤文图斯')
        for src in [read_meta(p),*([previews['QT3073733']] if 'QT3073733' in previews else [])]:
            record(mid,side,'Randal Kolo Muani','意甲停赛两轮，本场为第二轮','缺阵',src)
            verified(mid,side,src)
    p=folder/'法甲官网/第14轮.html'
    if p.exists():
        src=read_meta(p)
        for para in re.findall(r'<p\b[^>]*>(.*?)</p>',p.read_text(),re.S):
            line=clean(para)
            club=line.partition('→')[0].strip()
            if club in FRANCE:
                mid,side=pair('法甲',FRANCE[club])
                verified(mid,side,src)
            elif line.startswith(('🔴','❔')):
                for mark,body in re.findall(r'([🔴❔])\w+\s*:\s*([^🔴❔🟢]+)',line):
                    state='缺阵' if mark=='🔴' else '存疑'
                    for item in body.split(','):
                        name,_,why=item.strip().partition(' (')
                        record(mid,side,name,why.rstrip(')') or None,state,src)
        discipline=folder/'法甲官网/本轮核查.html'
        if discipline.exists():
            for team,player in [('欧塞尔','Axel Tuanzebe'),('勒阿弗尔','Mbwana Samatta')]:
                mid,side=pair('法甲',team)
                src=read_meta(discipline)
                verified(mid,side,src)
                record(mid,side,player,'联赛停赛两场','缺阵',src)
    p=folder/'澳超官网/本轮核查.html'
    if p.exists():
        for mid,g in upcoming.items():
            if g['赛事']=='澳超':
                for side in ('主队','客队'):verified(mid,side,read_meta(p))
    p=folder/'日职官网/停赛.html'
    if p.exists():
        clubs={'鹿島':'鹿岛鹿角','水戸':'水户蜀葵','京都':'京都不死鸟','Ｃ大阪':'大阪樱花','広島':'广岛三箭'}
        src=read_meta(p)
        for row in re.findall(r'<tr\b[^>]*>(.*?)</tr>',p.read_text(),re.S):
            cells=[clean(x) for x in re.findall(r'<td[^>]*>(.*?)</td>',row,re.S)]
            if len(cells)!=5 or not cells[3].startswith('J1('):continue
            for mid,g in upcoming.items():
                if g['赛事']!='日职' or g['开球日期'][5:].replace('-','/') not in cells[4]:continue
                for side in ('主队','客队'):
                    verified(mid,side,src)
                    if g[side]==clubs.get(cells[1]):
                        record(mid,side,cells[0],f'J1 第19轮停赛，公告代码 {cells[3]}','缺阵',src)
    for division,club in [('东部决赛','新英格兰革命'),('西部决赛','圣路易斯城')]:
        p=folder/'美职官网'/(division+'.html')
        if p.exists():
            mid,side=pair('美职',club)
            src=read_meta(p)
            for team_side in ('主队','客队'):verified(mid,team_side,src)
            if division=='西部决赛' and 'injured DP Carlo Holse' in clean(p.read_text()):
                record(mid,side,'Carlo Holse','报道为伤员，未说明是否缺席本场','出场未明',src)
    details=[]
    alias_page=folder/'法甲官网/欧塞尔球员核名.html'
    alias_source=None
    if alias_page.exists() and 'formerly known as Danny Loader' in clean(alias_page.read_text()):
        alias_source=read_meta(alias_page)
    for (mid,tid),items in facts.items():
        groups=[]
        for item in sorted(items,key=lambda x:-len(x['姓名'])):
            lookup_name=item['姓名']
            if mid=='QT2995426' and lookup_name=='Namaso' and alias_source:
                lookup_name='Danny Loader'
                item['核名依据']=alias_source
            candidates=[g for g in groups if same_name(g[0]['姓名'],lookup_name)]
            if len(candidates)==1:candidates[0].append(item)
            else:groups.append([item])
        for g in groups:
            details.append(injury_record(tid,mid,g))
    calendar_sources=[read_meta(p) for p in sorted((folder/'球探').glob('Next_*.htm'))
                      if folder.name.replace('-','')<=p.stem[5:]<=(asof+timedelta(days=7)).strftime('%Y%m%d')]
    summary=[]
    for tid in sorted(teams):
        entries=[]
        for mid,g in upcoming.items():
            if tid not in (g['主队ID'],g['客队ID']):continue
            sources=list(checks[mid,tid])
            if mid not in previews:sources.append(read_meta(folder/'Sportsmole/文章目录.xml'))
            entries.append(dict(比赛标识=mid,赛程来源=g['来源'],检查来源=sources,
                                赛前稿='已查' if mid in previews else '目录中未查到本场赛前稿'))
        details_count=sum(1 for r in details if r['球队ID']==tid)
        summary.append(dict(球队ID=tid,七天场次=len(entries),逐场核查=entries,伤停条目=details_count,
                            状态='见逐人记录' if details_count else '未查到，等 API-Football',
                            依据=dict(说明='按球探已公布赛程查未来七天' if entries else '七天内球探已公布的范围内无比赛',
                                      赛程页=calendar_sources)))
    return summary,sorted(details,key=lambda x:(x['比赛标识'],x['球队ID'],x['球员']))
