"""解析 Sportsmole 的 Current Squad。外租、主教练和现役球员分别计数。"""
import json
import re
from 存量赛程 import clean, csv_rows, source


def squad(text):
    sections=re.split(r'<h2\b[^>]*>(.*?)</h2>',text,flags=re.S|re.I)
    for title,body in [('教练',sections[0]),*zip(sections[1::2],sections[2::2])]:
        group=clean(title)
        if group not in ('Current Squad','Out On Loan','教练'):continue
        for m in re.finditer(r'<a\b[^>]*href="(/people/[^"]+|)"[^>]*class="card\b[^"]*"[^>]*>(.*?)</a>',body,re.S):
            card=m[2]
            label=re.search(r'<div class="fw-semibold">(.*?)</div>',card,re.S)
            if not label:continue
            raw=clean(label[1].split('<span')[0])
            numbered=re.fullmatch(r'(\d+)\.(?:\s+(.*))?',raw)
            number,name=numbered.groups() if numbered else (None,raw or None)
            nation=re.search(r'<span class="small fw-normal text-muted ms-1">(.*?)</span>',label[1],re.S)
            detail=[clean(x) for x in re.findall(r'<div class="text-muted">(.*?)</div>',card,re.S)]
            position=detail[0].split(', Age:')[0] if detail else None
            if group=='教练' and 'Manager' not in (position or '') and position!='Head Coach':continue
            yield dict(姓名=name,球员页=m[1] or None,号码=number,国籍=clean(nation[1]) if nation else None,
                       位置=position,中文译名=None,出生日期=None,名单组=group,
                       变动='；'.join(detail[1:]) or None)


def team_records(scope,folder):
    coaches=[];players=[];profiles=[]
    league_codes={r['中文名']:r['Sportsmole代码'] for r in csv_rows('赛事.csv')}
    for t in scope:
        tid=t['体彩teamId']
        p=folder/'Sportsmole/名单'/(tid+'.html')
        meta=p.with_suffix('.meta.json'); orig=source(json.loads(meta.read_text())) if meta.exists() else None
        src=dict(channel='体彩官网',url=t['体彩来源'],checked=t['体彩获取时间'])
        stadium=None; stadium_src=None
        # 仅从原页的球队实体读主场；赛程中的 location 可能属于客场。
        texts=[(p,orig)]
        home=folder/'Sportsmole'/(tid+'.html')
        if home.exists():texts.append((home,source(json.loads(home.with_suffix('.meta.json').read_text()))))
        for page,info in texts:
            if not page.exists():continue
            for script in re.findall('<script[^>]+type="application/ld\\+json"[^>]*>(.*?)</script>',page.read_text(),re.S):
                try:obj=json.loads(script)
                except ValueError:continue
                if isinstance(obj,dict):obj=obj.get('mainEntity',obj)
                if isinstance(obj,dict) and obj.get('@type')=='SportsTeam':
                    place=obj.get('location',{})
                    if isinstance(place,dict) and place.get('name'):
                        stadium=place['name'];stadium_src=info
        current=0; unnamed=0; coach_list=[]
        if p.exists():
            for rec in squad(p.read_text()):
                if rec['名单组']=='教练':
                    coach_list.append(dict(球队ID=tid,姓名=rec['姓名'],国籍=rec['国籍'],上任日期=None,
                                           前任=None,离任日期=None,状态='待核',来源=orig))
                    continue
                if rec['名单组']=='Current Squad':
                    current+=1
                    unnamed+=int(not rec['姓名'])
                players.append(dict(球队ID=tid,**rec,状态='待核',来源=orig))
        if not orig:gap='无已核球队页，等 API-Football'
        elif not p.exists():gap='球队名单页无内容，等 API-Football'
        else:gap='名单页无对应字段，等 API-Football'
        checked=orig
        if not orig:
            code=league_codes.get(t['本赛季所属联赛'],'')
            league_page=folder/'Sportsmole/积分榜'/(code+'.meta.json')
            if league_page.exists():
                checked=dict(source(json.loads(league_page.read_text())),用途='仅为所属赛事的球队入口核查，未取得球队页')
        coaches.extend(coach_list or [dict(球队ID=tid,姓名=None,国籍=None,上任日期=None,前任=None,
                                          离任日期=None,状态=gap,来源=checked)])
        profiles.append(dict(球队ID=tid,中文全名=t['中文全名'],简称=t['简称'],城市=None,主场=stadium,
                             容量=None,纬度=None,经度=None,资料状态='等 API-Football',
                             一线队人数=current if p.exists() else None,未具名人数=unnamed if p.exists() else None,
                             名单状态=('待核' if current-unnamed>=18 else gap if current==0 else '具名不足18人，等 API-Football'),
                             来源=src,名单来源=checked,主场来源=stadium_src))
    return profiles,coaches,players
