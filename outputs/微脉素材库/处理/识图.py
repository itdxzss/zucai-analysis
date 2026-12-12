"""佳佳素材本机识图与历史核验。默认仅处理 11 月 13 日。"""
import argparse, csv, fcntl, gzip, hashlib, io, json, os, re, subprocess, sys
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path
from 公共 import ROOT, OBS, LOCAL, check_review, dump, read, save
from 历史赛程 import schedule, BASE
from 读当日行 import candidate, flat
import 离线读图
import 录入防错
sys.path.insert(0, str(OBS/'系统'))
from 去重 import merge, check_doc, near_pairs

DAY="2026-11-13"
REVIEW=ROOT/'处理/核图'
LEDGER=OBS/'收单记录'
PUBLISHED='发布时间（北京时间）'


def write_csv(path, header, rows):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(header)
    for row in rows:
        writer.writerow(["'" + v if isinstance(v, str) and v.startswith(("=", "+", "-", "@")) else v for v in row])
    save(path, stream.getvalue().encode("utf-8-sig"))


def checksum(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def normalize(number, day):
    wd = date.fromisoformat(day).isoweekday()
    prefix = "周" + "一二三四五六日"[wd-1]
    s = (number or "").strip().removeprefix(prefix)
    if re.fullmatch(f"{wd}[0-9]{{3}}", s):
        return s[1:]
    return s.zfill(3) if re.fullmatch("[0-9]{1,3}", s) else None


def validate(plan, published, matches, known):
    problems = list(plan["unclear"])
    if plan["group"] not in known:
        problems.append("新家名或未确认家名")
    if not plan["series"] or not plan["raw"].strip():
        problems.append("系列或原文缺失")
    if plan["sport"] != "足球":
        problems.append("需独立核对篮球或未知项目赛程")
    if not plan["legs"]:
        problems.append("无可核实的腿")
    for leg in plan["legs"]:
        n = normalize(leg["number"], published[:10])
        m = matches.get(n) if plan["sport"] == "足球" else None
        if not m:
            problems.append(f"体彩当日场次未匹配 {leg['number']}")
        elif m["kickoff"]:
            if published >= m["kickoff"]:
                problems.append(f"{n} 发布时间未早于开球")
        else:
            problems.append(f"{n} 开球时刻待核")
        if any(not 1 < value <= 1000 for value in leg.get("option_odds",{}).values()):
            problems.append("选项赔率异常")
        if not leg["selection"] or not leg["main"]:
            problems.append("主选缺失")
        patterns = {"HAD": "[胜平负]", "HHAD": "[胜平负]", "HAFU": "[胜平负]{2}",
                    "TTG": r"[0-6]|7\+", "CRS": r"\d+:\d+|[胜平负]其他"}
        for pair in leg["main"] + leg["cover"]:
            if len(pair) != 2 or pair[0] not in patterns or not re.fullmatch(patterns[pair[0]], pair[1]):
                problems.append("玩法或选项不完整")
        if leg["odds"] is not None and not 1 < leg["odds"] <= 1000:
            problems.append("单腿赔率异常")
    stake, amount, odds = plan["shown_stake"], plan["shown_amount"], plan["odds"]
    if stake is None or stake <= 0:
        problems.append("投入缺失或异常")
    ratio = amount/stake if stake and stake > 0 and amount is not None else None
    if odds is None and ratio is None:
        problems.append("缺少有效赔率或返还金额")
    for value in [odds, ratio]:
        if value is not None and not 1 < value <= 1000:
            problems.append("赔率超出复核范围 (1,1000]")
    if odds and ratio and abs(odds - ratio) > max(.02, odds*.01):
        problems.append("赔率和投入返还比不符")
    return sorted(set(problems))


def material(day):
    folder = ROOT / "原图" / day
    manifest = folder / "清单.csv"
    with manifest.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows or any(not r["发布时间（北京时间）"].startswith(day+" ") for r in rows):
        raise ValueError("清单日期或内容异常")
    files = [r for r in rows if r["图片文件名"]]
    if day == DAY and (len(files), len({r["帖子编号"] for r in rows})) != (652, 169):
        raise ValueError("首日附件或帖数与验收值不符")
    seen = set()
    for r in files:
        name = r["图片文件名"]
        if not re.fullmatch(r"[0-9]+_[0-9]+\.(jpg|png|gif|webp)", name) or name in seen:
            raise ValueError("图片文件名异常")
        seen.add(name)
        if checksum(folder/name) != r["SHA-256"]:
            raise ValueError("本地图片校验失败 "+name)
    report = ROOT / "日报" / day
    save(report / "清单.csv", manifest.read_bytes())
    samples = report / "抽查图"
    expected = sorted(files, key=lambda r:(r["SHA-256"], r["图片文件名"]))[:10]
    for r in expected:
        name = r["图片文件名"]
        save(samples/name, (folder/name).read_bytes())
    if {p.name for p in samples.iterdir()} != {r["图片文件名"] for r in expected}:
        raise ValueError("抽查图目录中存在额外文件")
    return rows, files, report



def previous(day):
    return [read(p) for p in sorted(LEDGER.glob('????-??-??.json')) if p.stem<day]

def official(days,online=False):
    """先核对所有历史缺项。官方回执在本机解压后交独立系统再次核对编号和两队。"""
    if not days:return
    check_review()
    cmd=[sys.executable,'-B',str(OBS/'维护/核对赛果.py'),*days]
    if online:
        subprocess.run(cmd+['--复查已开奖'],check=True)
    else:
        folder=LOCAL/'开奖输入'
        for day in days:
            for match in read(LEDGER/(day+'.json'))['matches']:
                mid=match['mid']
                gz=BASE/'逐场开奖'/f'{mid}.json.gz'
                if not gz.exists():continue
                dest=folder/f'fixed-{mid}.json'
                raw=gzip.decompress(gz.read_bytes())
                if not dest.exists() or dest.read_bytes()!=raw:
                    save(dest,raw)
                    os.utime(dest,(gz.stat().st_mtime,gz.stat().st_mtime))
        subprocess.run(cmd+['--快照目录',str(folder),'--复查已开奖'],check=True)

def update():
    subprocess.run([sys.executable,'-B',str(OBS/'系统/每日更新.py'),'--不联网','--不刷新表格'],check=True)

def project(day,files,prior,*,save_basketball=False):
    stamp=checksum(离线读图.SRC)
    matches=schedule(day)
    if not matches:raise ValueError('体彩赛程缺失')
    mfile=REVIEW/(day+'.json')
    fixed=read(mfile) if mfile.is_file() else {}
    annotated={v['sha256']:v for v in fixed.values()}
    previous_hashes={i['sha256']:(d['date'],i['id']) for d in prior for i in d['images'] if i.get('sha256')}
    known={p['group'] for d in prior for p in d['plans']}
    confirmed={p['group'] for f in fixed.values() for p in f['plans']}
    prior_series={(p['group'],p['series']) for d in prior for p in d['plans']}
    records,plans,images,seen={},[],{},{}
    batch=sorted(files,key=lambda r:(r[PUBLISHED],r['图片文件名']))
    for r in batch:
        key=Path(r['图片文件名']).stem
        if key in fixed and fixed[key]['sha256']!=r['SHA-256']:raise ValueError('人工核图与原件不一致 '+key)
    if set(fixed)-{Path(r['图片文件名']).stem for r in files}:raise ValueError('多出未知核图记录')
    # 表头和帖子标题都曾经原图确认且只有一个映射，才可在后续日期沿用。
    aliases=defaultdict(set)
    for d in prior:
        for i in d['images']:
            if i.get('header') and i.get('series') and i.get('confirmed'):
                aliases[i['title'],flat(i['header'])].add((i['group'],i['series']))
    for r in batch:
        h=r['SHA-256']
        fn=r['图片文件名']
        k=Path(fn).stem
        pub=r[PUBLISHED]
        im=images[k]=dict(id=k,group=None,series=None,path=f'原图/{day}/{fn}',title=r['标题'],
                          post_id=r['帖子编号'],received=None,published=pub,sha256=h,duplicate_of=seen.get(h))
        record=records[k]=dict(image=im,engine='macOS Vision',version=stamp,accepted=[],issues=[],status='待人工')
        if h in seen:
            orig=images[seen[h]]
            im.update(group=orig['group'],series=orig['series'])
            record.update(status='原图重复',reference=orig['id'])
            for p in plans:
                if orig['id'] in p['images']:p['images'].append(k)
            continue
        seen[h]=k
        if h in previous_hashes:
            record.update(status='旧图重发',reference=list(previous_hashes[h]))
            continue
        cache=LOCAL/'本机识图'/day/(h+'.json')
        raw=read(cache) if cache.exists() else {}
        if raw.get('version')!=stamp or raw.get('sha256')!=h:raise ValueError('缺少本机识图 '+k)
        result,reasons=candidate(raw['lines'],day)
        record['vision']=result
        im['header']=result['header']
        decision=annotated.get(h)
        if decision and decision.get('same_image_content'):
            first=decision['same_image_content']
            if first not in records or first==k or decision['plans']:
                raise ValueError('换图回指不符 '+k)
            original=records[first]['image']
            im.update(group=original['group'],series=original['series'])
            for p in plans:
                if first in p['images']:p['images'].append(k)
            record.update(status='同内容重发',reference=first,review=decision)
            continue
        if decision:
            im['confirmed']=True
            record['review']=decision
            choices=decision['plans']
            if decision.get('skip_reason'):
                if choices or decision.get('basketball'):raise ValueError('已跳过的图片不参与收单')
                record.update(status='已跳过',issues=[decision['skip_reason']])
                continue
            if decision.get('basketball'):
                if choices:raise ValueError('混合项目需逐项登记')
                im.update(group=decision['basketball']['group'],series='篮球')
                continue
            # 当期有疑点不入单，图上能辨认的前日回报仍按原家名核对。
            if decision.get('pending') and not choices and decision.get('reviewed_group'):
                im.update(group=decision['reviewed_group'],series=decision.get('reviewed_series'))
            if not choices and decision.get('no_plan_reason'):
                record.update(status='无当日方案')
                continue
            if not choices and (decision.get('sweep') or decision.get('summary')):
                record.update(status='扫盘留档' if decision.get('sweep') else '汇总对照')
                continue
            reasons=[] if choices else [decision.get('pending') or '未给出复核结论']
        else:
            confidence=aliases[r['标题'],flat(im['header'])]
            choices=[]
            if len(confidence)!=1:
                reasons.append('家与系列待看原图')
            if result['plan'] and len(confidence)==1:
                g,se=next(iter(confidence))
                choices=[dict(result['plan'],group=g,series=se)]
                if flat(g) not in flat(im['header']) or flat(se) not in flat(im['header']):
                    reasons.append('表头不完整')
                if day>=录入防错.START:
                    reasons.extend(录入防错.auto_risks(choices[0]))
        proposed=[]
        for j,c in enumerate(choices):
            p=dict(c,id=k if len(choices)==1 else f'{k}-{j+1}',images=[k],received=None,published=pub,
                   received_evidence='微脉原帖时间，历史补采',collection='历史原帖')
            checks=validate(p,pub,matches,known|confirmed)
            if decision:
                # 已逐图核过场号、玩法、主防的，单独记录报价问题，不从金额猜选项。
                amounts=[msg for msg in checks if any(t in msg for t in ('赔率','投入','返还'))]
                if amounts:
                    p['amount_notes']=amounts
                    record['amount_notes']=amounts
                late=[msg for msg in checks if msg.endswith('发布时间未早于开球')]
                if late and decision.get('archive_late'):
                    p['timing_notes']=late
                    checks=[msg for msg in checks if msg not in late]
                checks=[msg for msg in checks if msg not in amounts]
            reasons+=checks
            if re.search('更正|改推|改单|作废|以此为准',r['标题']+p['raw']):
                other=(decision or {}).get('same_as')
                compare=fixed.get(other,{}).get('plans',[])
                pair,conflict=merge([p,*[dict(x,id=other,images=[other]) for x in compare]],{n:m['mid'] for n,m in matches.items()}) if not reasons else ([],[])
                if len(compare)!=1 or len(pair)!=1 or conflict:
                    old=(decision or {}).get('replaces')
                    if old and old in records and fixed.get(old,{}).get('superseded_by')==k and not compare and not fixed[old]['plans']:
                        p['replaces']=old
                    elif (not old and not other and len(choices)==1
                          and isinstance((decision or {}).get('revision_first'),str)
                          and decision['revision_first'].strip() and '以此为准' in r['标题']
                          and p['group'] in r['标题']
                          and not any((q.get('group'),q.get('series'))==(p['group'],p['series'])
                                      for key in records if key!=k
                                      for name in ('plans','superseded_choices','uncertain_choices')
                                      for q in fixed.get(key,{}).get(name,[]))):
                        # 仅有明示版本时按这条帖子的时间记，不能回填更早的时间。
                        p['revision_first']=decision['revision_first']
                    elif not ((decision or {}).get('revision_other_source') and decision['revision_other_source']!=p['group']
                              and decision['revision_other_source'] in r['标题'] and p['group'] in r['标题']):
                        reasons.append('修订说明待核')
            proposed.append(p)
        record['issues']=sorted(set(reasons))
        if reasons:continue
        if len({p['group'] for p in proposed})==1:im['group']=proposed[0]['group']
        if len({p['series'] for p in proposed})==1:im['series']=proposed[0]['series']
        plans.extend(proposed)
    unique,conflict=merge(plans,{n:m['mid'] for n,m in matches.items()})
    for p in conflict:
        rec=records[p['images'][0]]
        rec['issues'].append('同场玩法、选项或主防有变，核实是否改单')
        rec.setdefault('versions',[]).append(p)
    for p in unique:
        first=p['images'][0]
        rec=records[first]
        rec['accepted'].append(p)
        rec['status']='待人工' if rec['issues'] else '已核入库'
        for i in p['images'][1:]:
            if records[i]['status']=='待人工' and not records[i]['issues'] and not records[i]['accepted']:
                records[i].update(status='方案重复',reference=first)
    # 比对当天所有不同文件，包括没拆成单的图片，防止只查已入库的方案。
    for a,b in near_pairs((k, ROOT/im['path']) for k,im in images.items() if not im['duplicate_of']):
        left,right=records[a],records[b]
        if right.get('reference')==a or left.get('reference')==b:continue
        right.setdefault('check_against',[]).append(a)
        if right['status']=='待人工':right['issues'].append('与 '+a+' 画面接近，核对最新行')
        elif right['accepted'] and not images[b].get('confirmed'):
            right['status']='待人工'
            right['issues'].append('近图需核实是否改动选号')
            unique=[p for p in unique if p not in right['accepted']]
            right['accepted']=[]
    doc=dict(date=day,origin='佳佳本机识图',images=list(images.values()),plans=unique,
             matches=sorted(matches.values(),key=lambda m:m['number']),comparison_reports=[])
    reports=REVIEW/(day+'.回报.json')
    if reports.exists():
        originals={p['id']:(d['date'],p) for d in prior for p in d['plans']}
        for key,v in read(reports).items():
            k=v.get('image_id',key)
            im=images[k]
            if im['sha256']!=v['sha256'] or v['previous_day']>=day:
                raise ValueError('回报图片或日期不符 '+k)
            if v.get('superseded_by'):
                other=images[v['superseded_by']]
                if other['published']<im['published']:raise ValueError('回报时间倒置 '+k)
                continue
            if v.get('sport')=='篮球':
                previous_ball=read(OBS/'篮球记录'/(v['previous_day']+'.json'))
                origin=next(x for x in previous_ball['rows'] if x['id']==v['previous'])
                if origin['raw']!=v['previous_raw'] or origin['group']!=im.get('group'):
                    raise ValueError('篮球回报不符 '+k)
                continue
            old,ref=originals[v['previous']]
            reviewed=fixed.get(k,{}).get('reported_series',[])
            if (old!=v['previous_day'] or im.get('group') not in (None,ref['group']) or
                (im.get('series') not in (None,ref['series']) and ref['series'] not in reviewed)):
                raise ValueError('回顾图与原帖冲突 '+k)
            im.update(group=ref['group'])
            series={p['series'] for p in fixed.get(k,{}).get('plans',[])}
            if ref['series'] in reviewed:
                im['reported_series']=reviewed
            elif len(series)<2:im['series']=ref['series']
            elif ref['series'] not in series:raise ValueError('回报栏不符 '+k)
            doc['comparison_reports'].append(dict(id='ref-'+key,image_id=k,plan_id=ref['id'],date=old,
                series=ref['series'],group=ref['group'],plan=v.get('reported_raw',v['previous_raw']),amount=v['shown_amount'],
                result_printed=v['printed'],sweep_grade=v.get('self_grade')))
    check_doc(doc,set())
    if day>=录入防错.START:
        录入防错.check(day,records)
    import 篮球
    # 单独预检时不落正式篮球批次，否则主表尚无原图，下一次更新会失败。
    篮球.archive(doc,records,write=save_basketball)
    return doc,records,known,prior_series

def report_results(doc,folder,known,prior_series):
    import 取数,导入
    with 导入.connect() as con:
        data=取数.day_view(con,doc['date'])
    prices={m['number']:m for m in data['matches']}
    details={p['id']:p for p in data['plans']}
    rows=[]
    for p in doc['plans']:
        x=details[p['id']]
        checks=[]
        for leg in p['legs']:
            n=leg['number']
            m=prices[n]
            opts=sorted({k for k,v in leg['main']+leg['cover']})
            checks.append(' '.join([n,m['home']+'-'+m['away'],m['off_ft'] or m['state'] or '待开奖',
                              *(key+'='+str(m[key.lower()] or '待核') for key in opts)]))
        kind='新增家' if p['group'] not in known else ('续记' if (p['group'],p['series']) in prior_series else '新增系列')
        rows.append([p['group'],p['series'],kind,p['published'],x['first_kickoff'],p['raw'],p['shown_stake'],
            p.get('shown_amount_text') or p['shown_amount'],' / '.join(checks),x['verdict'],x['basis'],x['elig'],x['post_elig'],','.join(p['images']),p.get('odds'),p.get('note')])
    write_csv(folder/'逐单核对.csv',['家','系列','登记','原帖时间','首场开球','原文','投入','图示金额','体彩逐腿开奖','整单','依据','来源','发布时效','关联图号','图示赔率','核图说明'],rows)
    print('按原帖时间回看',data['total']['archive'],'实测已判',data['total']['decided'],flush=True)

def run(day,prepare=False,online=False):
    check_review()
    rows,files,folder=material(day)
    if prepare:return
    if day<DAY:raise ValueError('早于首日')
    prior=previous(day)
    if day>DAY:
        dates=[str(date.fromisoformat(DAY)+timedelta(days=k)) for k in range((date.fromisoformat(day)-date.fromisoformat(DAY)).days)]
        if [d['date'] for d in prior]!=dates:raise ValueError('需按日期依次处理')
        official(dates,online)
        update()
        import 前日核对
        前日核对.compare(prior[-1],day,files,REVIEW/(day+'.回报.json'),folder,write_csv)
    离线读图.run(day)
    check_review()
    doc,records,known,prior_series=project(day,files,prior,save_basketball=True)
    dest=LEDGER/(day+'.json')
    if dest.exists():
        prev=read(dest)
        if prev.get('origin')!=doc['origin']:raise ValueError('已有独立收单资料，请合并复核')
        if prev!=doc:dump(LOCAL/'收单版本'/day/(checksum(dest)+'.json'),prev)
    import 逐图复核
    ball=逐图复核.report(doc,records,folder,write_csv)
    pending=[]; audit=[]
    for k,r in records.items():
        v=r.get('vision',{})
        im=r['image']
        line=[k,im['published'],im['title'],v.get('header'), ' // '.join(v.get('today',[])),r['status'],
              '、'.join(r['issues']),str(r.get('reference',''))]
        if r['status']=='待人工':pending.append(line)
        audit.append(line)
        dump(folder/'识图结果'/(k+'.json'),r)
    header=['原图编号','原帖时间','帖标题','识别表头','当日行','状态','原因','参考图号']
    write_csv(folder/'待人工.csv',header,pending)
    skipped=[line for line in audit if line[5]=='已跳过']
    write_csv(folder/'已跳过.csv',header,skipped)
    write_csv(folder/'识图复核.csv',header,audit)
    dup=[]
    # 每行对应一份重复选号。一张图既可能重列早场，也可能增加晚场。
    baskets=[r['basketball'] for r in records.values() if r.get('basketball')]
    linked=set()
    for p in doc['plans']+baskets:
        orig=records[p['images'][0]]['image']
        for k in p['images'][1:]:
            r=records[k]
            curr=r['image']
            same=orig['sha256']==curr['sha256']
            status='同图另有新增' if r['accepted'] else '原图重复' if same else '换图同选'
            dup.append([orig['id'],orig['published'],orig['title'],k,curr['published'],curr['title'],
                        status,p['group'],p.get('subseries',p['series']),p['raw'],'是' if same else '否'])
            linked.add(k)
    for k,r in records.items():
        if k in linked or not isinstance(r.get('reference'),str):continue
        orig=records[r['reference']]['image']
        curr=r['image']
        dup.append([orig['id'],orig['published'],orig['title'],k,curr['published'],curr['title'],
                    r['status'],orig.get('group'),orig.get('series'),
                    records[orig['id']].get('review',{}).get('sweep',{}).get('group',''),
                    '是' if orig['sha256']==curr['sha256'] else '否'])
    write_csv(folder/'重发核对.csv',['首图','首次发帖','首帖标题','重发图','重发时间','重发标题','识别','家','系列','选号','同一文件'],dup)
    dump(dest,doc)
    official([day],online)
    update()
    report_results(doc,folder,known,prior_series)
    forwarded=len({line[3] for line in dup})
    mixed=sum(bool(records[key]['accepted']) for key in {line[3] for line in dup})
    text=(f"{day}　{len({r['帖子编号'] for r in rows})} 帖，{len(files)} 张图，足球 {len(doc['plans'])} 单，篮球已核 {ball} 单，"
          f"{forwarded} 张含重发（其中 {mixed} 张另有新单），跳过 {len(skipped)} 张，待核 {len(pending)} 张，历史补采单列。\n")
    save(folder/'每日小结.md',text.encode())
    print(text)

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--date',type=lambda d:date.fromisoformat(d).isoformat(),default=DAY)
    parser.add_argument('--prepare',action='store_true')
    parser.add_argument('--联网复核',action='store_true',help='重新读取体彩公开的逐玩法开奖')
    args=parser.parse_args()
    os.umask(0o077)
    LOCAL.mkdir(exist_ok=True)
    with (LOCAL/'识图锁').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        run(args.date,args.prepare,args.联网复核)
