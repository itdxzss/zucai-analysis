import fs from 'node:fs/promises';
import path from 'node:path';
import {createHash} from 'node:crypto';

const quoted=x=>'"'+String(x).replaceAll('"','""')+'"';
const serial=s=>Date.parse((s.length===10?s+' 00:00':s).replace(' ','T')+'Z')/86400000+25569;
export async function basketballTab(wb,root,hist){
 const dir=path.join(root,'篮球记录');
 const names=(await fs.readdir(dir).catch(e=>{if(e.code==='ENOENT')return [];throw e;})).filter(n=>/^\d{4}-\d\d-\d\d\.json$/.test(n)).sort().reverse(),entries=[];
 for(const f of names){
  const d=JSON.parse(await fs.readFile(path.join(dir,f),'utf8'));
  const legacy={path:d.image_path,sha256:d.image_sha256};
  for(const img of Object.values(d.images??{legacy})){
   if(createHash('sha256').update(await fs.readFile(path.join(root,img.path))).digest('hex')!==img.sha256)throw Error('篮球原图有变 '+img.path);
  }
  for(const row of d.rows)if(row.kind===(hist?'历史自报':'当日收单')){
   const image=d.images?d.images[row.image_id]:legacy;
   entries.push({row,d,imagePath:image.path});
  }
 }
 if(!entries.length)return null;
 entries.sort((a,b)=>b.row.date.localeCompare(a.row.date)||a.row.id.localeCompare(b.row.id));
 const sh=wb.worksheets.add(hist?'篮球历史':'篮球收单'),first=8,last=7+entries.length;
 const set=(addr,v)=>sh.getRange(addr).values=[[v]], fx=(addr,v)=>sh.getRange(addr).formulas=[['='+v]];
 const cellrow=(n,v)=>sh.getRangeByIndexes(n-1,0,1,v.length).values=[v];
 const merge=(a,b,text)=>{let z=sh.getRange(a+':'+b);z.merge();set(a,text);return z;};
 const headers=hist?['日期','系列','图上方案','图示投入','图示金额','原图末栏','自报判定','已判期数','模拟投入','模拟返还','模拟净额','收图日期','原图','记录编号']:
 ['日期','系列','图上方案','图示投入','图示金额','原图末栏','收到时间','首场开赛','收单时效','独立赛果','对阵（客 / 主）及开赛时间','查赛程时的分值','原图','记录编号'];
 const widths=hist?[111,150,278,96,100,100,104,100,112,112,126,112,104,232]:
 [110,150,264,96,110,100,150,150,100,108,310,250,106,222];
 const all=sh.getRange('A1:N'+last);all.format.font.name='Arial';all.format.font.size=10;all.format.font.color='#263E4C';all.format.rowHeight=26;all.format.verticalAlignment='center';sh.showGridLines=false;
 widths.forEach((w,i)=>{sh.getRangeByIndexes(0,i,last,1).format.columnWidthPx=w;});sh.tabColor='#815C42';
 let z=merge('A1','J1',hist?'篮球 · 往期自报':'篮球 · 当日收单');z.format.fill='#284457';z.format.font.color='#FFFFFF';z.format.font.size=18;z.format.font.bold=true;z.format.rowHeight=38;
 z=merge('A2','J2',hist?'每行保留原图的一条方案。末栏数字按连续未中期数展开。以下为发布方自报，未纳入足球统计。':'单场或组合各记一单。收图、开赛均按北京时间。图示金额只作记录，独立赛果单列。');z.format.fill='#E4EFEE';z.format.rowHeight=30;
 const labels=hist?['图上记录','已判期数','自报命中期','自报命中率','模拟净额（元）']:['登记单数','赛前单','已判赛前单','待开奖','迟到'];
 labels.forEach((v,i)=>set('ACEGI'[i]+'4',v));z=sh.getRange('A4:J4');z.format.fill='#E8F1F3';z.format.font.bold=true;z.format.rowHeight=30;
 const span=c=>c+first+':'+c+last;
 fx('B4','COUNTA('+span('A')+')');
 if(hist){
  fx('D4','SUM('+span('H')+')');fx('F4','COUNTIF('+span('G')+',"命中")');fx('H4','IF(D4=0,"",F4/D4)');sh.getRange('H4').setNumberFormat('0.00%');fx('J4','IF(COUNT('+span('K')+')=0,"",SUM('+span('K')+'))');
 }else{
  fx('D4','COUNTIF('+span('I')+',"赛前")');fx('F4','COUNTIFS('+span('I')+',"赛前",'+span('J')+',"命中")+COUNTIFS('+span('I')+',"赛前",'+span('J')+',"未中")');fx('H4','COUNTIF('+span('J')+',"待开奖")');fx('J4','COUNTIF('+span('I')+',"迟到")');
 }
 merge('A5','J5',hist?'模拟每期投入取自「历史汇总」B4。连挂按每期计投入，图示金额按含本金的返还理解。':'图上选项保留原分值。K、L 列来自后续查询的正式赛程回执，核对结果按原图分值。').format.font.color='#5F625D';
 cellrow(7,headers);
 entries.forEach(({row:p,d,imagePath},i)=>{
  const n=first+i,common=[serial(p.date),p.series,p.raw,p.stake,p.amount,p.result_printed]; let fields;
  if(hist){
   fields=[p.self_reported,p.periods,null,null,null,serial(d.batch),null,p.id];cellrow(n,[...common,...fields]);
   const unit="'历史汇总'!$B$4";
   fx('I'+n,'IF(AND('+unit+'>0,H'+n+'>0,OR(G'+n+'="未中",AND(D'+n+'>0,E'+n+'>0))),ROUND(H'+n+'*'+unit+',2),"")');
   fx('J'+n,'IF(ISNUMBER(I'+n+'),IF(G'+n+'="未中",0,ROUND('+unit+'*E'+n+'/D'+n+',2)),"")');
   fx('K'+n,'IF(ISNUMBER(J'+n+'),J'+n+'-I'+n+',"")');
  }else{
   const ms=p.legs.map(l=>d.matches.find(m=>m.number===l.number));
   const teams=ms.map(m=>m.number+' '+m.away+' / '+m.home+' '+m.kickoff).join('\n');
   const lines=p.legs.map((l,j)=>l.number+(l.selection.startsWith('让')?' 主队让分 '+ms[j].official_spread:' 大小分 '+ms[j].official_total)).join('\n');
   fields=[serial(p.received),serial(p.first_kickoff),null,p.verdict,teams,lines,null,p.id];cellrow(n,[...common,...fields]);
   fx('I'+n,'IF(OR(G'+n+'="",H'+n+'=""),"时间待证",IF(G'+n+'<H'+n+',"赛前","迟到"))');
   sh.getRange('K'+n+':L'+n).format.wrapText=true;sh.getRange('A'+n+':N'+n).format.rowHeight=45;
  }
  fx('M'+n,'HYPERLINK('+quoted(imagePath)+',"查看原图")');
 });
 sh.getRange(span('A')).setNumberFormat('yyyy-mm-dd');
 sh.getRange('D'+first+':E'+last).setNumberFormat('#,##0');
 if(hist){sh.getRange(span('L')).setNumberFormat('yyyy-mm-dd');sh.getRange('I'+first+':K'+last).setNumberFormat('#,##0.00;[Red]-#,##0.00;0.00');}
 else sh.getRange('G'+first+':H'+last).setNumberFormat('yyyy-mm-dd hh:mm');
 const tb=sh.tables.add('A7:N'+last,true,hist?'BasketballReportedHistory':'BasketballDailyPlans');tb.style='TableStyleLight1';tb.showFilterButton=true;
 z=sh.getRange('A7:N7');z.format.fill='#486864';z.format.font.color='#FFFFFF';z.format.font.bold=true;z.format.rowHeight=30;sh.freezePanes.freezeRows(7);
 return sh;
}
