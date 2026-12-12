"""用 macOS Vision 从本地图片读字和坐标。只生成底稿，不猜选项或写入收单。"""
import argparse, csv, hashlib, json, os, subprocess, sys
from datetime import date
from pathlib import Path
from 公共 import ROOT, LOCAL, read, dump, check_review
BIN = LOCAL / '本机识图/VisionLocal'
SRC = Path(__file__).with_name("本机识图.swift")

def engine():
    BIN.parent.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha256(SRC.read_bytes()).hexdigest()
    version = BIN.with_suffix('.version')
    if not BIN.exists() or not version.exists() or version.read_text()!=key:
        subprocess.run(['swiftc','-module-name','VisionLocal','-module-cache-path',str(BIN.parent/'编译缓存'),str(SRC),'-o',str(BIN)],check=True)
        version.write_text(key)
    return key

def rows_of(words):
    lines=[]
    for w in sorted(words,key=lambda w:w['y']+w['h']/2):
        cy = w['y']+w['h']/2
        if not lines or cy-lines[-1][0] > .5*min(w['h'],lines[-1][1]):
            lines.append([cy,w['h'],[]])
        lines[-1][-1].append(w)
    return [dict(y=round(y,5),text=' | '.join(x['text'] for x in sorted(line,key=lambda w:w['x']))) for y,h,line in lines]

def run(day):
    check_review()
    base=ROOT/'原图'/day
    with (base/'清单.csv').open(encoding='utf-8-sig',newline='') as f:
        rows=[r for r in csv.DictReader(f) if r['图片文件名']]
    cache=LOCAL/'本机识图'/day
    version=engine()
    n=0
    for r in sorted(rows,key=lambda r:r['发布时间（北京时间）']):
        check_review()
        path=base/r['图片文件名']
        h=r['SHA-256']
        if hashlib.sha256(path.read_bytes()).hexdigest()!=h:
            raise ValueError('清单校验失败 '+path.name)
        txt=cache/(h+'.json')
        if txt.exists() and read(txt).get('version')==version:
            continue
        try:
            data=subprocess.run([str(BIN),str(path)],capture_output=True,text=True,timeout=90,check=True)
            words=json.loads(data.stdout)[str(path)]
        except (ValueError,subprocess.SubprocessError,KeyError) as e:
            print(path.name,'识别失败',(getattr(e,'stderr','') or str(e))[:320],flush=True)
            if not n:
                raise
            continue
        dump(txt,dict(sha256=h,version=version,words=words,lines=rows_of(words)))
        n+=1
        if n==1 or n%25==0: print(day,'本轮已读',n,path.name,flush=True)
    need={r['SHA-256'] for r in rows}
    missing=[x for x in need if not (cache/(x+'.json')).exists() or read(cache/(x+'.json')).get('version')!=version]
    print(day,len(rows),'张次',len(need),'份独立文件',len(missing),'失败',flush=True)
    if missing:raise SystemExit(1)

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--date',default='2026-11-13',type=lambda x:date.fromisoformat(x).isoformat())
    os.umask(0o077)
    run(p.parse_args().date)
