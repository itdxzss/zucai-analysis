"""按前一天实有的图逐单对照。后发末栏只作回报，不补单、改选或判奖。"""
from collections import defaultdict, Counter
from pathlib import Path
from 公共 import OBS, read
import 篮球


def compare(prior, day, files, report, folder, write):
    import 取数, 导入
    yesterday=prior["date"]
    with 导入.connect() as con:
        data=取数.day_view(con,yesterday)
    stored={p['id']:p for p in data['plans']}
    matches={m['number']:m for m in data['matches']}
    ball=OBS/"篮球记录"/(yesterday+".json")
    archive=read(ball) if ball.is_file() else {"rows":[]}
    if archive["rows"]:
        games,_=篮球.fixtures(yesterday,archive['timing'])
        for p in archive['rows']:
            outcomes=[篮球.settle(l,games[l['number']])[0] for l in p['legs']]
            result='待核对' if None in outcomes or p.get('conflict') else '命中' if all(outcomes) else '未中'
            if result!=p['verdict'] or any(l['score']!=games[l['number']]['score'] for l in p['legs']):
                raise ValueError('前日篮球回执与判定不一致 '+p['id'])
    evidence=defaultdict(list)
    photos={Path(r['图片文件名']).stem:r for r in files}
    plans=prior['plans']+archive['rows']
    by_id={p['id']:p for p in plans}
    for key,r in (read(report) if report.is_file() else {}).items():
        if r['previous_day']!=yesterday:continue
        image=r.get('image_id',key)
        p=by_id[r['previous']]
        if r['sha256']!=photos[image]['SHA-256'] or p['sport']!=r.get('sport','足球'):
            raise ValueError('前日回报证据冲突 '+image)
        evidence[p['id']].append((image,r))
    out=[]
    for p in plans:
        proof=sorted(evidence[p['id']],key=lambda z:(photos[z[0]]['发布时间（北京时间）'],z[0]))
        current=[r for _,r in proof if not r.get('superseded_by')]
        grades={r.get('self_grade') for r in current if r.get('self_grade')}
        reported=next(iter(grades)) if len(grades)==1 else ''
        if p['sport']=='篮球':
            row=p
            detail=[' '.join([l['number'],l['score'],l['verdict']]) for l in p['legs']]
        else:
            row=stored[p['id']]
            detail=[]
            for leg in p['legs']:
                n=leg['number']
                m=matches[n]
                keys=sorted({key for key,val in leg['main']+leg['cover']})
                detail.append(' '.join([n,m['home']+'-'+m['away'],m['off_ft'] or m['state'] or '待开奖',
                             *(key+'='+str(m[key.lower()] or '待核') for key in keys)]))
            if row['basis']!='官方开奖' and row['verdict'] in ('命中','仅防守','未中'):
                raise ValueError('前日缺少体彩开奖依据 '+p['id'])
        if not current:status='未见可对应的回报'
        elif any(''.join(r.get('reported_raw',p['raw']).split())!=''.join(p['raw'].split()) for r in current):status='选号待核'
        elif len(grades)>1:status='回报有冲突'
        elif not reported:status='对方尚未标明'
        elif row['verdict'] not in ('命中','仅防守','未中'):status='官方待核'
        else:status='一致' if row['verdict']==reported else '不一致'
        out.append([p['sport'],p['group'],p.get('subseries',p['series']),p['id'],p['published'],p['raw'],
                    row['post_elig'],' / '.join(detail),row['verdict'],' / '.join(i for i,r in proof),
                    ' / '.join(str(r.get('printed') or '') for i,r in proof),reported,status,
                    ' '.join(dict.fromkeys(r['note'] for _,r in proof if r.get('note')))])
    write(folder/'前日逐单核对.csv',['项目','家','系列','前日原单','发帖时间','原单选号','时效','体彩逐场开奖',
        '官方核定','回报图号','末栏原字','自报判读','对比','说明'],out)
    print('前日逐单核对',yesterday,len(out),Counter(r[12] for r in out),flush=True)

