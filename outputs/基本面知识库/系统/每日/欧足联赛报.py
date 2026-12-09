"""只读 UEFA 一页 Full Time Report 的文字层。陌生版式或字段不齐时不猜。"""
import re
import zlib
from collections import defaultdict


def stream(obj):
    head,data=obj.split(b'stream\n',1)
    raw=data.rsplit(b'\nendstream',1)[0]
    return zlib.decompress(raw) if b'/FlateDecode' in head else raw


def mapping(buf):
    code=re.search(br'begincodespacerange\s+<([0-9A-F]+)>',buf)
    if not code:
        raise ValueError('PDF 字码表缺失')
    chars={}
    for group in re.findall(br'beginbfchar(.*?)endbfchar',buf,re.S):
        for a,b in re.findall(br'<(\w+)>\s*<(\w+)>',group):
            chars[int(a,16)] = bytes.fromhex(b.decode()).decode('utf-16-be')
    for group in re.findall(br'beginbfrange(.*?)endbfrange',buf,re.S):
        for line in group.strip().splitlines():
            nums=re.findall(br'<(\w+)>',line)
            a,b=map(lambda x:int(x,16),nums[:2])
            vals=[bytes.fromhex(v.decode()).decode('utf-16-be') for v in nums[2:]]
            if b-a>4096 or not vals or len(vals)==1 and len(vals[0])!=1:
                raise ValueError('PDF 字码范围无法核实')
            chars.update({n: vals[n-a] if len(vals)>1 else chr(ord(vals[0])+n-a)
                          for n in range(a,b+1)})
    return len(code[1]),chars


def pieces(raw, show_events=False):
    if not raw.startswith(b'%PDF-'):
        raise ValueError('并非 PDF')
    objs={int(m[1]):m[2] for m in re.finditer(br'(?:^|\n)(\d+) 0 obj\s*(.*?)\s*endobj',raw,re.S)}
    pages=[o for o in objs.values() if re.search(br'/Type\s*/Page\b',o)]
    if len(pages)!=1:
        raise ValueError('赛报不是一页制式')
    page=pages[0]
    font_desc=re.search(br'/Font\s*<<(.*?)>>',page,re.S)
    contents=re.search(br'/Contents\s+(\d+) 0 R',page)
    if not font_desc or not contents:
        raise ValueError('赛报文字层无法核验')
    fonts={}
    for tag,n in re.findall(br'/(F\d+)\s+(\d+) 0 R',font_desc[1]):
        cm=re.search(br'/ToUnicode\s+(\d+) 0 R',objs[int(n)])
        if cm:
            fonts[tag]=mapping(stream(objs[int(cm[1])]))
    body=stream(objs[int(contents[1])])
    output=[]
    blocks=list(re.finditer(br'\bBT\s(.*?)\sET\b',body,re.S))
    event_sets=defaultdict(list)
    for block in blocks:
        chunk=block[1]
        tm=re.search(br'1 0 0 -1 ([\d.]+) ([\d.]+) Tm\b',chunk)
        if not tm:
            continue
        x,y=map(float,tm.groups())
        s=[]; charset=None; size=None
        for m in re.finditer(br'/(F\d+) ([\d.]+) Tf|<([0-9A-F]+)> Tj',chunk):
            f,n,c=m.groups()
            if f:
                charset=fonts.get(f); size=float(n)
            elif charset:
                width,cmap=charset
                s.append(''.join(cmap.get(int(c[i:i+width],16),'�') for i in range(0,len(c),width)))
        if s and ''.join(s).strip():
            label=''.join(s)
            output.append((x,y,size,label))
            if size==10 and y in (7.0,16.0) and re.match(r'^\d+ ',label):
                pos=body.rfind(b'\nq\n',0,block.start())
                if pos>=0:
                    event_sets[pos].append((x,y,label))
    return (output,event_sets) if show_events else output


def parse(raw):
    """首发、替补名单及赛事中段出现的球衣号。替补若在事件区但无法确认事件类型，不猜。"""
    try:
        data,event_sets=pieces(raw,show_events=True)
    except (KeyError,StopIteration,ValueError,IndexError,zlib.error) as exc:
        raise ValueError('赛报文字层无法核验') from exc
    if not any(y==169 and s.strip()=='Full Time Report' for x,y,f,s in data):
        raise ValueError('不是已知完场赛报版式')
    header={k:' '.join(s.strip() for x,y,f,s in sorted(data) if y==234 and test(x))
            for k,test in [('主',lambda x:x<395),('客',lambda x:x>=395)]}
    score=[s for x,y,f,s in sorted(data) if y==293 and f==60 and s.strip().isdigit()]
    headline=' '.join(s.strip() for x,y,f,s in sorted(data) if y==189)
    result = dict(标题=header,比分=':'.join(score),场日=headline)
    for side,left in (('主',True),('客',False)):
        near=lambda x: x<270 if left else x>585
        number=lambda x: 40<=x<54 if left else 580<x<605
        from_rows=defaultdict(list)
        jerseys={}
        for x,y,f,s in sorted(data):
            if not 307<=y<621 or f!=11:
                continue
            if number(x) and s.strip().isdigit():
                jerseys[y]=s.strip()
            elif near(x) and (73<=x<250 if left else x>=620):
                from_rows[y].append(s)
        rows=[(y, no, ''.join(from_rows[y]).strip()) for y,no in sorted(jerseys.items())]
        if (len(rows)<11 or any(y!=308+13*i for i,(y,*_) in enumerate(rows[:11]))
            or len({no for _,no,_ in rows})!=len(rows) or any(not s or '�' in s for _,_,s in rows)):
            raise ValueError('球队首发 11 人或名单不完整')
        start=[s for _,_,s in rows[:11]]
        bench={no:s for _,no,s in rows[11:]}
        incoming=set()
        squad={no:s for _,no,s in rows}
        for pair in event_sets.values():
            # 标准 PDF 的换人行：进和出两人共用原点，分别占第 7、16 点。
            if len(pair)!=2:
                continue
            one,two=sorted(pair,key=lambda r:r[1])
            try:
                fr,fr_name=one[2].split(' ',1)
                to,to_name=two[2].split(' ',1)
            except ValueError:
                continue
            if fr not in bench or to not in squad or fr==to:
                continue
            identity=lambda s:re.sub(r'[^\w]','',s.casefold())
            if identity(bench[fr])==identity(fr_name) and identity(squad[to])==identity(to_name):
                incoming.add(fr)
        result[side]=dict(首发=start,替补=list(bench.values()),替补登场=[bench[n] for n in sorted(incoming)])
    return result


def played_time(raw):
    """已知 UEFA 球员统计模板。只有两队的姓名行和非零出场时间完整对齐才使用。"""
    try:
        data=pieces(raw)
        if not any(y==169 and s=='Player Summary Statistics' for _,y,_,s in data):
            raise ValueError()
        if not any(y==982 and s=='Played time' for _,y,_,s in data):
            raise ValueError()
        headers={k:' '.join(s.strip() for x,y,_,s in sorted(data) if y==234 and test(x))
                 for k,test in [('主',lambda x:x<395),('客',lambda x:x>=395)]}
        score=':'.join(s for x,y,f,s in sorted(data) if y==238 and f==30 and s.isdigit())
        date=' '.join(s.strip() for x,y,_,s in sorted(data) if y==189)
        groups=[]
        for x,y,f,s in data:
            if f!=9 or x>=10 or not re.fullmatch(r'\d+\'[0-5]\d"',s):
                continue
            if y==10:
                groups.append([])
            if not groups or y!=10+13*len(groups[-1]) or s=='0\'00"':
                raise ValueError()
            groups[-1].append(s)
        if len(groups)!=2:
            raise ValueError()
        out=dict(标题=headers,比分=score,场日=date)
        for left,side,times in zip((True,False),('主','客'),groups):
            minimum=349 if left else 738
            rows=defaultdict(list)
            jersey={}
            for x,y,f,s in sorted(data):
                if f!=10 or not minimum<=y<=minimum+13*17 or (y-minimum)%13:
                    continue
                if (180<=x<192 if left else 602<=x<620) and s.isdigit():
                    jersey[y]=s
                elif (x<180 if left else x>=622):
                    rows[y].append(s.strip())
            base=min(jersey,default=0)
            if base not in (minimum,minimum+13) or len(times)<11 or set(jersey)!={base+13*i for i in range(len(times))}:
                raise ValueError()
            names=[' '.join(rows[y]).strip() for y in sorted(jersey)]
            if len(set(jersey.values()))!=len(names) or any(not n or '�' in n for n in names):
                raise ValueError()
            out[side]=names
        return out
    except (KeyError,StopIteration,ValueError,IndexError,zlib.error) as exc:
        raise ValueError('球员出场时间无法完整核验') from exc
