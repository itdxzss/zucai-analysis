import fs from 'node:fs/promises';
import path from 'node:path';
import {pathToFileURL} from 'node:url';
import {createHash} from 'node:crypto';
import {execFileSync} from 'node:child_process';
import {Workbook,SpreadsheetFile} from '@oai/artifact-tool';
const root=path.resolve(process.argv[2]),preview=process.argv[3];
const dest=path.join(root,'各家方案观察.xlsx'),hash=b=>createHash('sha256').update(b).digest('hex');
const destHash=async()=>{try{return hash(await fs.readFile(dest));}catch(e){if(e.code==='ENOENT')return null;throw e;}};
const initialHash=await destHash();
const read=async p=>JSON.parse(await fs.readFile(p,'utf8'));
const inputs=(await fs.readdir(path.join(root,'收单记录'))).filter(k=>/^\d{4}-\d{2}-\d{2}\.json$/.test(k)).sort().reverse();
if(!inputs.length)throw Error('尚无收单日');
const histTop=process.env.HIST_TOP_FILE?await read(process.env.HIST_TOP_FILE):null;
const days=[],groups=new Map(),series=new Map(),all=[],matches=new Map(),pictures=[],ids=new Set(),same=new Map();
const resultsByMid=new Map();
for(const name of [...inputs].reverse()){
 const saved=await read(path.join(root,'赛果记录',name)).catch(e=>{if(e.code==='ENOENT')return {results:{}};throw e});
 for(const [mid,result] of Object.entries(saved.results))resultsByMid.set(mid,result);
}
const ser=(a,b)=>a+'\t'+b;
const safe=(s)=>s.replace(/[\[\]:*?/\\]/g,'·').slice(0,31);
const dt=t=>t==null||t===''?null:(Date.parse((t.length===10?t+' 00:00':t).replace(' ','T')+'Z')/86400000+25569);
const pdate=t=>Math.round(dt(t)*1440);
const metrics=(entries)=>{const isObs=p=>p.elig==='赛前';const of=(f)=>entries.filter(f).length;const n=of(isObs),hit=of(p=>isObs(p)&&p.verdict==='命中'),cover=of(p=>isObs(p)&&p.verdict==='仅防守'),miss=of(p=>isObs(p)&&p.verdict==='未中'),invalid=of(p=>isObs(p)&&p.verdict==='无效'),late=of(p=>p.elig==='迟到'),unk=of(p=>p.elig==='时间待证');return {n,hit,cover,miss,invalid,late,unk,done:hit+cover+miss,wait:n-hit-cover-miss-invalid};};
for(const name of inputs){
 const a=await read(path.join(root,'收单记录',name));if(name.slice(0,10)!==a.date)throw Error('销售日不一致');
 days.push(a);
 const imap=new Map(a.images.map(i=>[i.id,i]));
 if(imap.size!==a.images.length)throw Error('同日原图编号重复');
 for(const i of a.images){
  const bytes=await fs.readFile(path.join(root,i.path));
  if(createHash('sha256').update(bytes).digest('hex')!==i.sha256)throw Error('原图与首次归档不同 '+i.path);
  if(i.duplicate_of){const orig=imap.get(i.duplicate_of);
   if(!orig||orig.id===i.id||orig.group!==i.group||orig.series!==i.series||orig.received>i.received)throw Error('重复图来源或时间不一致 '+i.id);
   if(orig.sha256!==i.sha256&&!(i.duplicate_kind==='同内容复发'&&i.reviewed_original_sha256===orig.sha256&&i.comparison?.first_sha256===orig.sha256&&i.comparison?.review))throw Error('不同文件尚未核对为同内容复发 '+i.id);
  }
  pictures.push({...i,day:a.date});
 }
 for(const m of a.matches){const k=ser(a.date,m.number);if(matches.has(k))throw Error('同日场号重复 '+k);matches.set(k,{...m,day:a.date,result:resultsByMid.get(String(m.mid))||null,source:a.schedule_url});}
 for(const old of a.plans){
  if(ids.has(old.id))throw Error('方案编号重复 '+old.id);ids.add(old.id);
  if(!old.images.length||old.images.some(k=>!imap.has(k)))throw Error('缺少方案原图 '+old.id);
  const p={...old,day:a.date},g=p.group,ss=ser(g,p.series);
  if(!groups.has(g))groups.set(g,[]);if(!series.has(ss))series.set(ss,[]);
  p.legs=p.legs.map(l=>{const m=matches.get(ser(a.date,l.number));if(!m||!l.main?.length)throw Error('缺少比赛或选项 '+p.id);return {...l,m};});
  const kos=p.legs.map(l=>l.m.kickoff).filter(Boolean).sort();
  p.first=kos.length===p.legs.length?kos[0]:null;p.elig=!p.first||!p.received?'时间待证':pdate(p.received)<pdate(p.first)?'赛前':'迟到';
  const normalized=p.legs.map(l=>l.number+' '+[...l.main].map(x=>x.join(':')).sort().join('/')+' '+[...(l.cover||[])].map(x=>x.join(':')).sort().join('/')).sort().join('+');
  p.sig=a.date+' '+normalized;if(!same.has(p.sig))same.set(p.sig,[]);same.get(p.sig).push(p);
  all.push(p);groups.get(g).push(p);series.get(ss).push(p);
 }
}
const cohortDir=path.join(root,'观察名单'),cohortFiles=(await fs.readdir(cohortDir).catch(e=>{if(e.code==='ENOENT')return [];throw e;})).filter(n=>/^\d{4}-\d{2}-\d{2}\.json$/.test(n)).sort();
const cohorts=await Promise.all(cohortFiles.map(n=>read(path.join(cohortDir,n))));
const {loadFinals,buildFinalReview}=await import(pathToFileURL(path.join(root,'维护','完场复核.mjs')).href);
const finalScores=await loadFinals(root,matches);
const archivedHistory=await fs.access(path.join(root,'赛果复核','四六货-20261128至20261205','体彩原始回执.zip')).then(()=>true,()=>false);
const historyReviewData=archivedHistory?JSON.parse(execFileSync(process.env.SHEET_PYTHON||'python3',[path.join(root,'维护','读取四六货历史核对.py'),root],{encoding:'utf8'})):null;
const wb=Workbook.create(),s=wb.worksheets.add('各家总览'),finalReview=finalScores.size?wb.worksheets.add('完场复核'):null,histReview=historyReviewData?wb.worksheets.add('四六货历史核对'):null,watchSh=cohorts.length?wb.worksheets.add('重点观察'):null,v=wb.worksheets.add('系列对照'),gSheets=new Map();
for(const [g] of groups){if([...gSheets.values()].some(sh=>sh.name===safe(g)))throw Error('来源页名称冲突 '+g);gSheets.set(g,wb.worksheets.add(safe(g)));}
const l=wb.worksheets.add('逐场判定'),mSheet=wb.worksheets.add('赛程赛果'),sources=wb.worksheets.add('原图索引'),rules=wb.worksheets.add('记录口径');
const C={ink:'#183944',deep:'#173D47',teal:'#10786F',darkteal:'#075B53',pale:'#E4F2EE',muted:'#48676C',line:'#EFF4F4',white:'#FFFFFF',amber:'#FFF2D7',amberInk:'#74541D',red:'#924236',pink:'#F8E7E1',blue:'#245887',blueBg:'#EAF1F8'};
const numfmt='#,##0',pct='0.0%',dayfmt='yyyy-mm-dd',timefmt='mm-dd hh:mm';
function col(n){let t='';for(;n;n=Math.floor((n-1)/26))t=String.fromCharCode((n-1)%26+65)+t;return t;}
const cv=(sh,address,val)=>{sh.getRange(address).values=[[val]];};
const fo=(sh,address,str)=>{sh.getRange(address).formulas=[['='+str]];};
const row=(sh,n,a)=>{sh.getRangeByIndexes(n-1,0,1,a.length).values=[a];};
const fmt=(sh,r,f)=>sh.getRange(r).setNumberFormat(f);
const ref=(name)=>"'"+name.replaceAll("'","''")+"'!";
const quoted=(str)=>'"'+String(str).replaceAll('"','""')+'"';
function merge(sh,r,c1,c2,val){const z=sh.getRange(col(c1)+r+':'+col(c2)+r);z.merge();if(val!==null&&val!==undefined)cv(sh,col(c1)+r,val);return z;}
function init(sh,widths,rows){
 let z=sh.getRange('A1:'+col(widths.length)+rows);z.format.font.name='Arial';z.format.font.size=10;z.format.font.color=C.ink;z.format.verticalAlignment='center';z.format.rowHeight=23;sh.showGridLines=false;
 widths.forEach((w,i)=>sh.getRange(col(i+1)+'1:'+col(i+1)+rows).format.columnWidthPx=w);
}
function title(sh,n,t,sub,titleWidth=n){
 let z=merge(sh,1,1,titleWidth,t);z.format.fill=C.deep;z.format.font.size=17;z.format.font.color=C.white;z.format.font.bold=true;z.format.rowHeight=39;
 z=merge(sh,2,1,n,sub);z.format.fill=C.pale;z.format.font.color=C.darkteal;z.format.font.size=10;z.format.rowHeight=29;
}
function hd(sh,r,a){row(sh,r,a);let z=sh.getRange('A'+r+':'+col(a.length)+r);z.format.fill=C.teal;z.format.font.bold=true;z.format.font.color=C.white;z.format.rowHeight=28;z.format.horizontalAlignment='center';}
function body(sh,r1,r2,last){for(let r=r1;r<=r2;r++){if((r-r1)%2===1)sh.getRange('A'+r+':'+last+r).format.fill=C.line;}}
function mark(sh,rg,val){let c= sh.getRange(rg);if(val==='命中'||val==='已开奖'){c.format.fill=C.pale;c.format.font.color=C.darkteal;}else if(val==='迟到'||val==='未中'){c.format.fill=C.pink;c.format.font.color=C.red;}else if(['待开奖','时间待证','待核对','无效','仅防守'].includes(val)){c.format.fill=C.amber;c.format.font.color=C.amberInk;}}
function foot(sh,r,n,t){const z=merge(sh,r,1,n,t);z.format.font.color=C.muted;z.format.rowHeight=28;}
function tab(sh,color){sh.tabColor=color;}
const mStart=5,mArr=[...matches.values()].sort((a,b)=>b.day.localeCompare(a.day)||a.number.localeCompare(b.number));const mr=mStart+mArr.length-1;
init(mSheet,[105,65,90,126,126,122,77,85,77,80,83,77,86,95,122,575,395],Math.max(mr+1,8));
title(mSheet,12,'赛程与独立开奖','北京时间。让球数取主队视角。没有官方玩法结果时，对应的方案保持待核。');
hd(mSheet,4,['竞彩销售日','场号','赛事','主队','客队','开球时间','主队让球','官方状态','全场比分','胜平负','让球胜平负','总进球','半全场','比分玩法','官方核验时间','中国体育彩票逐场接口','本地开奖回执']);
body(mSheet,5,mr,'Q');tab(mSheet,C.muted);mSheet.freezePanes.freezeRows(4);
const markets={HAD:'J',HHAD:'K',TTG:'L',HAFU:'M',CRS:'N'};
for(const [i,m] of mArr.entries()){
 let r=m.r=5+i;const o=m.result||{},x=o.markets||{};
 row(mSheet,r,[dt(m.sale_date??m.day),m.number,m.league,m.home,m.away,dt(m.kickoff),m.line,o.state||'待开奖',o.ft||null,x.HAD||null,x.HHAD||null,x.TTG??null,x.HAFU||null,x.CRS||null,dt(o.checked),m.url,o.evidence||null]);mark(mSheet,'H'+r,o.state||'待开奖');
}
fmt(mSheet,'A5:A'+mr,dayfmt);fmt(mSheet,'F5:F'+mr,timefmt);fmt(mSheet,'O5:O'+mr,timefmt);
const legs=all.flatMap(p=>p.legs),lastLeg=4+legs.length;
init(l,[178,112,153,64,213,164,114,90,92,120,140],lastLeg+1);
title(l,8,'逐场核对','每行核对一场。主选与防守分开，整单结算见各家页。');
hd(l,4,['方案编号','来源','系列','场号','主队 vs 客队','主选','防守','全场比分','半全场','逐场判定','开球时间']);body(l,5,lastLeg,'K');tab(l,C.muted);l.freezePanes.freezeRows(4);
let j=5;
function judgeOne(leg){
 const o=leg.m.result;if(o?.state==='无效')return '无效';if(o?.state!=='已开奖')return '待开奖';
 const x=o.markets||{},options=[...leg.main,...(leg.cover||[])];const yes=opts=>opts.some(([k,val])=>String(x[k])===String(val));
 if(yes(leg.main))return '命中';if(leg.main.some(([k])=>x[k]==null||x[k]===''))return '待核对';
 if(yes(leg.cover||[]))return '仅防守';if(options.some(([k])=>x[k]==null||x[k]===''))return '待核对';return '未中';
}
for(const p of all){p.a=j;
 for(const leg of p.legs){const m=leg.m,r=j++,h=ref(mSheet.name),v=(key)=>h+markets[key]+m.r;
  for(const [k] of [...leg.main,...(leg.cover||[])])if(!markets[k])throw Error('不支持的玩法 '+k);
  const terms=(opts)=>opts.length===0?'FALSE':'OR('+opts.map(([k,val])=>'('+v(k)+'&"")='+quoted(val)).join(',')+')';
  const missing=(opts)=>opts.length===0?'FALSE':'OR('+[...new Set(opts.map(([k])=>k))].map(k=>v(k)+'=""').join(',')+')';
  row(l,r,[p.id,p.group,p.series,m.number,m.home+' vs '+m.away,leg.selection,leg.cover_text||null,null,null,null,dt(m.kickoff)]);
  for(const [to,from] of [['H','I'],['I','M']])fo(l,to+r,'IF('+h+from+m.r+'="","",'+h+from+m.r+')');
  fo(l,'J'+r,'IF('+h+'H'+m.r+'="无效","无效",IF('+h+'H'+m.r+'<>"已开奖","待开奖",IF('+terms(leg.main)+',"命中",IF('+missing(leg.main)+',"待核对",IF('+terms(leg.cover||[])+',"仅防守",IF('+missing(leg.cover||[])+',"待核对","未中"))))))');
  leg.verdict=judgeOne(leg);mark(l,'J'+r,leg.verdict);
 }
 p.b=j-1;const vs=p.legs.map(t=>t.verdict);p.verdict=['无效','待核对','待开奖','未中','仅防守'].find(t=>vs.includes(t))||'命中';
}
fmt(l,'K5:K'+lastLeg,timefmt);
const rangeFor=(sheet,c,r1,r2)=>ref(sheet.name)+'$'+c+'$'+r1+':$'+c+'$'+r2;
for(const [g,items] of groups){
 const sh=gSheets.get(g),last=4+items.length,hasSY=items.some(p=>p.shown_cumulative!=null);
 init(sh,[107,158,127,240,120,96,90,95,102,98,84,360,230,280,165,...(hasSY?[154]:[])],Math.max(8,last+2));tab(sh,C.blue);
 title(sh,9,g+'  /  收单明细','每天保留原图和当日选项。首场开球前收到且结果可核的整单才进入命中率。时间均为北京时间。');
 const ht=histTop?.families?.[g];
 if(ht){
  const inf='A3:O3';sh.getRange(inf).format.fill=C.pale;sh.getRange(inf).format.font.color=C.darkteal;sh.getRange(inf).format.rowHeight=30;
  cv(sh,'A3','历史命中率');cv(sh,'B3',ht.rate??'无记录');fmt(sh,'B3','0.00%');
  cv(sh,'C3','历史平均赔率');cv(sh,'D3',ht.oddsLo==null?'无报价':ht.oddsLo.toFixed(3)===ht.oddsHi.toFixed(3)?ht.oddsLo:ht.oddsLo.toFixed(3)+'–'+ht.oddsHi.toFixed(3)+' 倍');if(typeof sh.getRange('D3').values[0][0]==='number')fmt(sh,'D3','0.000" 倍"');
  cv(sh,'E3','模拟每期（元）');cv(sh,'F3',histTop.unit);fmt(sh,'F3','#,##0.00');cv(sh,'G3','模拟净盈亏');
  merge(sh,3,8,10,ht.netLo==null?'无赔率，无法测算':ht.netLo===ht.netHi?ht.netLo:ht.netLo.toLocaleString('zh-CN')+' 至 '+ht.netHi.toLocaleString('zh-CN')+' 元');if(ht.netLo!=null&&ht.netLo===ht.netHi)fmt(sh,'H3','+#,##0.00;[Red]-#,##0.00;0.00');
  merge(sh,3,11,12,null);fo(sh,'K3','HYPERLINK('+quoted("各家历史方案参考.xlsx#'"+g.replaceAll("'","''")+"'!A1")+',"查看历史明细与统计口径")');
  cv(sh,'M3','可算 '+ht.priced+' / 已判 '+ht.judged+' 期');cv(sh,'N3','往期参考快照，按历史工作簿当前模拟额刷新。');
 }
 if(items.some(p=>p.group==='指导员初盘'||p.group==='辉辉竞足扫盘'))fo(sh,'O3','HYPERLINK("#扫盘分项!A1","查看扫盘分项")');
 hd(sh,4,['销售日','系列','收到时间','原图当日方案','首场开球','样本类别','整单赛果','图示投入',hasSY?'图示金额 PL':'图示金额','原图末栏','原图编号','对阵及方向','同日同选的其他系列','备注','方案编号',...(hasSY?['图示累计 SY（元）']:[])]);body(sh,5,last,hasSY?'P':'O');sh.freezePanes.freezeRows(4);
 for(const [i,p] of items.entries()){const r=p.r=5+i;
  const other=[...new Set(same.get(p.sig).filter(q=>q!==p).map(q=>q.series))].join('、');
  const teamtext=p.legs.map(k=>k.number+' '+k.m.home+' vs '+k.m.away+'　'+k.selection+(k.cover_text?'，'+k.cover_text:'')).join('\n');
  row(sh,r,[dt(p.day),p.series,dt(p.received),p.raw,dt(p.first),null,null,p.shown_stake??null,p.shown_amount??null,p.printed||null,p.images.join('、'),teamtext,other||null,p.note||null,p.id]);
  if(hasSY && p.shown_cumulative!=null){cv(sh,'P'+r,p.shown_cumulative);fmt(sh,'P'+r,numfmt);}
  fo(sh,'F'+r,'IF(OR(C'+r+'="",E'+r+'=""),"时间待证",IF(C'+r+'<E'+r+',"赛前","迟到"))');
  const rng=rangeFor(l,'J',p.a,p.b);let sx='"命中"';for(const k of ['仅防守','未中','待开奖','待核对','无效'])sx='IF(COUNTIF('+rng+','+quoted(k)+')>0,'+quoted(k)+','+sx+')';fo(sh,'G'+r,sx);
  sh.getRange('A'+r+':O'+r).format.rowHeight=p.legs.length>1||p.note?.length>23?40:29;sh.getRange('L'+r+':N'+r).format.wrapText=true;sh.getRange('D'+r).format.wrapText=true;
  mark(sh,'F'+r,p.elig);mark(sh,'G'+r,p.verdict);sh.getRange('H'+r+':J'+r).format.font.color=C.muted;
 }
 fmt(sh,'A5:A'+last,dayfmt);fmt(sh,'C5:C'+last,timefmt);fmt(sh,'E5:E'+last,timefmt);fmt(sh,'H5:I'+last,numfmt);
 foot(sh,last+2,9,'原图编号对应“原图索引”。图示金额来自转发图片，未作为实际返奖或盈亏。');
}
const summaryCols=[130,72,65,69,68,64,72,64,98,76,67,68,82,101,101,101,151,151,98,96,86,86,86];
const seriesCols=[130,163,65,69,68,64,72,64,98,76,67,68,82];
const statHead=['已登记','赛前','已核','主选中','仅防守','未中','主选命中率','待核','无效','迟到','时间待证'];
function formulaStats(sh,r,g,sub){
 const gs=gSheets.get(g),es=groups.get(g),n=4+es.length,R=c=>rangeFor(gs,c,5,n);
 function cnt(criteria){const pairs=sub?[['B','$B'+r],...criteria]:criteria;return pairs.length?'COUNTIFS('+pairs.map(([c,test])=>R(c)+','+test).join(',')+')':'COUNT('+R('A')+')';}
 fo(sh,'C'+r,cnt([]));fo(sh,'D'+r,cnt([['F','"赛前"']]));fo(sh,'E'+r,'SUM(F'+r+':H'+r+')');
 for(const [c,key] of [['F','命中'],['G','仅防守'],['H','未中'],['K','无效']])fo(sh,c+r,cnt([['F','"赛前"'],['G',quoted(key)]]));
 fo(sh,'I'+r,'IF(E'+r+'=0,"",F'+r+'/E'+r+')');fo(sh,'J'+r,'D'+r+'-E'+r+'-K'+r);
 fo(sh,'L'+r,cnt([['F','"迟到"']]));fo(sh,'M'+r,cnt([['F','"时间待证"']]));
}
function totalStats(sh,lo,end,label){
 const r=end+1;cv(sh,'A'+r,label);for(const c of ['C','D','E','F','G','H','J','K','L','M'])fo(sh,c+r,'SUM('+c+lo+':'+c+end+')');fo(sh,'I'+r,'IF(E'+r+'=0,"",F'+r+'/E'+r+')');
 let z=sh.getRange('A'+r+':M'+r);z.format.fill=C.pale;z.format.font.color=C.darkteal;z.format.font.bold=true;z.format.rowHeight=29;fmt(sh,'I'+lo+':I'+r,pct);return r;
}
const sumStart=8,sumEnd=sumStart+groups.size-1,total=sumEnd+1;
const latest= pictures.map(x=>x.received).filter(Boolean).sort().at(-1)||inputs[0].slice(0,10);
const unitLabel=histTop?.unit==null?'':Number(histTop.unit).toLocaleString('zh-CN',{maximumFractionDigits:2});
init(s,summaryCols,sumEnd+5);tab(s,C.teal);title(s,23,'佳佳微脉素材库  /  各家观察','',histReview?4:23);
fo(s,'A2',quoted('最近收图 '+latest+'　·　足球累计 ')+'&B'+total+'&" 个系列、"&C'+total+'&'+quoted(' 条方案　·　赛前观察自 '+inputs.at(-1).slice(0,10)+' 开始。篮球见「篮球收单」。'));
const band=(r,a,b,txt,color,ink)=>{const z=merge(s,r,a,b,txt);z.format.fill=color;z.format.font.color=ink;z.format.font.bold=true;return z;};
const cashFmt='+#,##0.00;[Red]-#,##0.00;0.00',cashText='+#,##0.00;-#,##0.00;0.00';
const rangeText=(lo,hi,style)=>'IF(COUNT('+lo+','+hi+')<2,"—",IF(TEXT('+lo+','+quoted(style)+')=TEXT('+hi+','+quoted(style)+'),TEXT('+lo+','+quoted(style)+'),TEXT('+lo+','+quoted(style)+')&" 至 "&TEXT('+hi+','+quoted(style)+')))';
band(3,1,13,null,C.amber,C.amberInk).format.rowHeight=29;
fo(s,'A3','"往期图报　命中率 "&IF(ISNUMBER(N'+total+'),TEXT(N'+total+',"0.00%"),"—")&"　·　平均赔率 "&'+rangeText('O'+total,'P'+total,'0.0000')+'&'+quoted('　·　按每期 '+(unitLabel||'—')+' 元模拟，净盈亏 ')+'&'+rangeText('Q'+total,'R'+total,cashText)+'&" 元"');
band(3,14,23,'往期与赛前观察分开。图报可能遗漏记录，模拟盈亏只含可计资期。',C.amber,C.amberInk);
const box=(c1,c2,label,formula)=>{let z=merge(s,4,c1,c2,label);z.format.fill=C.blueBg;z.format.font.color=C.blue;z.format.font.bold=true;z.format.horizontalAlignment='center';z.format.rowHeight=22;z=merge(s,5,c1,c2,null);z.format.fill=C.blueBg;z.format.font.color=C.deep;z.format.font.size=17;z.format.font.bold=true;z.format.horizontalAlignment='center';z.format.rowHeight=33;fo(s,col(c1)+'5',formula);};
box(1,3,'来源家数','COUNTA(A'+sumStart+':A'+sumEnd+')');box(4,6,'赛前收到','D'+total);box(7,9,'已核赛前方案','E'+total);box(10,13,'开赛后收到或时间待证','L'+total+'+M'+total);
box(14,16,'历史已判期数','T'+total);box(17,18,'其中可计资期数','S'+total);box(19,20,'历史命中期数','U'+total);box(21,23,'历史未中期数','V'+total);
for(const c of ['N','Q','S','U'])fmt(s,c+'5','#,##0');
s.getRange('N4:W5').format.fill='#F8F3E9';s.getRange('N4:W4').format.font.color=C.amberInk;
band(6,1,watchSh?10:13,'赛前观察　｜　按首次收图时间登记，赛后独立核对',C.pale,C.darkteal).format.rowHeight=23;
if(watchSh){band(6,11,13,null,C.blueBg,C.blue);fo(s,'K6','HYPERLINK("#\'重点观察\'!A1","查看重点观察名单")');}
band(6,14,23,'历史参考　｜　平均赔率按有报价的原图行计算，金额按每期 '+(unitLabel||'—')+' 元模拟',C.amber,C.amberInk);
hd(s,7,['来源','系列数',...statHead,'历史命中率','平均赔率下限','平均赔率上限','模拟净盈亏下限（元）','模拟净盈亏上限（元）','可计资期','已判期','命中期','未中期','报价行数']);
s.getRange('N7:W7').format.fill='#806031';body(s,sumStart,sumEnd,'W');s.freezePanes.freezeRows(7);
const histRate=r=>'IF(SUM(U'+r+':V'+r+')=0,"",U'+r+'/SUM(U'+r+':V'+r+'))';
let ix=sumStart;for(const [g,rows] of groups){let r=ix++;cv(s,'A'+r,g);cv(s,'B'+r,new Set(rows.map(p=>p.series)).size);formulaStats(s,r,g,false);
 const h=histTop?.families?.[g];if(h){const vals=[h.oddsLo,h.oddsHi,h.netLo,h.netHi,h.priced,h.judged,h.wins,h.losses,h.quotes];s.getRange('O'+r+':W'+r).values=[vals.map(x=>x??null)];fo(s,'N'+r,histRate(r));}
}
totalStats(s,sumStart,sumEnd,'全部来源');fo(s,'B'+total,'SUM(B'+sumStart+':B'+sumEnd+')');
const span=c=>c+sumStart+':'+c+sumEnd;
for(const c of ['S','T','U','V','W'])fo(s,c+total,'IF(COUNT('+span(c)+'),SUM('+span(c)+'),"")');
fo(s,'N'+total,histRate(total));
for(const c of ['O','P'])fo(s,c+total,'IF(SUM('+span('W')+')=0,"",SUMPRODUCT('+span(c)+','+span('W')+')/SUM('+span('W')+'))');
for(const c of ['Q','R'])fo(s,c+total,'IF(COUNT('+span(c)+')=0,"",SUM('+span(c)+'))');
fmt(s,'N'+sumStart+':N'+total,'0.00%');fmt(s,'O'+sumStart+':P'+total,'0.0000');fmt(s,'Q'+sumStart+':R'+total,cashFmt);fmt(s,'S'+sumStart+':W'+total,'#,##0');
const htotal=s.getRange('N'+total+':W'+total);htotal.format.fill=C.amber;htotal.format.font.color=C.amberInk;htotal.format.font.bold=true;
foot(s,total+2,13,'主选命中率 = 主选全中 ÷ 已核赛前方案。已核为零时留空。“仅防守”单列并计入分母。');
foot(s,total+3,13,'同一系列每日全量登记。多家同选各自记账，比较时需留意重合和样本量。图上的金额不能直接用于计算盈利。');
band(total+2,14,23,'历史命中率 = 命中期 ÷（命中期 + 未中期）。保本单列，原图末栏“5”或“否5”均计五期未中。',C.white,C.muted);
band(total+3,14,23,'无报价且无法确定返还的期数不计资。不同来源分别模拟，同场同选仍可能重合。',C.white,C.muted);
if(await fs.access(path.join(root,'各家历史方案参考.xlsx')).then(()=>true,()=>false)){merge(s,total+4,1,6,null);fo(s,'A'+(total+4),'HYPERLINK("各家历史方案参考.xlsx","查阅各家历史方案参考")');s.getRange('A'+(total+4)).format.font.color=C.blue;}
const sr0=5,srEnd=sr0+series.size-1;init(v,seriesCols,srEnd+3);tab(v,C.teal);
title(v,13,'各系列命中率','同一家不同产品分别统计。命中一个二串一需两场同时满足原选项。');
hd(v,4,['来源','系列',...statHead]);body(v,sr0,srEnd,'M');v.freezePanes.freezeRows(4);
ix=sr0;for(const arr of series.values()){let r=ix++,p=arr[0];cv(v,'A'+r,p.group);cv(v,'B'+r,p.series);formulaStats(v,r,p.group,true);}
const srTotal=totalStats(v,sr0,srEnd,'全部系列');foot(v,srTotal+2,13,'一张图有多单就分别记录。同一来源重复发送同一方案只记一次。');
const endSource=4+pictures.length;init(sources,[105,71,120,160,125,82,390,500,165],endSource+2);tab(sources,C.muted);
title(sources,7,'每日原图索引','原图按销售日保存。重复图片照常留档，统计中只计首次收到的方案。文件路径相对于观察工作簿所在目录。');
hd(sources,4,['销售日','图号','来源','系列','收到时间','重复自图号','原图文件','SHA-256','收单出处']);body(sources,5,endSource,'I');sources.freezePanes.freezeRows(4);
pictures.forEach((i,pos)=>{const r=5+pos;row(sources,r,[dt(i.day),i.id,i.group,i.series,dt(i.received),i.duplicate_of||null,i.path,i.sha256,i.evidence||all.find(p=>p.day===i.day&&p.images.includes(i.id))?.received_evidence||null]);});
fmt(sources,'A5:A'+endSource,dayfmt);fmt(sources,'E5:E'+endSource,timefmt);
const notes=[
 ['更新方式','仅在你发来新图时，归档新方案，并复核之前仍待开奖的场次。','不安排定时任务，不主动查微信，不代下单。优先采用可核验的原始转发时间，缺少该证据时使用本次发图时间，并注明出处。'],
 ['起点','从2026年12月6日开始记录能证明收单时间的方案。','截图中更早的行另存于《各家历史方案参考.xlsx》，不计入赛前观察。'],
 ['样本单位','每个来源、每个系列、每一单分别登记。','一图多单分行，同一来源同一方案的重复转发只计一次。'],
 ['赛前条件','能证实的收到时间须早于该单所有比赛中最早一次开球。','两者同一分钟且无法确认先后，保守列为迟到。时间缺失列为时间待证。'],
 ['完整性','已收到的赛前方案一直保留，命中、未中同样记。','没有可核验的新图就不补写。后发战绩、晒票和预印结果不能反推为赛前收到。'],
 ['比赛口径','按中国体育彩票的对应玩法及常规时间赛果核对。','先确认销售日、编号、队伍及主客顺序。延期留待，官方取消另列为无效。'],
 ['复式和串关','同一场列出的多个主选取其中之一，串关需要每场均中。','双平按全场平或竞彩让平。让球按官方主队让球数。半全场的“平胜”要求半场平、全场主胜。'],
 ['进球和比分','“1/3球”只选1或3球。“2/3球”只选2或3球。','比分按主队在前。半全场和比分均以相应玩法的官方开奖结果为准。'],
 ['主选与防守','单独写“防”的比分只中防守时记为“仅防守”。','主选率分母含主选命中、仅防守、未中。待核、无效、迟到、时间待证均不进入。'],
 ['五彩石半全场','“上半场平”包括平胜、平平、平负。','若开出平负，方向算中。图片称保本，实际分注未知，不将其记成盈利。'],
 ['金额','原图列出的投入、预计、奖金、收益或SP值按原数保留。','这些值不作本人的投注或实收。没有实际票据、赔率和分注依据时不计算实际盈亏。'],
 ['扫盘','指导员每场以首选计入主表，次选单列。辉辉每场以胜平负栏计入主表。','扫盘分项页分别判定进球、半全场及比分，并给出覆盖率。缺少赔率与分注的方案不模拟盈利。'],
 ['历史摘要','各家总览并列往期命中率、报价范围及模拟盈亏。各家页第3行给出同口径摘要。','汇总率按命中和未中期数合计，平均赔率按有报价的原图行数加权。无报价且无法计资的期数不进入模拟盈亏。'],
 ['比较','本册按图片可辨认的来源和系列分别归档。龙吟3.0、特殊指数足球和高速公路足球均标示属于龙吟团队。','同名品牌下的系列可分别比较。不同品牌同选仍分开记录，不能当作多次独立验证。'],
 ['可追溯性','每日原图、微信收到时间、原图末栏、官方赛果回执均与当日方案对应。','若原图更正，保留旧版本和更正时间。开球后更正不覆盖赛前选择。']
];
init(rules,[148,480,525],notes.length+8);tab(rules,C.muted);title(rules,3,'收单与判定口径','保留能核对的事实，也保留暂时不能判断的项目。');
hd(rules,4,['项目','处理办法','边界与例外']);body(rules,5,4+notes.length,'C');notes.forEach((line,i)=>row(rules,i+5,line));rules.getRange('A5:C'+(4+notes.length)).format.rowHeight=45;rules.getRange('B5:C'+(4+notes.length)).format.wrapText=true;rules.freezePanes.freezeRows(4);
const {buildSweepTab,sweepKey}=await import(pathToFileURL(path.join(root,'维护','生成扫盘分项.mjs')).href);
const panelPlans=new Map(all.filter(p=>p.legs.length===1).map(p=>[sweepKey(p.group,p.day,p.legs[0].number),p]));
const sweep=await buildSweepTab(wb,root,'live',{plans:panelPlans,matches});
let watch=null;
if(watchSh){
 const {buildWatch}=await import(pathToFileURL(path.join(root,'维护','赛前重点观察.mjs')).href);
 watch=buildWatch({sheet:watchSh,cohorts,plans:all,gSheets,T:{col,cv,fo,row,fmt,ref,quoted,merge,init,title,hd,body,tab,dt,C}});
}
const finalsView=finalReview?await buildFinalReview({root,sh:finalReview,finals:finalScores,s,mSheet,l,gSheets,groups,all,mArr,watchSh,sweep,T:{col,cv,fo,fmt,ref,quoted,merge,init,title,hd,body,tab,C,dt}}):null;
let historicalTab=null;
if(histReview){
 const {buildHistoricalReview}=await import(pathToFileURL(path.join(root,'维护','四六货历史核对.mjs')).href);
 const g='四六货', family=gSheets.has(g)?{sh:gSheets.get(g),last:4+groups.get(g).length}:null;
 historicalTab=buildHistoricalReview({data:historyReviewData,sh:histReview,home:s,family,T:{col,cv,fo,fmt,ref,quoted,merge,init,title,hd,body,tab,C,dt,row}});
}
const {basketballTab}=await import(pathToFileURL(path.join(root,'维护','生成篮球分表.mjs')).href);
if(await basketballTab(wb,root,false)){
 merge(s,total+4,7,13,null);fo(s,'G'+(total+4),'HYPERLINK("#\'篮球收单\'!A1","查看篮球收单与赛程")');s.getRange('G'+(total+4)).format.font.color=C.blue;
}
wb.recalculate();sweep.verify?.();historicalTab?.verify();
if(watch&&process.env.WATCH_TEST==='1'){
 const readCell=(sh,c)=>sh.getRange(c).values[0][0];
 for(const type of ['单一报价','分注待核']){
  const test=watch.details.find(({p,r})=>readCell(watchSh,'K'+r)===type&&p.verdict==='待开奖'&&(type!=='单一报价'||readCell(watchSh,'A'+r)==='重点观察'));if(!test)continue;
  const {p,r,c}=test,gs=gSheets.get(p.group),addr='G'+p.r,saved=gs.getRange(addr).formulas[0][0],base=readCell(watchSh,'I'+watch.core);
  for(const result of ['未中','命中']){
   cv(gs,addr,result);wb.recalculate();const priced=type==='单一报价',actual=readCell(watchSh,'N'+r),expected=priced?(result==='未中'?-c.unit:Math.round(c.unit*p.shown_amount/p.shown_stake*100)/100-c.unit):null;
   if((actual===''||actual==null?null:actual)!==expected||readCell(watchSh,'M'+r)!==(priced?1:0)||(priced&&readCell(watchSh,'I'+watch.core)!==base+1))throw Error('赛前名单模拟结算测试失败 '+type+' '+result+' '+actual+' '+expected);
  }
  gs.getRange(addr).formulas=[[saved]];wb.recalculate();if(readCell(watchSh,'I'+watch.core)!==base)throw Error('赛前观察恢复失败');
 }
 console.log('已核对赛前模拟的命中、未中、分注不明和恢复待核');
}
const check=(x,y,t)=>{if(x!==y)throw Error(t+' 预期 '+String(y)+'，计算结果 '+String(x));};
for(const p of all){const sh=gSheets.get(p.group);check(sh.getRange('F'+p.r).values[0][0],p.elig,p.id+' 是否赛前');check(sh.getRange('G'+p.r).values[0][0],p.verdict,p.id+' 赛果');}
const t=metrics(all),ex=[all.length,t.n,t.done,t.hit,t.cover,t.miss,t.done?t.hit/t.done:'',t.wait,t.invalid,t.late,t.unk];
for(const [sh,r] of [[s,total],[v,srTotal]]){const val=sh.getRange('C'+r+':M'+r).values[0];const exp=[...ex];
 if(sh===s&&finalsView){
  const finalVals=finalReview.getRange('C'+finalsView.total+':E'+finalsView.total).values[0],sum=finalVals.reduce((a,b)=>a+b,0);
  exp.splice(3,4,...finalVals,sum?finalVals[0]/sum:'');
  check(s.getRange('G5').values[0][0],sum,'首页完场总数');check(s.getRange('J5').values[0][0],t.done,'首页正式总数');
  const formal=s.getRange('X'+r+':AA'+r).values[0];[t.hit,t.cover,t.miss,t.done?t.hit/t.done:''].forEach((x,i)=>check(formal[i]??'',x,'首页正式明细'));
 }
 exp.forEach((x,i)=>check(val[i]??'',x,sh.name+' '+col(i+3)+r));}
const ins=await wb.inspect({kind:'region',sheetId:'各家总览',range:'A'+total+':M'+total,maxChars:750,tableMaxRows:1,tableMaxCols:13});console.log(ins.ndjson);
const staging=path.join(root,'.各家方案观察-'+process.pid+'.xlsx');
await (await SpreadsheetFile.exportXlsx(wb)).save(staging);if(await destHash()!==initialHash)throw Error('观察表在生成期间被另行保存，尚未覆盖原件');await fs.rename(staging,dest);
await fs.unlink(staging+'.inspect.ndjson').catch(e=>{if(e.code!=='ENOENT')throw e;});
if(preview){const img=await wb.render({sheetName:s.name,range:'A1:W14',scale:1,format:'png'});await fs.writeFile(preview,new Uint8Array(await img.arrayBuffer()));}
if(preview&&histReview){const img=await wb.render({sheetName:histReview.name,range:'A1:M19',scale:1,format:'png'});await fs.writeFile(path.join(path.dirname(preview),'四六货历史核对.png'),new Uint8Array(await img.arrayBuffer()));}
if(watch&&process.env.RANK_PREVIEW_DIR){
 for(const [label,rr] of [['重点观察','A1:U'+watch.all],['入选逐单','A'+(watch.detailHead-3)+':Q'+(watch.detailHead+Math.min(6,watch.details.length))]]){
  const img=await wb.render({sheetName:watchSh.name,range:rr,scale:1,format:'png'});await fs.writeFile(path.join(process.env.RANK_PREVIEW_DIR,label+'.png'),new Uint8Array(await img.arrayBuffer()));
 }
}
console.log(JSON.stringify({文件:dest,来源:groups.size,系列:series.size,原图:pictures.length,方案:all.length,赛前:t.n,已核:t.done,迟到:t.late}));
