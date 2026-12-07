import fs from 'node:fs/promises';
import path from 'node:path';
import {pathToFileURL} from 'node:url';
import {createHash} from 'node:crypto';
import {execFile} from 'node:child_process';
import {promisify} from 'node:util';
import {Workbook,SpreadsheetFile} from '@oai/artifact-tool';
const root=process.argv[2], preview=process.argv[3];
const dest=path.join(root,'各家历史方案参考.xlsx'),digest=b=>createHash('sha256').update(b).digest('hex');
async function priorHash(){try{return digest(await fs.readFile(dest));}catch(e){if(e.code==='ENOENT')return null;throw e;}}
const before=await priorHash(),unit=Number(process.env.HIST_UNIT||1000);
if(!Number.isFinite(unit)||unit<=0)throw Error('每期模拟金额须为正数');
const dataDir=path.join(root,'历史资料'),files=(await fs.readdir(dataDir)).filter(x=>x.endsWith('_往期转录.json')).sort();
const src=[],all=[],families=new Map(),series=new Map(),ids=new Set(),seen=new Map();
for(const f of files){
 const d=JSON.parse(await fs.readFile(path.join(dataDir,f),'utf8'));
 const pics=new Map();
 for(const s of d.sources){const b=await fs.readFile(path.join(root,s.path));if(createHash('sha256').update(b).digest('hex')!==s.sha256)throw Error('原图校验不符 '+s.path);if(s.duplicate_file){const b2=await fs.readFile(path.join(root,s.duplicate_file));if(!b2.equals(b))throw Error('重复图不一致 '+s.path);}
  s.batch=d.batch;pics.set(s.id,s);src.push(s);
 }
 for(const r of d.rows){
  const s=pics.get(r.source_id);if(!s||s.group!==r.group||s.series!==r.series||r.date>d.scope_end||r.date>=d.batch||!r.image_row||!Object.hasOwn(r,'result_printed'))throw Error('历史条目不完整或日期越界 '+r.id);
  if(ids.has(r.id))throw Error('记录编号重复 '+r.id);ids.add(r.id);
  const key=[r.group,r.series,r.date,r.day_index,r.plan??'',r.kind].join('\t');
  if(seen.has(key))continue;
  seen.set(key,d.batch);const rec={...r,src:s};all.push(rec);
  const sk=r.group+'\t'+r.series;if(!families.has(r.group))families.set(r.group,new Map());if(!series.has(sk))series.set(sk,[]);
  if(!families.get(r.group).has(r.series))families.get(r.group).set(r.series,series.get(sk));series.get(sk).push(rec);
 }
}
if(!all.length)throw Error('缺少历史资料');
const wb=Workbook.create(),summary=wb.worksheets.add('历史汇总'),hitSheet=wb.worksheets.add('命中率榜'),netSheet=wb.worksheets.add('模拟盈亏榜'),ix=wb.worksheets.add('历史索引'),tabs=new Map();
for(const g of families.keys())tabs.set(g,wb.worksheets.add(g));
const archive=wb.worksheets.add('原图与说明');
const {buildSweepTab,sweepKey}=await import(pathToFileURL(path.join(root,'维护','生成扫盘分项.mjs')).href);
const sweep=await buildSweepTab(wb,root,'history');
const {basketballTab}=await import(pathToFileURL(path.join(root,'维护','生成篮球分表.mjs')).href);
const hoops=await basketballTab(wb,root,true);
const C={navy:'#233B4B',ink:'#263D48',sand:'#F3EDE2',copper:'#775A32',faint:'#F4F7F7',light:'#E6F0EE',green:'#245D57',warn:'#FFF0C5',warnText:'#705319',muted:'#566D73',blue:'#175C82',white:'#FFFFFF'};
const dnum=x=>Date.parse(x+'T00:00:00Z')/86400000+25569;
const dtfmt='yyyy-mm-dd',numfmt='#,##0';
const quote=t=>'"'+t.replaceAll('"','""')+'"',shref=s=>"'"+s.replaceAll("'","''")+"'!",col=n=>{let z='';for(;n;n=Math.floor((n-1)/26))z=String.fromCharCode((n-1)%26+65)+z;return z;};
const cell=(s,a,v)=>s.getRange(a).values=[[v]],fx=(s,a,v)=>s.getRange(a).formulas=[['='+v]];
const write=(s,r,a)=>s.getRangeByIndexes(r-1,0,a.length,a[0].length).values=a;
function merge(s,r,c1,c2,txt){const z=s.getRange(col(c1)+r+':'+col(c2)+r);z.merge();if(txt!=null)cell(s,col(c1)+r,txt);return z;}
function init(s,widths,rows){const z=s.getRange('A1:'+col(widths.length)+rows);z.format.font.name='Arial';z.format.font.size=10;z.format.font.color=C.ink;z.format.rowHeight=23;z.format.verticalAlignment='center';s.showGridLines=false;widths.forEach((w,i)=>s.getRange(col(i+1)+'1:'+col(i+1)+rows).format.columnWidthPx=w);}
function title(s,n,t,sub){let z=merge(s,1,1,n,t);z.format.fill=C.navy;z.format.font.bold=true;z.format.font.size=17;z.format.font.color=C.white;z.format.rowHeight=38;z=merge(s,2,1,n,sub);z.format.fill=C.sand;z.format.font.color=C.copper;z.format.rowHeight=30;}
function header(s,r,a){write(s,r,[a]);const z=s.getRange('A'+r+':'+col(a.length)+r);z.format.rowHeight=27;z.format.fill=C.copper;z.format.font.bold=true;z.format.font.color=C.white;z.format.horizontalAlignment='center';}
function link(s,a,target,label){fx(s,a,'HYPERLINK('+quote(target)+','+quote(label)+')');s.getRange(a).format.font.color=C.blue;}
function tStyle(sh,rg,id){const t=sh.tables.add(rg,true,id);t.style='TableStyleLight1';t.showFilterButton=true;}
const heads=['原表日期','系列','同日序','方案转录','图示投入','图示金额 / SP','图示比分','原图末栏','记录类别','转录情况','原表方式','原图 · 日期行','对照原图','备注','自报判定','未中期数','已判期数','图奖下限','图奖上限','图赔率低','图赔率高','可算期数','模拟投入','模拟返还低','模拟返还高','模拟净额低','模拟净额高'];
const mh=['来源','自报命中率','平均赔率下限','模拟净盈亏下限（元）','模拟净盈亏上限','模拟投入','返还下限','可算期数','已判期数','命中期','未中期','保本期','待判行','未计资期','报价行','平均赔率上限','返还上限','净回报率下限','逐行命中率','逐行净盈亏下限','方案行','未中行','计资行'];
const {wins,aliases,misses}=JSON.parse(await fs.readFile(path.join(root,'维护','历史末栏标记.json'),'utf8'));
const overrides=new Map(JSON.parse(await fs.readFile(path.join(root,'维护','末栏补判.json'),'utf8')).rows.map(r=>[r.id,r]));
const hitLabel=(g,s)=>wins[s]||wins[g]||'';
const digitOf=mark=>Number(String(mark).match(/[1-9][0-9]*/)?.[0]||0);
// 普通数字及“否N”随 Excel 单元格重算。带其他文字的实际写法也按其中的数字展开。
const wordLoss=new Map(Object.entries(misses));
for(const rec of all){
 const mark=String(rec.result_printed??'').trim();
 if(rec.kind==='方案'&&!rec.sweep_grade&&!/^(?:否)?[1-9][0-9]*$/.test(mark)&&digitOf(mark)&&!wordLoss.has(mark))wordLoss.set(mark,digitOf(mark));
}
const cs=shref(summary.name)+'$B$4',unitOk='AND(ISNUMBER('+cs+'),'+cs+'>0)';
const moneyFmt='#,##0.00;[Red]-#,##0.00;0.00',netFmt='+#,##0.00;[Red]-#,##0.00;0.00',pctFmt='0.00%',oddsFmt='0.00"倍"';
const info=new Map(),familyInfo=new Map();
const dateMin=all.reduce((a,r)=>a<r.date?a:r.date,'9999-12-31'),dateMax=all.reduce((a,r)=>a>r.date?a:r.date,'');
function metricFormats(sh,a,b){
 for(const [columns,fmt] of [[['B','R','S'],pctFmt],[['C','P'],oddsFmt],[['D','E','T'],netFmt],[['F','G','Q'],moneyFmt],[['H','I','J','K','L','M','N','O','U','V','W'],numfmt]])
  for(const c of columns)sh.getRange(c+a+':'+c+b).setNumberFormat(fmt);
}
function metrics(sh,r,kind,first,last,criterion){
 const range=c=>'$'+c+'$'+first+':$'+c+'$'+last;
 const sumCol=c=>criterion?'SUMIF('+range('B')+',$A'+r+','+range(c)+')':'SUM('+range(c)+')';
 const cnt=(c,val)=>criterion?'COUNTIFS('+range('B')+',$A'+r+','+range(c)+','+quote(val)+')':'COUNTIF('+range(c)+','+quote(val)+')';
 const totals=kind==='rollup';
 const out={};
 for(const [col1,detailCol,op] of [['H','V','sum'],['I','Q','sum'],['J','O','命中'],['K','P','sum'],['L','O','保本'],['M','O','待判'],['O','T','>0'],['U','I','方案'],['V','O','未中'],['W','V','>0']])out[col1]=totals?'SUM('+range(col1)+')':op==='sum'?sumCol(detailCol):cnt(detailCol,op);
 out.N='I'+r+'-H'+r;
 out.B='IF(J'+r+'+K'+r+'=0,"",J'+r+'/(J'+r+'+K'+r+'))';
 out.S='IF(J'+r+'+V'+r+'=0,"",J'+r+'/(J'+r+'+V'+r+'))';
 for(const [to,detailCol] of [['C','T'],['P','U']]){
  let numerator=totals?'SUMPRODUCT('+range(to)+','+range('O')+')':sumCol(detailCol);
  out[to]='IF(O'+r+'=0,"",'+numerator+'/O'+r+')';
 }
 for(const [to,detailCol] of [['F','W'],['G','X'],['Q','Y']])out[to]='IF(AND(H'+r+'>0,'+unitOk+'),'+(totals?'SUM('+range(to)+')':sumCol(detailCol))+',"")';
 for(const [to,ret] of [['D','G'],['E','Q']])out[to]='IF(ISNUMBER(F'+r+'),ROUND('+ret+r+'-F'+r+',2),"")';
 out.R='IF(ISNUMBER(F'+r+'),D'+r+'/F'+r+',"")';
 out.T='IF(ISNUMBER(G'+r+'),ROUND(G'+r+'-W'+r+'*'+cs+',2),"")';
 for(const [c,f] of Object.entries(out))fx(sh,c+r,f);
}
function detailFormula(r,g,seriesName,sr,rec){
 const own=hitLabel(g,seriesName),last='H'+r,cat='O'+r,kind='I'+r,p='P'+r;
 const textNum='IF(LEFT('+last+',1)="否",MID('+last+',2,20),'+last+')';
 const lossNumber='IFERROR(VALUE('+textNum+'),0)';
 const normalized='SUBSTITUTE(SUBSTITUTE(SUBSTITUTE(F'+r+',"-","–"),"—","–"),"～","–")';
 const bound=(high)=>'IF(OR('+kind+'<>"方案",F'+r+'=""),"",IF(ISNUMBER(F'+r+'),F'+r+',IFERROR(VALUE('+ (high?'MID('+normalized+',FIND("–",'+normalized+')+1,40)':'LEFT('+normalized+',FIND("–",'+normalized+')-1)')+'),IFERROR(VALUE(F'+r+'),""))))';
 const isNumberMark='AND('+lossNumber+'>=1,EXACT('+textNum+'&"",TEXT('+lossNumber+',"0")),MOD('+lossNumber+',1)=0)';
 const matchAny=labels=>labels.length?'OR('+labels.map(x=>last+'='+quote(x)).join(',')+')':'FALSE';
 let missCount='IF('+isNumberMark+','+lossNumber+',0)';
 for(const n of new Set(wordLoss.values())){
  const labels=[...wordLoss].filter(([,v])=>v===n).map(([k])=>k);
  missCount='IF('+matchAny(labels)+','+n+','+missCount+')';
 }
 const hit=matchAny([own,...(aliases[g]||[])].filter(Boolean)),ov=overrides.get(rec.id);
 const panelRow=rec.sweep_grade?sweep.rows.get(sweepKey(g,rec.date,rec.sweep_number)):null;
 if(rec.sweep_grade&&!panelRow)throw Error('缺少扫盘分项 '+rec.id);
 const verdict='IF('+kind+'<>"方案","休息",'+(ov?quote(ov.verdict):panelRow?"'扫盘分项'!G"+panelRow:'IF('+hit+',"命中",IF('+last+'="人工保本","保本",IF('+missCount+'>0,"未中","待判")))')+')';
 const odds='IF(AND('+kind+'="方案",ISNUMBER(E'+r+'),E'+r+'>0,ISNUMBER(R'+r+'),ISNUMBER(S'+r+'),R'+r+'>=E'+r+',S'+r+'>=R'+r+'),R'+r+'/E'+r+',"")';
 const units='IF(OR($O$'+sr+'=0,Q'+r+'=0),0,IF(AND('+cat+'="命中",NOT(ISNUMBER(T'+r+'))),0,Q'+r+'))';
 const ret=(c)=>'IF(NOT(ISNUMBER(W'+r+')),"",IF('+cat+'="未中",0,IF('+cat+'="保本",W'+r+',ROUND('+cs+'*'+c+r+',2))))';
 return [verdict,'IF('+cat+'="未中",'+(ov?Number(ov.n||1):panelRow?1:missCount)+',0)','IF('+cat+'="未中",'+p+',IF(OR('+cat+'="命中",'+cat+'="保本"),1,0))',bound(false),bound(true),odds,'IF(ISNUMBER(T'+r+'),S'+r+'/E'+r+',"")',units,'IF(AND(V'+r+'>0,'+unitOk+'),ROUND(V'+r+'*'+cs+',2),"")',ret('T'),ret('U'),'IF(ISNUMBER(W'+r+'),ROUND(X'+r+'-W'+r+',2),"")','IF(ISNUMBER(W'+r+'),ROUND(Y'+r+'-W'+r+',2),"")'].map(f=>'='+f);
}
function emphasize(sh,r){const q=sh.getRange('A'+r+':W'+r);q.format.fill=C.light;q.format.font.bold=true;q.format.font.color=C.green;q.format.rowHeight=27;sh.getRange('B'+r+':E'+r).format.font.bold=true;}
let gi=0;
for(const [g,ss] of families){
 const sh=tabs.get(g),rows=[...ss.values()].flatMap(arr=>arr.sort((a,b)=>b.date.localeCompare(a.date)||a.day_index-b.day_index));
 const multi=ss.size>1,subLast=5+(multi?ss.size:0),head=subLast+3,begin=head+1,end=head+rows.length;
 familyInfo.set(g,{begin,end,subLast});
 const names=[...ss.keys()];names.forEach((n,i)=>info.set(g+'\t'+n,{sr:multi?6+i:5,begin,end}));
 const hasSY=rows.some(rec=>rec.cumulative_printed!=null),lastCol=hasSY?'AB':'AA';
 const periods=new Map();
 for(const picture of src.filter(x=>x.group===g))
  for(const rec of picture.period_summaries||[])periods.set(picture.series+'\t'+rec.period,{...rec,series:picture.series});
 init(sh,[156,158,105,270,130,113,116,101,97,91,93,120,93,341,104,108,112,103,118,125,103,95,104,118,118,126,126,...(hasSY?[154]:[])],end+(periods.size?4+periods.size:1));sh.tabColor=C.green;
 title(sh,9,g+'  /  历史统计与方案',rows.some(r=>r.sweep_grade)?(g==='指导员初盘'?'主表按首选统计。次选单列。':'主表按胜平负栏统计，四种玩法各自复核。')+' 两家扫盘均无图示赔率，无法测算跟买盈亏。':'发布者自报。命中率按连挂期数展开，保本单列。模拟按统一金额等额跟买，各单赔率按含本金返还折算。');
 link(sh,'A3',"#'历史汇总'!A1",'返回各家汇总');link(sh,'B3',"#'历史索引'!A1",'查看全系列索引');cell(sh,'D3','每期模拟金额（元）');fx(sh,'E3',cs);sh.getRange('E3').setNumberFormat(moneyFmt);merge(sh,3,6,9,'在「历史汇总」的 B4 可同时调整所有来源。');
 if(rows.some(r=>r.sweep_grade)){link(sh,'J3',"#'扫盘分项'!A1",'查看扫盘分项');}
 header(sh,4,['来源或系列',...mh.slice(1)]);cell(sh,'A5',multi?'本家合计':names[0]);
 if(multi)names.forEach((n,i)=>cell(sh,'A'+(6+i),n));
 const values=rows.map((r,i)=>{r.excelRow=i+begin;return [dnum(r.date),r.series,r.day_index,r.plan??null,r.stake_printed??null,r.amount_printed??null,r.score_printed??null,r.result_printed,r.kind,r.quality,r.method??null,'图'+r.source_id+' · 第'+r.image_row+'行',null,r.note??null];});write(sh,begin,values);
 const detailHeads=hasSY?[...heads,'图示累计 SY（元）']:heads,headerRange='A'+head+':'+lastCol+end;
 if(hasSY){detailHeads[5]='图示金额 PL';const sy=sh.getRange('AB'+begin+':AB'+end);sy.values=rows.map(r=>[r.cumulative_printed??null]);sy.setNumberFormat(numfmt);}
 header(sh,head,detailHeads);tStyle(sh,headerRange,'HistFamily'+(++gi));header(sh,head,detailHeads);
 const rr=sh.getRange('M'+begin+':M'+end);rr.formulas=rows.map(r=>['=HYPERLINK('+quote(r.src.path)+',"查看原图")']);rr.format.font.color=C.blue;
 sh.getRange('O'+begin+':AA'+end).formulas=rows.map((r,i)=>detailFormula(i+begin,g,r.series,info.get(g+'\t'+r.series).sr,r));
 metrics(sh,5,'detail',begin,end,false);if(multi)names.forEach((n,i)=>metrics(sh,6+i,'detail',begin,end,true));
 metricFormats(sh,5,subLast);emphasize(sh,5);
 const n1=merge(sh,subLast+1,1,9,null);
 fx(sh,'A'+(subLast+1),'IF(O5=0,"本家无有效图示赔率，金额留空，只统计赛果。",IF(OR(N5>0,M5>0),"本家有缺价或待判记录。净盈亏只覆盖可算期数，不能据此确定全部跟买的盈亏。","已判期均能模拟。净盈亏低、高分别按图示奖金下限、上限计算。"))');
 n1.format.fill=C.warn;n1.format.font.color=C.warnText;n1.format.rowHeight=23;
 merge(sh,subLast+2,1,9,hasSY?'PL 除以原图当期投入得到含本赔率。最右列 SY 是发布者的累计值，不参与等额模拟。':'以下为原图转录。右侧列出判定、折算期数、赔率和每笔模拟收支，同日不同方案分别计算。');
 sh.getRange('A'+begin+':A'+end).setNumberFormat(dtfmt);sh.getRange('E'+begin+':F'+end).setNumberFormat(numfmt);sh.getRange('C'+begin+':C'+end).format.horizontalAlignment='center';sh.getRange('G'+begin+':H'+end).format.horizontalAlignment='center';
 sh.getRange('T'+begin+':U'+end).setNumberFormat(oddsFmt);sh.getRange('W'+begin+':Y'+end).setNumberFormat(moneyFmt);sh.getRange('Z'+begin+':AA'+end).setNumberFormat(netFmt);
 for(const [i,r] of rows.entries()){
  const n=i+begin;if(i%2===1)sh.getRange('A'+n+':'+lastCol+n).format.fill=C.faint;
  if(r.quality==='部分遮挡'){const z=sh.getRange('J'+n);z.format.fill=C.warn;z.format.font.color=C.warnText;}
  if(r.kind==='休息说明'){const z=sh.getRange('I'+n);z.format.fill=C.sand;z.format.font.color=C.copper;}
  if(r.note||r.plan?.length>36){sh.getRange('A'+n+':AA'+n).format.rowHeight=r.note?.length>47?41:31;sh.getRange('N'+n).format.wrapText=true;sh.getRange('D'+n).format.wrapText=true;}
 }
 sh.freezePanes.freezeRows(head);
 if(periods.size){
  const caption=merge(sh,end+2,1,9,'发布方年、月汇总。缺少逐单明细和报价，单列展示，不计入上方逐单命中率和模拟盈亏。');
  caption.format.fill=C.sand;caption.format.font.color=C.copper;
  link(sh,'J3','#'+shref(sh.name)+'A'+(end+2),'查看年、月汇总');
  header(sh,end+3,['期间','系列','出单','命中','未中','单月最长连中','单月最长连挂','图示标记']);
  write(sh,end+4,[...periods.values()].map(p=>[p.period,p.series,p.issued,p.hits,p.misses,p.monthly_longest_hit,p.monthly_longest_miss,p.result_printed]));
 }
}
const mainHead=9,mainFirst=10,mainEnd=mainFirst+families.size-1,grand=mainEnd+1;
const {buildRanks,rankHead}=await import(pathToFileURL(path.join(root,'维护','历史排名.mjs')).href);
const rankRule=JSON.parse(await fs.readFile(path.join(root,'维护','重点观察条件.json'),'utf8'));
init(summary,[150,110,112,166,146,144,144,100,112,110,90,85,90,98,95,110,149,115,117,146,95,93,93,90,98,88,98,115],grand+7);summary.tabColor=C.navy;
title(summary,8,'各家历史表现汇总',dateMin+' 至 '+dateMax+'　　足球 '+families.size+' 家来源，'+series.size+' 个系列。多数结果为发布者自报，篮球单列。');
cell(summary,'A4','每期模拟投入（元）');cell(summary,'B4',unit);summary.getRange('B4').setNumberFormat(moneyFmt);let input=summary.getRange('B4');input.format.fill='#DDECF8';input.format.font.bold=true;input.format.font.color=C.blue;
input.dataValidation={rule:{type:'decimal',operator:'greaterThan',formula1:0}};
merge(summary,4,3,6,'修改蓝色金额后，所有来源和系列的模拟收支会同步重算。');link(summary,'G4',"#'历史索引'!A1",'查看 30 系列明细'.replace('30',String(series.size)));link(summary,'H4',"#'原图与说明'!A1",'统计口径');
merge(summary,5,1,8,'数字 N 或“否N”按连续未中 N 期计算。命中率为命中期数除以命中与未中期数之和。保本和待判单列。');
if(hoops){merge(summary,4,9,10,null);link(summary,'I4',"#'篮球历史'!A1",'查看篮球历史');}
header(summary,6,['汇总范围',...mh.slice(1,9)]);cell(summary,'A7','全部来源');
for(let i=2;i<=9;i++){const c=col(i);fx(summary,c+'7','IF(ISNUMBER('+c+grand+'),'+c+grand+',"")');}
metricFormats(summary,7,7);emphasize(summary,7);
merge(summary,8,1,9,'点击来源查看明细。赔率为每条有效报价的含本倍数，奖金区间分列低、高。净盈亏只覆盖可算期数。右侧另列未中、待判及逐行对照。');
header(summary,mainHead,mh);
for(const [i,g] of [...families.keys()].entries()){
 const r=mainFirst+i,s=shref(g);link(summary,'A'+r,'#'+s+'A1',g);
 for(let ci=2;ci<=mh.length;ci++){const c=col(ci),a=s+'$'+c+'$5';fx(summary,c+r,'IF(ISNUMBER('+a+'),'+a+',"")');}
 if(i%2)summary.getRange('A'+r+':W'+r).format.fill=C.faint;
}
header(summary,mainHead,[...mh,...rankHead]);tStyle(summary,'A'+mainHead+':AB'+mainEnd,'HistFamilySummary');header(summary,mainHead,[...mh,...rankHead]);
cell(summary,'A'+grand,'全部来源合计');metrics(summary,grand,'rollup',mainFirst,mainEnd,false);metricFormats(summary,mainFirst,grand);emphasize(summary,grand);
merge(summary,3,1,1+1,null);link(summary,'A3','#'+shref(summary.name)+'A'+grand,'查看全部合计');merge(summary,3,3,8,'各来源独立跟买。同一比赛被多家选中时，分别计投入和返还。');
merge(summary,grand+2,1,9,'可算投入等于可算期数乘以每期金额。返还含本金，净盈亏等于返还减去投入。奖金区间不取中点。');
merge(summary,grand+3,1,9,'未计资期只含已判赛果。一个系列完全没有有效赔率时，整系列不计金额。其余系列中未中按零返还，保本只退本金，缺赔率的命中行不计金额。');
merge(summary,grand+4,1,9,'逐行对照仅改变未中的计数，每个有数字的可见行算一次未中。截图可以选择性展示，此处无法确定买下所有真实发单的结果。');
summary.freezePanes.freezeRows(mainHead);
buildRanks({summary,hitSheet,netSheet,lo:mainFirst,hi:mainEnd,rule:rankRule,dateMin,dateMax,tools:{col,cell,fx,merge,init,title,header,link,tStyle,quote,shref,C}});
const sStart=9,sEnd=sStart+series.size-1,sT=sEnd+1;
init(ix,[117,164,113,113,87,85,83,83,93,103,104,108,143,140,94,102],sT+5);ix.tabColor=C.copper;
const minDate=all.reduce((a,r)=>a<r.date?a:r.date,'9999-12-31'),maxDate=all.reduce((a,r)=>a>r.date?a:r.date,'');
title(ix,10,'倪發財转发方案  /  历史参考',minDate+' 至 '+maxDate+'　·　截图中往期的原始记载，不能证明当时已经发单。');
const cards=[['历史方案','E'+sT],['其中部分遮挡','F'+sT],['休息说明','G'+sT],['来源家数',String(families.size)],['系列数',String(series.size)]];
cards.forEach(([lab,expr],i)=>{let a=2*i+1,z=merge(ix,4,a,a+1,lab);z.format.fill=C.light;z.format.font.color=C.green;z.format.font.bold=true;z.format.horizontalAlignment='center';z=merge(ix,5,a,a+1,null);z.format.fill=C.light;z.format.font.bold=true;z.format.font.size=17;z.format.font.color=C.navy;z.format.horizontalAlignment='center';z.format.rowHeight=32;fx(ix,col(a)+'5',expr);});
merge(ix,7,1,3,null);link(ix,'A7','各家方案观察.xlsx','打开从12月6日起的赛前观察表 ↗');merge(ix,7,4,6,null);link(ix,'D7',"#'历史汇总'!A1",'查看各家历史汇总');merge(ix,7,7,12,'点“看明细”跳到系列第一条记录。右侧列有各系列的自报表现。');
const ih=['来源','系列','最早日期','最晚日期','历史方案','其中遮挡','休息说明','原图号','看明细','看原图','自报命中率','平均赔率低','模拟净盈亏低','模拟净盈亏高','可算期数','已判期数'];header(ix,8,ih);
let pos=sStart;
for(const arr of series.values()){
 const r=pos++,first=arr[0],last=arr.at(-1),ss=shref(first.group),{sr,begin,end}=info.get(first.group+'\t'+first.series),rng=c=>ss+'$'+c+'$'+begin+':$'+c+'$'+end;
 write(ix,r,[[first.group,first.series,null,null,null,null,null,first.src.id,null,null]]);
 fx(ix,'C'+r,'_xlfn.MINIFS('+rng('A')+','+rng('B')+',$B'+r+')');fx(ix,'D'+r,'_xlfn.MAXIFS('+rng('A')+','+rng('B')+',$B'+r+')');
 for(const [c,x,key] of [['E','I','方案'],['F','J','部分遮挡'],['G','I','休息说明']])fx(ix,c+r,'COUNTIFS('+rng('B')+',$B'+r+','+rng(x)+','+quote(key)+')');
 fx(ix,'I'+r,'HYPERLINK('+quote('#'+ss+'A')+'&(MATCH($B'+r+','+rng('B')+',0)+'+(begin-1)+'),"看明细 →")');ix.getRange('I'+r).format.font.color=C.blue;
 link(ix,'J'+r,first.src.path,'看原图 ↗');
 for(const [dst,from] of [['K','B'],['L','C'],['M','D'],['N','E'],['O','H'],['P','I']]){const a=ss+'$'+from+'$'+sr;fx(ix,dst+r,'IF(ISNUMBER('+a+'),'+a+',"")');}
 if(r%2===0)ix.getRange('A'+r+':P'+r).format.fill=C.faint;
}
ix.getRange('C'+sStart+':D'+sEnd).setNumberFormat(dtfmt);tStyle(ix,'A8:P'+sEnd,'HistSeriesIndex');header(ix,8,ih);
ix.getRange('K'+sStart+':K'+sT).setNumberFormat(pctFmt);ix.getRange('L'+sStart+':L'+sT).setNumberFormat(oddsFmt);ix.getRange('M'+sStart+':N'+sT).setNumberFormat(netFmt);
ix.getRange('G'+sStart+':H'+sEnd).format.horizontalAlignment='center';
cell(ix,'A'+sT,'全部历史记录');for(const c of ['E','F','G'])fx(ix,c+sT,'SUM('+c+sStart+':'+c+sEnd+')');
for(const [a,b] of [['K','B'],['L','C'],['M','D'],['N','E'],['O','H'],['P','I']]){const ref=shref(summary.name)+b+grand;fx(ix,a+sT,'IF(ISNUMBER('+ref+'),'+ref+',"")');}
let z=ix.getRange('A'+sT+':P'+sT);z.format.fill=C.light;z.format.font.bold=true;z.format.font.color=C.green;z.format.rowHeight=28;
merge(ix,sT+2,1,10,'“其中遮挡”已包含在历史方案中。金额缺失留空，金额区间按原文保存。');merge(ix,sT+3,1,10,'统计以发布者标记为准，不计入12月6日起的赛前独立观察。模拟金额可在「历史汇总」首页调整。');ix.freezePanes.freezeRows(8);
const arEnd=5+src.length;init(archive,[128,163,90,165,310,110,197,475,480,130,390],arEnd+17);archive.tabColor=C.muted;
title(archive,8,'原图索引与读法','文件路径相对于本工作簿。图号沿用收到时的原始排序。图17与图18文件完全相同。');
merge(archive,3,1,3,null);link(archive,'A3',"#'历史索引'!A1",'← 返回历史索引');merge(archive,3,4,8,'“日期行”从该图第一条带日期的记录开始计数。插图、表头及无日期的横幅均不占日期行号。');
const ah=['来源','系列','原图号','本批收图日','原表金额和末栏列名','打开图片','同图情况','完整文件路径','原图附注','采用的命中标记','该图的金额或标记说明'];header(archive,5,ah);
for(const [i,s] of src.entries()){
 const spec={'01':'“菠萝”按粉萝的自报命中处理。','05':'“周6”和“周7”分别计连续未中6期、7期。','10':'图示投入多为10,000元，模拟时按统一金额折算，完整保留奖金区间。','12':'原图只有SP值，未列投入。可统计命中率，整系列暂不计盈亏。','21':'“止黑”待判，“大黑”和“周期”各计未中1期。','22':'“期数”暂列待判。9月23日按图为10,000元对3,200元，低于本金，不纳入均赔。其未中期仍按固定金额计亏。','23':'“周期”计未中1期。','27':'“重启”暂列待判。','30':'未见投入及奖金。只统计自报命中率，金额留空。'};
 const r=6+i;write(archive,r,[[s.group,s.series,s.id,dnum(s.batch),s.column_labels,null,s.duplicate_file?'图18同图，仅计一份':null,s.path,s.annotations.join(' ')||null,hitLabel(s.group,s.series)||(s.group==='指导员初盘'?'逐场核对首选':s.group==='辉辉竞足扫盘'?'逐场核对胜平负栏':null),(s.batch==='2026-12-06'?spec[s.id]:null)||(s.column_labels.includes('盈利')?'原图列名为“盈利”。本模拟统一按含本金的总返还处理。':null)]]);link(archive,'F'+r,s.path,'查看原图 ↗');if(archive.getRange('K'+r).values[0][0]){archive.getRange('K'+r).format.wrapText=true;archive.getRange('K'+r).format.rowHeight=46;}
 if(i%2)archive.getRange('A'+r+':I'+r).format.fill=C.faint;if(s.annotations.length){archive.getRange('I'+r).format.wrapText=true;archive.getRange('A'+r+':I'+r).format.rowHeight=43;}
}
archive.getRange('D6:D'+arEnd).setNumberFormat(dtfmt);tStyle(archive,'A5:K'+arEnd,'HistImageIndex');header(archive,5,ah);archive.freezePanes.freezeRows(5);
[
 '日期按2026年整理。部分原图只印月日，年份依据同批赛程及胡子哥表上写明的完整日期。',
 '只转录原图中带日期的往期行，各批收图当天的单在赛前观察表单独登记。本册目前最晚日期为'+dateMax+'。',
 '同日有多条时照原顺序分别保留。完全重复的图片只转录一次。图号和日期行可定位到原图。',
 '部分遮挡的行保留能辨认的文字。省略号表示可见片段后的文字不全。空金额不代表零元。',
 '原图记录的投入、奖金、SP、比分及结果均为发布方口径。赛前发送时间及实际收支未经本册验证。',
 '命中标记及别名与方案库共用。数字按连续未中期数展开，“否”“爆冷”“双爆冷”“周期”“大黑”各计未中1期。休息、待判单列。',
 '“人工保本”单列为保本，已判期数含保本。命中率只用命中与未中作分母。逐行对照把每一行未中计为1期。',
 '平均赔率为全部有效报价行的含本图示倍数算术平均。每行报价只计一次，连挂中未展示的报价不推算。区间分别计算上下限。少于1倍或缺投入、缺金额不估赔率。',
 '每期固定投入由「历史汇总」B4统一设置。图上标为“盈利、收益、预计、SP”等金额均假设为含本总返还。赢时按赔率返还，输时返还零，保本只退当期本金。',
 '系列从未给出可用赔率时不模拟金额。有报价的系列，未中及保本可直接计资，命中但缺赔率不计资。未知赛果也不计资。结果只覆盖可算期，不含费用与税费。',
 '各家及各系列分别购买，不合并相同选项。总命中率按总命中与总未中计算，均赔按有效报价行加权。两种对照均不推补截图之外未知的发单。'
].forEach((v,j)=>{const v2=merge(archive,arEnd+2+j,1,8,v);v2.format.font.color=C.muted;v2.format.rowHeight=27;});
wb.recalculate();
if(process.env.HIST_TEST_INPUT==='1'){
 const pull=(s,k)=>s.getRange(k).values[0][0],tot=pull(summary,'F'+grand),rate=pull(summary,'B'+grand),example=all.find(r=>r.kind==='方案'&&r.result_printed===hitLabel(r.group,r.series)&&typeof r.amount_printed==='number'&&r.stake_printed>0&&r.amount_printed>=r.stake_printed);
 const sample=tabs.get(example.group),ten=unit/10,topProfit=pull(netSheet,'C9');
 cell(summary,'B4',ten);wb.recalculate();
 if(Math.abs(pull(summary,'F7')-tot/10)>0.01||Math.abs(pull(sample,'X'+example.excelRow)-Math.round(ten*example.amount_printed/example.stake_printed*100)/100)>0.001||pull(summary,'B7')!==rate)throw Error('每期金额更改未正确传到明细与总览');
 if(typeof topProfit==='number'&&Math.abs(pull(netSheet,'C9')-topProfit/10)>Math.max(.02,.006*all.length))throw Error('盈亏榜未随等额投入调整');
 cell(summary,'B4',0);wb.recalculate();
 if(pull(summary,'F7')!==''&&pull(summary,'F7')!==null||typeof pull(sample,'X'+example.excelRow)==='number')throw Error('本金无效时应留空');
 if(pull(netSheet,'A5')!==0||typeof pull(netSheet,'C9')==='number')throw Error('无效本金仍有盈亏名次');
 cell(summary,'B4',unit);wb.recalculate();if(Math.abs(pull(summary,'F7')-tot)>0.01)throw Error('恢复本金失败');
 console.log('已检验本金变为十分之一、零和恢复时的联动');
}
if(process.env.HIST_RANK_TEST==='1'){
 const val=(s,a)=>s.getRange(a).values[0][0],sh=tabs.get([...families.keys()][0]),addr='B5',old=sh.getRange(addr).formulas[0][0],oldTop=val(hitSheet,'B9');
 cell(sh,addr,1);wb.recalculate();if(val(hitSheet,'B9')!==sh.name||val(hitSheet,'C9')!==1)throw Error('命中率榜未随来源指标重排');
 sh.getRange(addr).formulas=[[old]];wb.recalculate();if(val(hitSheet,'B9')!==oldTop)throw Error('命中率榜恢复失败');
 const profit=val(netSheet,'C9'),top=val(netSheet,'B9'),cashAddr='D5',oldMoney=sh.getRange(cashAddr).formulas[0][0];
 cell(sh,cashAddr,profit+1000);wb.recalculate();if(val(netSheet,'B9')!==sh.name||val(netSheet,'C9')!==profit+1000)throw Error('净盈亏榜未随来源指标重排');
 sh.getRange(cashAddr).formulas=[[oldMoney]];wb.recalculate();if(val(netSheet,'B9')!==top||val(netSheet,'C9')!==profit)throw Error('净盈亏榜恢复失败');
 console.log('两份历史榜的排序变动和复原均已验证');
}
sweep.verify?.();
const expect=[all.filter(z=>z.kind==='方案').length,all.filter(z=>z.quality==='部分遮挡').length,all.filter(z=>z.kind==='休息说明').length],actual=ix.getRange('E'+sT+':G'+sT).values[0];
if(JSON.stringify(expect)!==JSON.stringify(actual))throw Error('历史汇总不一致 '+JSON.stringify({expect,actual}));
if(ix.getRange('I9').values[0][0]!=='看明细 →')throw Error('索引链接异常');
const close=(a,b)=>typeof a==='number'&&Math.abs(a-b)<1e-6;
for(const [group,groups] of families){
 const sh=tabs.get(group),{begin,end}=familyInfo.get(group),computed=sh.getRange('O'+begin+':Q'+end).values;
 for(const rows of groups.values())for(const rec of rows){
  const mark=String(rec.result_printed??'').trim(),ov=overrides.get(rec.id),loss=misses[mark]||digitOf(mark);
  const judge=rec.kind!=='方案'?'休息':ov?.verdict??rec.sweep_grade??(mark===hitLabel(group,rec.series)||(aliases[group]||[]).includes(mark)?'命中':mark==='人工保本'?'保本':loss?'未中':'待判');
  const check=computed[rec.excelRow-begin],n=judge==='未中'?(ov?ov.n||1:rec.sweep_grade?1:loss):judge==='命中'||judge==='保本'?1:0;
  if(check[0]!==judge||!close(check[1],judge==='未中'?n:0)||!close(check[2],n))throw Error('逐行判定不符 '+JSON.stringify([rec.id,mark,judge,n,check]));
 }
}
console.log((await wb.inspect({kind:'table',range:'历史汇总!A6:I7',include:'values,formulas',tableMaxRows:2,tableMaxCols:9,maxChars:650})).ndjson);
console.log('汇总',JSON.stringify(summary.getRange('A'+grand+':W'+grand).values[0]));
if(preview){
 const ranges=[[summary.name,'A1:I'+grand,'00-各家汇总'],[ix.name,'A7:P16','01-系列索引'],[archive.name,'A1:G10','99-原图说明'],...Array.from(tabs,([n])=>[n,'A1:I'+(familyInfo.get(n).begin+1),'家-'+n])];
 for(const [name,rg,file] of ranges){const q=await wb.render({sheetName:name,range:rg,scale:1,format:'png'});await fs.writeFile(path.join(preview,file+'.png'),new Uint8Array(await q.arrayBuffer()));}
}
if(process.env.RANK_PREVIEW_DIR){
 for(const sh of [hitSheet,netSheet]){const q=await wb.render({sheetName:sh.name,range:'A1:Q15',scale:1,format:'png'});await fs.writeFile(path.join(process.env.RANK_PREVIEW_DIR,sh.name+'.png'),new Uint8Array(await q.arrayBuffer()));}
}
const stage=path.join(root,'.往期参考-'+process.pid+'.xlsx');await (await SpreadsheetFile.exportXlsx(wb)).save(stage);
if(process.env.HIST_VERIFY_PY&&process.env.HIST_VERIFY_SCRIPT){const q=await promisify(execFile)(process.env.HIST_VERIFY_PY,[process.env.HIST_VERIFY_SCRIPT,root,stage]);console.log(q.stdout.trim());}
if(await priorHash()!==before)throw Error('生成期间原工作簿已被另行保存，未覆盖原文件');
await fs.rename(stage,dest);await fs.unlink(stage+'.inspect.ndjson').catch(e=>{if(e.code!=='ENOENT')throw e;});
console.log(JSON.stringify({工作簿:dest,历史记录:all.length,来源:families.size,系列:series.size,方案:expect[0],部分遮挡:expect[1],休息:expect[2]}));
