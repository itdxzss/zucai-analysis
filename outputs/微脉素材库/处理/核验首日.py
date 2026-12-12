"""本机回归检查。只用首日原件，另用内存副本测试变更，不修改收单。"""
import csv, json, sys, sqlite3
from copy import deepcopy
from 公共 import OBS, ROOT, read, check_review
from 识图 import DAY, schedule
from 历史赛程 import index
from 去重 import merge, check_doc
from 口径 import markets_from_score, elig_of, judge_plan
from 取数 import live_plans, live_stats, coverage

def main():
    check_review()
    doc=read(OBS/'收单记录'/(DAY+'.json'))
    mids={n:m['mid'] for n,m in schedule(DAY).items()}
    check_doc(doc,set())
    plans=doc['plans']
    sample=next(p for p in plans if p['group']=='东升竞彩' and p['series']=='足球3.0')
    other=deepcopy(sample)
    other.update(id='test',images=['test.jpg'],shown_stake=50,shown_amount=160,odds=3.2)
    other['legs'].reverse()
    for leg in other['legs']:leg['main'].reverse()
    merged,issues=merge([sample,other],mids)
    assert len(merged)==1 and not issues and len(merged[0]['quotes'])==2
    assert len(merge([sample,dict(other,group='另一家')],mids)[0])==2
    for a,b in [(['HAD','胜'],['HAD','负']),(['HAD','胜'],['HHAD','胜']),
                (['CRS','2:1'],['CRS','1:2']),(['HAFU','平胜'],['HAFU','胜平'])]:
        orig,alt=deepcopy(sample),deepcopy(sample)
        orig['legs'][0]['main']=[a]
        alt['legs'][0]['main']=[b]
        assert len(merge([orig,alt],mids)[1])==2
    alt=deepcopy(sample)
    alt['legs'][0]['cover']=[alt['legs'][0]['main'].pop()]
    assert len(merge([sample,alt],mids)[1])==2
    assert elig_of('2026-11-13 20:00',['2026-11-13 20:00'])=='迟到'
    assert elig_of('2026-11-13 19:59',[None])=='时间待证'
    assert elig_of('2026-11-13 23:59',['2026-11-14 01:00'])=='赛前'
    actual=read(OBS/'赛果记录'/(DAY+'.json'))['results']
    official=index()
    assert len(actual)==len(mids)==11
    for m in doc['matches']:
        mid=m['mid']
        v=official[mid]
        r=actual[str(mid)]
        assert m['kickoff'] and r['ft']==v['sectionsNo999']
        derived=markets_from_score(v['sectionsNo1'],v['sectionsNo999'],m['line'])
        assert all(derived[k]==val for k,val in r['markets'].items()),(mid,r,derived)
        assert read(OBS/r['evidence'])['value']['oddsHistory']['matchId']==mid
    db=sqlite3.connect((OBS/'系统/方案.db').as_uri()+'?mode=ro',uri=True)
    db.row_factory=sqlite3.Row
    assert db.execute('pragma integrity_check').fetchone()[0]=='ok'
    assert not db.execute('pragma foreign_key_check').fetchall()
    stored=live_plans(db,date=DAY)
    assert len(stored)==len(plans)
    stats=live_stats(stored,1000)
    assert stats['decided']==0 and stats['hit_rate'] is None
    # 原帖回看有结果时，不能用现场收图的空值代替 0%。
    archived=stats['archive']
    judged=[p for p in stored if p['published'] < p['first_kickoff'] and p['basis']=='官方开奖'
            and p['verdict'] in ('命中','未中','仅防守')]
    assert archived['decided']==len(judged)
    assert archived['hits']==sum(p['verdict']=='命中' for p in judged)
    ali=live_stats([p for p in stored if p['source']=='阿里山'],1000)['archive']
    assert (ali['decided'],ali['hits'],ali['hit_rate'])==(1,0,0)
    assert live_stats([],1000)['archive']['hit_rate'] is None
    cov=coverage(db)
    # 同名 3.0 在不同来源中各自保留。
    for group in ('红豆','单刀','狼图腾'):
        assert cov[group]['series']['3.0'][DAY]['status']=='历史原帖'
    # 独立按逐玩法官方中奖项再判整单，与库里核对。
    lookup={r['id']:r for r in stored}
    for p in plans:
        vs=[]
        for leg in p['legs']:
            res=actual[str(mids[leg['number']])]
            def any_hit(opts):return any(res['markets'][k]==v for k,v in opts)
            vs.append('命中' if any_hit(leg['main']) else ('仅防守' if any_hit(leg['cover']) else '未中'))
        verdict='未中' if '未中' in vs else ('仅防守' if '仅防守' in vs else '命中')
        if p.get('minimum_hits'):
            verdict='命中' if vs.count('命中')>=p['minimum_hits'] else '未中'
        assert lookup[p['id']]['verdict']==verdict
    assert judge_plan(['命中','命中','未中'],2)=='命中'
    assert judge_plan(['命中','命中','未中'])=='未中'
    import 篮球
    b=read(OBS/'篮球记录'/(DAY+'.json'))
    games,_=篮球.fixtures(DAY,b['timing'])
    assert len(games)==14 and len(b['rows'])==db.execute('SELECT count(*) FROM basketball_records WHERE report_date=?',(DAY,)).fetchone()[0]
    assert b['timing']['sha256']==next(x['sha256'] for x in doc['images'] if x['id']==b['timing']['image_id'])
    seen=set()
    for p in b['rows']:
        key=(p['group'],p['subseries'],tuple(sorted((l['mid'],l['selection']) for l in p['legs'])))
        assert key not in seen and p['received'] is None
        seen.add(key)
        vs=[篮球.settle(l,games[l['number']])[0] for l in p['legs']]
        assert p['verdict']==('待核对' if None in vs or p.get('conflict') else '命中' if all(vs) else '未中')
        assert p['post_elig']==elig_of(p['published'],[games[l['number']]['kickoff'] for l in p['legs']])
    print('篮球赛果及分表核对通过',len(games),'场',len(b['rows']),'条')
    folder=ROOT/'日报'/DAY
    def lines(name):
        with (folder/name).open(encoding='utf-8-sig') as f:return list(csv.DictReader(f))
    a=lines('原待核逐图处理.csv')
    assert len(a)==len({r['图号'] for r in a})==211
    assert {r['原图编号'] for r in lines('待人工.csv')}=={r['图号'] for r in a if r['现在状态']=='待人工'}
    assert not lines('待人工.csv') and len(b['rows'])==49
    skipped={row['原图编号'] for row in lines('已跳过.csv')}
    assert skipped=={'279948821_06','280024071_06','280104944_01'}
    assert all(not skipped.intersection(p['images']) for p in plans+b['rows'])
    assert len(lines('汇总逐项查重.csv'))==144
    groups=[set(p['images']) for p in plans+b['rows']]
    for row in lines('实票查重.csv'):
        assert sum({row['票面图号'],row['原表图号']}<=s for s in groups)==1
    print('211张逐图处理、汇总逐项及实票关联通过')
    print('通过金额变化、选项和主防变化、同名系列、时效、SQLite 完整性、11 场比分及逐玩法回算',len(plans),'单')

if __name__=='__main__':main()
