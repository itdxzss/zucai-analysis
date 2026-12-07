// 两份榜单共用历史汇总的指标。两个排列序只用于稳定显示并列及缺数的来源。
export const rankHead=['命中名次','命中榜顺序','盈亏名次','盈亏榜顺序','观察分类'];

export function buildRanks({summary,hitSheet,netSheet,lo,hi,rule,dateMin,dateMax,tools}){
 const {col,cell,fx,merge,init,title,header,link,tStyle,quote,shref,C}=tools;
 const n=hi-lo+1,first=9,last=first+n-1,owner=shref(summary.name);
 const rng=c=>'$'+c+'$'+lo+':$'+c+'$'+hi;
 const ref=c=>owner+rng(c),pct='0.00%',odd='0.000',num='#,##0',cash='#,##0.00;[Red]-#,##0.00;0.00',net='+#,##0.00;[Red]-#,##0.00;0.00',roi='+0.00%;[Red]-0.00%;0.00%';
 const conditions='命中率达到 '+Math.round(rule.minHit*100)+'%，平均赔率下限达到 '+rule.minOdds.toFixed(2)+' 倍，且模拟净盈亏下限为正。';
 const evidence='观察分类至少需要 '+rule.minDecided+' 期有胜负，且已判期中至少 '+Math.round(rule.minCoverage*100)+'% 可计资。';
 const flag=(r)=>'IF(NOT(ISNUMBER(B'+r+')),"无胜负记录",IF(OR(NOT(ISNUMBER(D'+r+')),NOT(ISNUMBER(C'+r+'))),"无可算盈亏",IF(J'+r+'+K'+r+'<'+rule.minDecided+',"样本较少",IF(H'+r+'/MAX(1,I'+r+')<'+rule.minCoverage+',"计资覆盖不足",IF(D'+r+'<=0,"未盈利",IF(AND(B'+r+'>='+rule.minHit+',C'+r+'>='+rule.minOdds+'),"重点观察",IF(C'+r+'>='+rule.minOdds+',"高赔率对照",IF(B'+r+'>='+rule.minHit+',"高命中对照","其他盈利"))))))))';
 for(let r=lo;r<=hi;r++){
  for(const [key,rank,order] of [['B','X','Y'],['D','Z','AA']]){
   fx(summary,rank+r,'IF(ISNUMBER('+key+r+'),RANK('+key+r+','+rng(key)+',0),"")');
   const v=rank+r,from='$'+rank+'$'+lo+':'+v;
   fx(summary,order+r,'IF(ISNUMBER('+v+'),'+v+'+COUNTIF('+from+','+v+')-1,COUNT('+rng(rank)+')+'+(r-lo+1)+'-COUNT('+from+'))');
  }
  fx(summary,'AB'+r,flag(r));
  if((r-lo)%2)summary.getRange('X'+r+':AB'+r).format.fill=C.faint;
 }
 link(summary,'I3',"#'命中率榜'!A1",'打开命中率榜');
 link(summary,'J3',"#'模拟盈亏榜'!A1",'打开盈亏榜');
 const fields={
  rank:['名次',57,num],name:['来源',133],rate:['历史命中率',101,pct,'B'],wins:['命中期',69,num,'J'],dec:['有胜负期',82,num],
  odds:['平均赔率下限',110,odd,'C'],net:['模拟净盈亏下限（元）',155,net,'D'],roi:['净回报率下限',115,roi,'R'],
  tier:['观察分类',111,undefined,'AB'],priced:['可计资期',85,num,'H'],judged:['已判期',77,num,'I'],cov:['计资覆盖率',102,pct],
  pend:['待判行',70,num,'M'],oddsHi:['平均赔率上限',110,odd,'P'],netHi:['模拟净盈亏上限（元）',155,net,'E'],
  cost:['模拟投入（元）',127,cash,'F'],pos:['汇总序号',80,num]
 };
 const hkeys=['rank','name','rate','wins','dec','odds','net','roi','tier','priced','judged','cov','pend','oddsHi','netHi','cost','pos'];
 const pkeys=['rank','name','net','roi','odds','rate','priced','judged','cov','tier','cost','netHi','oddsHi','wins','dec','pend','pos'];
 const card=(sh,a,b,label,f,format)=>{
  let q=merge(sh,4,a,b,label);q.format.fill=C.light;q.format.font.color=C.green;q.format.font.bold=true;q.format.horizontalAlignment='center';q.format.rowHeight=23;
  q=merge(sh,5,a,b,null);q.format.fill=C.light;q.format.font.color=C.navy;q.format.font.bold=true;q.format.font.size=16;q.format.horizontalAlignment='center';q.format.rowHeight=33;
  fx(sh,col(a)+'5',f);if(format)sh.getRange(col(a)+'5').setNumberFormat(format);
 };
 for(const [sh,keys,isHit] of [[hitSheet,hkeys,true],[netSheet,pkeys,false]]){
  const xRank=isHit?'X':'Z',xOrder=isHit?'Y':'AA';
  init(sh,keys.map(k=>fields[k][1]),last+4);sh.tabColor=isHit?C.green:C.copper;
  title(sh,8,isHit?'历史命中率排名':'历史模拟净盈亏排名',dateMin+' 至 '+dateMax+'。同一来源的各系列合并，历史赛果多数为发布者自报。');
  sh.getRange('I1:Q1').format.fill=C.navy;sh.getRange('I2:Q2').format.fill=C.sand;
  merge(sh,3,1,2,null);link(sh,'A3',"#'历史汇总'!A1",'返回历史汇总');
  merge(sh,3,3,5,null);link(sh,'C3',isHit?"#'模拟盈亏榜'!A1":"#'命中率榜'!A1",isHit?'查看模拟盈亏榜':'查看命中率榜');
  merge(sh,3,6,8,null);link(sh,'F3',"各家方案观察.xlsx#'重点观察'!A1",'打开赛前重点观察');
  merge(sh,3,9,17,null);fx(sh,'I3','"每期等额模拟 "&TEXT('+owner+'$B$4,"#,##0.00")&" 元。盈亏按可计资部分的净额下限排名。"');
  if(isHit){
   card(sh,1,2,'有胜负记录的来源','COUNT('+ref('X')+')',num);
   card(sh,3,4,'排名第一的来源','IF(ISNUMBER(A9),B9,"—")');
   card(sh,5,6,'最高历史命中率','IF(ISNUMBER(A9),C9,"")',pct);
   card(sh,7,8,'该来源有胜负期数','IF(ISNUMBER(A9),E9,"")',num);
  }else{
   card(sh,1,2,'可计资来源','COUNT('+ref('Z')+')',num);
   card(sh,3,4,'模拟盈利来源（下限为正）','COUNTIF('+ref('D')+',">0")',num);
   card(sh,5,6,'模拟亏损来源（上限为负）','COUNTIF('+ref('E')+',"<0")',num);
   card(sh,7,8,'无可算盈亏的来源',n+'-COUNT('+ref('Z')+')',num);
  }
  merge(sh,6,1,8,isHit?'命中率 = 命中期 ÷（命中期 + 未中期）。原图“否5”计五期未中。':'模拟净盈亏 = 返还 − 投入。回报率按可计资投入计算，可对照不同样本长度。').format.fill=C.sand;
  merge(sh,6,9,17,isHit?'保本及待判单列。小样本照实排名。':'无可算金额的来源列在榜尾，不占盈亏名次。区间分别保留下限和上限。').format.fill=C.sand;
  merge(sh,7,1,8,'重点观察要求'+conditions).format.font.color=C.muted;
  merge(sh,7,9,17,evidence+' 指标相同并列。').format.font.color=C.muted;
  const hh=keys.map(k=>fields[k][0]);header(sh,8,hh);
  for(let r=first;r<=last;r++){
   const at=c=>'INDEX('+ref(c)+',$Q'+r+')';
   const numeric=(v)=>'IF(ISNUMBER('+v+'),'+v+',"")';
   fx(sh,'Q'+r,'MATCH('+(r-first+1)+','+ref(xOrder)+',0)');
   for(let j=0;j<keys.length-1;j++){
    const k=keys[j],addr=col(j+1)+r;let f;
    if(k==='rank')f=numeric(at(xRank));
    else if(k==='name'){const nm=at('A');f='HYPERLINK("#\'"&SUBSTITUTE('+nm+',"\'","\'\'")&"\'!A1",'+nm+')';}
    else if(k==='dec')f=at('J')+'+'+at('K');
    else if(k==='cov')f='IF('+at('I')+'>0,'+at('H')+'/'+at('I')+',"")';
    else if(k==='tier')f=at('AB');
    else f=numeric(at(fields[k][3]));
    fx(sh,addr,f);
   }
   if((r-first)%2)sh.getRange('A'+r+':Q'+r).format.fill=C.faint;
  }
  tStyle(sh,'A8:Q'+last,isHit?'HistoryHitRank':'HistoryEarningsRank');header(sh,8,hh);
  for(let j=0;j<keys.length;j++){
   const k=keys[j],c=col(j+1),v=fields[k][2];if(v)sh.getRange(c+first+':'+c+last).setNumberFormat(v);
  }
  sh.getRange('B'+first+':B'+last).format.font.color=C.blue;sh.getRange('C'+first+':C'+last).format.font.bold=true;
  sh.getRange('Q'+first+':Q'+last).format.font.color=C.muted;
  merge(sh,last+2,1,16,'含本赔率为有报价原图行的平均数。可计资期除以已判期得到计资覆盖率。待判行另列，未推补图外遗漏记录。');
  merge(sh,last+3,1,16,'高赔率对照达到赔率门槛，高命中对照达到命中率门槛。两组均需模拟盈利，并满足相同的期数和计资覆盖要求。');
  sh.freezePanes.freezeRows(8);
 }
}
