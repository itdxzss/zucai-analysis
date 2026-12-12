"""在临时目录测试核差、修正和过期说明，重放旧日报。无网络、无业务写入。"""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from 公共 import ROOT,check_review,read
from 录入防错 import check,auto_risks,identity_risks
from 当日行复核 import sig

def expect_stop(day, records, folder):
    try:
        check(day,records,folder)
    except ValueError as e:
        if '张图与录入有差异' not in str(e):raise
    else:
        raise AssertionError('错误被放过')
    return read(folder/(day+'.json'))

def run():
    check_review()
    day='2026-11-18'
    im=dict(id='test',title='甲队，乙队',sha256='a'*64)
    p=dict(group='乙队',series='进球',sport='足球',raw='007 1、3球 + 005 让负',
           legs=[dict(number='007',main=[['TTG','1'],['TTG','3']],cover=[]),
                 dict(number='005',main=[['HHAD','负']],cover=[])],
           shown_stake=1000,shown_amount=3533)
    rec=dict(image=im,vision=dict(header='乙队 进球',today=['11月18日 | 007一三球/005让负 | 1000 | 3533']),review=dict(plans=[p]))
    assert not identity_risks('猴子','猴子 2.0','猴子俱乐部')
    assert identity_risks(im['title'],'乙队 进球','甲队')
    assert auto_risks(dict(p,series='单关'))
    assert auto_risks(dict(p,series='半全场'))
    assert auto_risks(dict(p,series='3串4'))
    assert auto_risks(dict(p,legs=[dict(number='007',main=[['HAD','平']],cover=[])]))
    assert sig(p)==sig(dict(p,legs=p['legs'][::-1],shown_amount=1200))
    with TemporaryDirectory() as tmp:
        base=Path(tmp)
        check(day,{'test':rec},base)
        assert not (base/(day+'.json')).exists()
        for n,change in enumerate(('group','lose_option','wrong_option','cover','amount','market')):
            r=deepcopy(rec)
            q=r['review']['plans'][0]
            if change=='group':q['group']='甲队'
            if change=='lose_option':q['legs'][0]['main'].pop()
            if change=='wrong_option':q['legs'][0]['main'][1][1]='2'
            if change=='cover':q['legs'][0]['cover'].append(q['legs'][0]['main'].pop())
            if change=='amount':q['shown_amount']=3033
            if change=='market':q['legs'][1]['main'][0][0]='HAD'
            folder=base/str(n)
            err=expect_stop(day,{'test':r},folder)
            code,=err
            r['review']['核差说明']={code:'仅回归测试，模拟已核原图'}
            check(day,{'test':r},folder)
            assert read(folder/(day+'.json'))[code]['状态']=='已核原图'
            q['shown_stake']=2000
            err=expect_stop(day,{'test':r},folder)
            assert len(err)==2 and err[code]['状态'].startswith('本轮未再触发')
            check(day,{'test':rec},folder)
            assert all(x['处理记录'][-1]['状态'].startswith('本轮未再触发') for x in read(folder/(day+'.json')).values())
        print('归属、漏项、错项、主防、金额、让球、旧说明失效和修订留痕通过')
        for n in range(14,18):
            d=f'2026-11-{n}'
            records={f.stem:read(f) for f in (ROOT/'日报'/d/'识图结果').glob('*.json')}
            if not records:raise ValueError('日报缺失 '+d)
            folder=base/'回放'
            try:check(d,records,folder)
            except ValueError as e:
                if '张图与录入有差异' not in str(e):raise
            path=folder/(d+'.json')
            issues=read(path) if path.exists() else {}
            print(d,len(records),'张次',len(issues),'条提示',sorted(x['图号'] for x in issues.values()))

if __name__=='__main__':run()
