"""先核实身份，再按实际场次和玩法去重。仅重排可交换的腿与选项。"""
from collections import defaultdict
from copy import deepcopy
import unicodedata

def identity(text):
    return unicodedata.normalize('NFC', text or '').strip()

def signature(p, mids):
    def options(items):
        return tuple(sorted(set((code, str(option)) for code,option in items)))
    legs=tuple(sorted((int(mids[l['number']]), options(l['main']), options(l.get('cover',[])))
                      for l in p['legs']))
    source,series=identity(p['group']),identity(p['series'])
    if not source or not series or not legs or any(not leg[1] for leg in legs):
        raise ValueError('缺少来源、系列或主选')
    return (source,series,legs)

def merge(plans, mids):
    """同家同系列同场次，只有玩法、选项或主防变化才需要核对。金额按图留存。"""
    by_slot=defaultdict(list)
    for p in plans:
        src,se,legs=signature(p,mids)
        by_slot[src,se,tuple(x[0] for x in legs),p.get('independent_id')].append((p,legs))
    accepted,conflicts=[],[]
    for batch in by_slot.values():
        versions={(legs,p.get('minimum_hits',len(legs))) for p,legs in batch}
        if len(versions)!=1:
            conflicts.extend(p for p,_ in batch)
            continue
        order=sorted((p for p,_ in batch),key=lambda p:(p.get('published') or p.get('received') or '9999',bool(p.get('ticket_of')),p['id']))
        first=deepcopy(order[0])
        first['images']=list(dict.fromkeys(im for p in order for im in p['images']))
        if len(order)>1:
            first['quotes']=[{k:p.get(k) for k in ('id','published','shown_stake','shown_amount','odds')}
                             for p in order]
        accepted.append(first)
    return accepted, conflicts

def check_doc(doc, seen):
    mids={m['number']:m['mid'] for m in doc['matches']}
    imgs={i['id']:i for i in doc['images']}
    plans=doc['plans']
    unique,conflicts=merge(plans,mids)
    if conflicts or len(unique)!=len(plans):
        raise ValueError('重复方案或改版未核清 '+doc['date'])
    for p in plans:
        ids=p.get('images',[])
        if not ids or any(i not in imgs or not imgs[i].get('sha256') for i in ids):
            raise ValueError('原图证据缺失 '+p['id'])
        for i in ids:
            im=imgs[i]
            if im.get('group') and im['group']!=p['group']:
                raise ValueError('原图所属家不符 '+i)
        if p.get('published'):
            stamps=[imgs[i].get('published') for i in ids]
            if not all(stamps) or min(stamps)!=p['published'] or p['published'][:10]!=doc['date']:
                raise ValueError('原帖时间不符 '+p['id'])
        elif p.get('received') and p['received'] not in [imgs[i].get('received') for i in ids]:
            raise ValueError('无法证实实际收图时间 '+p['id'])
        key=signature(p,mids)+(p.get('independent_id'),)
        if key in seen:
            raise ValueError('同场旧单已在其他日期登记 '+p['id'])
        seen.add(key)

def near_pairs(paths):
    """同日查换文件的重发。只返回待核线索，不据此自动合并。"""
    from PIL import Image, ImageOps
    index=[]
    for key,path in paths:
        with Image.open(path) as im:
            px=ImageOps.exif_transpose(im).convert('L').resize((40,64),Image.Resampling.LANCZOS).tobytes()
        avg=sum(px)/len(px)
        # 亮度及横纵边缘，轻微的压缩和缩放差异不影响提名。
        bits=bytes([v>avg for v in px]+[a>b+6 for step in (1,40) for a,b in zip(px,px[step:])])
        code=int.from_bytes(bytes(sum(v<<j for j,v in enumerate(bits[i:i+8])) for i in range(0,len(bits),8)),'big')
        for earlier,old in index:
            union=(old|code).bit_count()
            if union and (old^code).bit_count()/union<.18:
                yield earlier,key
        index.append((key,code))
