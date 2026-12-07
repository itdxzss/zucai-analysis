import fs from 'node:fs/promises';
import path from 'node:path';
const quote=s=>'"'+s.replaceAll('"','""')+'"';
const ref=s=>"'"+s.replaceAll("'","''")+"'!";
const daynum=d=>Date.parse(d+'T00:00:00Z')/86400000+25569;
const col=n=>{let s='';while(n){s=String.fromCharCode(65+(n-1)%26)+s;n=Math.floor((n-1)/26);}return s;};
const show=o=>o.map(([k,v])=>k==='HHAD'?'让'+v:k==='TTG'?v+'球':v).join(' / ');
const desc={primary:'主推',backup:'次选',goals:'总进球',halves:'半全场',scores:'比分'};
const loc={primary:['F','G'],backup:['H','I'],goals:['J','K'],halves:['L','M'],scores:['N','O']};
const starCols={primary:'AE',goals:'AF',halves:'AG',scores:'AH'};
const marketCols={HAD:'Z',HHAD:'AA',TTG:'AB',HAFU:'AC',CRS:'AD'};
const status=(options,res,valid)=>!options.length?'':!res?'待开奖':valid==='无效'?'无效':options.some(([k,v])=>res[k]===v)?'命中':options.some(([k])=>res[k]==null||res[k]==='')?'待核对':'未中';
export const sweepKey=(g,d,n)=>[g,d,n].join('|');
export async function buildSweepTab(wb,root,mode,ctx={}){
 const dir=path.join(root,'扫盘记录'),files=(await fs.readdir(dir).catch(e=>{if(e.code==='ENOENT')return [];throw e;})).filter(x=>x.endsWith('.json')).sort();
 const rset=new Map(),later=new Map();
 for(const f of files){const pack=JSON.parse(await fs.readFile(path.join(dir,f),'utf8'));
  for(const r of pack.comparison_rows||[])later.set(sweepKey(r.group,r.date,r.number),r);
  for(const r of pack.rows){if((r.date<pack.batch)!==(mode==='history'))continue;
   const key=sweepKey(r.group,r.date,r.number);
   if(rset.has(key)){const prev=rset.get(key);if(JSON.stringify(prev.options)!==JSON.stringify(r.options))throw Error('同场扫盘存在不同版本 '+key);continue;}
   rset.set(key,r);
  }
 }
 if(!rset.size)return {rows:new Map()};
 const hist=mode==='history';const sh=wb.worksheets.add('扫盘分项'),records=[...rset.values()].sort((a,b)=>b.date.localeCompare(a.date)||a.source_id.localeCompare(b.source_id)||a.number.localeCompare(b.number)),names=[...new Set(records.map(x=>x.group))],metrics=[];
 for(const name of names){
  const hasSecond=name==='指导员初盘';
  metrics.push(...(hasSecond?[['primary','首选'],['backup','次选'],['scores','比分'],['any','首选或次选']]:[['primary','胜平负栏'],['goals','总进球'],['halves','半全场'],['scores','比分'],['any','任一玩法']]).map(([key,title])=>({name,key,title})));
 }
 const startStats=6,head=Math.max(18,startStats+metrics.length+3),first=head+1,last=head+records.length;
 const matrix=(r,c,vs)=>sh.getRangeByIndexes(r-1,c-1,vs.length,vs[0].length).values=vs;
 const v=(a,t)=>sh.getRange(a).values=[[t]],f=(a,t)=>sh.getRange(a).formulas=[['='+t]];
 const merged=(r,c,d,t)=>{const z=sh.getRange(c+r+':'+d+r);z.merge();v(c+r,t);return z};
 const widths=[139,110,74,225,98,136,94,112,94,106,92,142,92,181,90,110,147,85,92,90,133,74,143,300,88,85,105,82,90,90,99,99,99,99];
 const full=sh.getRange('A1:AH'+last);full.format.font.name='Arial';full.format.font.size=10;full.format.font.color='#26414C';full.format.verticalAlignment='center';full.format.rowHeight=24;
 widths.forEach((w,i)=>sh.getRange(col(i+1)+'1:'+col(i+1)+last).format.columnWidthPx=w);
 sh.showGridLines=false;sh.tabColor=hist?'#9A784E':'#2B706D';
 let z=merged(1,'A','J',hist?'扫盘分项  /  往期复盘':'扫盘分项  /  赛前观察');z.format.fill='#173C49';z.format.font.size=18;z.format.font.color='#FFFFFF';z.format.font.bold=true;z.format.rowHeight=38;
 z=merged(2,'A','J',hist?'收到图片后按图内原选项及体彩赛果逐项复算。往期记录无法证明赛前已收到。':'汇总只计赛前收到的比赛。已开赛的补图也保留在明细，以便复查。');z.format.fill='#DEEDE9';z.format.rowHeight=28;
 z=merged(3,'A','J','每场在各家主表只计一次。指导员取首选，辉辉取胜平负栏。其他玩法、备选与覆盖率分开列示。');z.format.fill='#F3ECD9';z.format.rowHeight=28;
 const green='#15756E';
 function header(r,labels){matrix(r,1,[labels]);const x=sh.getRange('A'+r+':'+col(labels.length)+r);x.format.fill=green;x.format.font.color='#FFFFFF';x.format.font.bold=true;x.format.rowHeight=28;}
 header(5,['来源','玩法','有方向场次','已核场次','命中场次','命中率','待核场次','统计说明']);
 const rq=k=>'$'+k+'$'+first+':$'+k+'$'+last,eligible=hist?'往期复盘':'赛前';
 for(const [i,m] of metrics.entries()){
  const r=startStats+i,jCol=m.key==='any'?'P':loc[m.key][1];
  v('A'+r,m.name);v('B'+r,m.title);
  const cnt=l=>'COUNTIFS('+rq('A')+',$A'+r+','+rq('E')+','+quote(eligible)+','+rq(jCol)+','+quote(l)+')';
  f('D'+r,cnt('命中')+'+'+cnt('未中'));f('E'+r,cnt('命中'));f('G'+r,cnt('待开奖')+'+'+cnt('待核对'));
  f('C'+r,'D'+r+'+G'+r+'+'+cnt('无效'));f('F'+r,'IF(D'+r+'=0,"",E'+r+'/D'+r+')');
  merged(r,'H','J',m.key==='any'?(m.name==='指导员初盘'?'覆盖率包含次选，单独列示。':'四种玩法中至少一项命中。'):m.key==='primary'?'此项计入该来源主表。':m.key==='backup'?'只统计写有次选的比赛。':'只统计原图明确列出此玩法的比赛。');
 }
 sh.getRange('F6:F'+(startStats+metrics.length-1)).setNumberFormat('0.00%');
 if(names.includes('辉辉竞足扫盘')){
  const a=sh.getRange('K5:Q5');a.values=[['辉辉红星玩法','标星场次','已核','命中','命中率','待核','统计范围']];a.format.fill=green;a.format.font.color='#FFFFFF';a.format.font.bold=true;
  for(const [i,[key,label]] of [['primary','主推'],['goals','总进球'],['halves','半全场'],['scores','比分']].entries()){
   const r=6+i,jCol=loc[key][1],name='辉辉竞足扫盘';
   const cnt=x=>'COUNTIFS('+rq('A')+','+quote(name)+','+rq('E')+','+quote(eligible)+','+rq(starCols[key])+',1'+','+rq(jCol)+','+quote(x)+')';
   v('K'+r,label==='主推'?'胜平负栏':label);f('M'+r,cnt('命中')+'+'+cnt('未中'));f('N'+r,cnt('命中'));f('P'+r,cnt('待开奖')+'+'+cnt('待核对'));f('L'+r,'M'+r+'+P'+r+'+'+cnt('无效'));f('O'+r,'IF(M'+r+'=0,"",N'+r+'/M'+r+')');v('Q'+r,hist?'往期复盘':'仅赛前收单');
  }
  sh.getRange('O6:O9').setNumberFormat('0.00%');
 }
 const tail=merged(head-1,'A','K',hist?'上方为复算结果。下方保留原图赛果、选项与星标。两家均未给出赔率和分注，金额留空。':'分项用同一份官方开奖回执结算。星标只表示图上标注，未经公布的结果留待核对。');tail.format.fill='#EBF1F3';
 const hd=['来源','销售日','原图编号','原图对阵','样本类别','首选 / 胜平负栏','主推判定','次选','次选判定','总进球','进球判定','半全场','半全判定','比分','比分判定','覆盖判定','图示星标玩法','官方全场','图示半场','主队让球','核验依据','原图号','图示赛果原文','备注','官方状态','胜平负赛果','让球胜平负赛果','总进球赛果','半全场赛果','比分玩法赛果','胜平负栏星标','总进球星标','半全场星标','比分星标'];
 header(head,hd);const map=new Map();const assertions=[];
 for(const [i,p] of records.entries()){
  const r=first+i,key=sweepKey(p.group,p.date,p.number),plan=ctx.plans?.get(key),match=ctx.matches?.get(p.date+'\t'+p.number);
  const source=hist?p.official:match?.result,token=hist?'往期复盘':plan?.elig;
  if(!hist&&(!match||!plan||!Number.isInteger(plan.r)))throw Error('扫盘无对应观察方案 '+key);
  if(hist&&!source)throw Error('扫盘缺历史开奖回执 '+key);
  const res=source?{...source.markets}:null,ft=source?.ft;
  if(hist&&res&&!res.HAD&&/^\d+:\d+$/.test(ft)){
   const [a,b]=ft.split(':').map(Number);res.HAD=a>b?'胜':a<b?'负':'平';
  }
  map.set(key,r);
  const report=hist?null:later.get(key);
  const memo=report?'后续复盘图 '+report.source_id+'。原图圈中 '+(Object.entries(report.grades_printed).filter(([,v])=>v===true).map(([k])=>desc[k]).join('、')||'无')+'。':null;
  const raw=[p.group,daynum(p.date),p.printed_number,p.match,token,show(p.options.primary),null,show(p.options.backup)||null,null,show(p.options.goals)||null,null,show(p.options.halves)||null,null,show(p.options.scores)||null,null,null,p.stars.join('、')||null,ft||null,report?.half_score_printed||p.half_score_printed||null,p.line,null,p.source_id,report?.result_printed??p.result_printed??null,memo||p.stars_visibility||(!hist?'与赛程表共用官方回执。':p.group==='指导员初盘'?'图中有些行只列胜负。官方全场比分另列。':null),
   source?.state||'待开奖',res?.HAD||null,res?.HHAD||null,res?.TTG??null,res?.HAFU||null,res?.CRS||null,...['主推','总进球','半全场','比分'].map(x=>p.stars.includes(x)?1:null)];
  matrix(r,1,[raw]);
  const os=p.options;
  const link=source?.evidence||match?.url;if(link)f('U'+r,'HYPERLINK('+quote(link)+','+quote(source?.evidence?'查看体彩回执':'查看体彩场次')+')');
  if(!hist){
   const h=ref('赛程赛果');
   f('E'+r,ref(p.group)+'F'+plan.r);
   for(const [to,fr] of Object.entries({R:'I',Y:'H',Z:'J',AA:'K',AB:'L',AC:'M',AD:'N'})){
    f(to+r,'IF('+h+fr+match.r+'="","",'+h+fr+match.r+')');
   }
  }
  for(const [k,[sc,gr]] of Object.entries(loc)){
   if(!os[k].length)continue;
   const tt=os[k].map(([code,sel])=>'('+marketCols[code]+r+'&"")='+quote(sel)).join(',');
   const uu=[...new Set(os[k].map(([code])=>marketCols[code]+r+'=""'))].join(',');
   f(gr+r,'IF(Y'+r+'="无效","无效",IF(Y'+r+'<>"已开奖","待开奖",IF(OR('+tt+'),"命中",IF(OR('+uu+'),"待核对","未中"))))');
   const target=status(os[k],res,source?.state);
   if(hist&&(p.grades_printed[k]===true?'命中':p.grades_printed[k]===false?'未中':'')!==target)throw Error('图内赛果与官方市场不一致 '+key+' '+k);
   assertions.push([gr+r,target]);
  }
  const columns=(p.group==='指导员初盘'?['primary','backup']:['primary','goals','halves','scores']).filter(k=>os[k].length).map(k=>loc[k][1]+r);
  const is=t=>'OR('+columns.map(c=>c+'='+quote(t)).join(',')+')';
  f('P'+r,'IF('+is('命中')+',"命中",IF('+is('无效')+',"无效",IF('+is('待核对')+',"待核对",IF('+is('待开奖')+',"待开奖","未中"))))');
  if(i%2)sh.getRange('A'+r+':AH'+r).format.fill='#F1F6F5';
 }
 sh.getRange('B'+first+':B'+last).setNumberFormat('yyyy-mm-dd');sh.getRange('U'+first+':U'+last).format.font.color='#196486';
 const tb=sh.tables.add('A'+head+':AH'+last,true,hist?'PastPanelsByMatch':'LivePanelsByMatch');tb.style='TableStyleLight1';tb.showFilterButton=true;header(head,hd);
 sh.freezePanes.freezeRows(5);
 if(names.includes('辉辉竞足扫盘')){
  for(const [index,[key,label]] of [['primary','主推'],['goals','总进球'],['halves','半全场'],['scores','比分']].entries()){
   const vals=records.filter(p=>p.group==='辉辉竞足扫盘'&&p.stars.includes(label)&&(hist||ctx.plans.get(sweepKey(p.group,p.date,p.number)).elig==='赛前')).map(p=>{const o=hist?p.official:ctx.matches.get(p.date+'\t'+p.number).result;return status(p.options[key],o?.markets,o?.state);});
   const at=6+index;assertions.push(['L'+at,vals.length],['M'+at,vals.filter(x=>x==='命中'||x==='未中').length],['N'+at,vals.filter(x=>x==='命中').length]);
  }
 }
 return {rows:map,verify:()=>{for(const [a,b] of assertions)if(sh.getRange(a).values[0][0]!==b)throw Error('扫盘表分项校验失败 '+a+' '+b);},worksheet:sh};
}
