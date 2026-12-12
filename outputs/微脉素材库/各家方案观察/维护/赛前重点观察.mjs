// 每份名单保存锁定时的历史依据。后来的历史榜变化不会改写当时的名单。
export function buildWatch({sheet:sh,cohorts,plans,gSheets,T}){
 const {col,cv,fo,row,fmt,ref,quoted,merge,init,title,hd,body,tab,dt,C}=T;
 const people=[],legs=[],ordered=[...cohorts].sort((a,b)=>a.locked.localeCompare(b.locked));
 for(const [i,c] of ordered.entries()){
  const next=ordered[i+1]?.locked,set=new Set();
  for(const m of c.members){
   if(set.has(m.group))throw Error('同一名单来源重复 '+m.group);set.add(m.group);people.push({c,m});
   for(const p of plans){
    if(p.group!==m.group||p.elig!=='赛前'||!p.first||p.first<=c.locked||(next&&p.first>next))continue;
    legs.push({c,m,p});
   }
  }
 }
 const latest=ordered.at(-1),first=9,last=first+people.length-1,core=last+1,all=last+2,detailTitle=all+4,head=detailTitle+3,from=head+1,to=Math.max(from,head+legs.length);
 const ixLatest=people.findIndex(q=>q.c===latest)+first;
 const dateFormat='mm-dd hh:mm',pct='0.00%',odds='0.000',net='+#,##0.00;[Red]-#,##0.00;0.00',cash='#,##0.00;[Red]-#,##0.00;0.00';
 const rrange=col=>'$'+col+'$'+from+':$'+col+'$'+to, card=(a,b,label,formula,nf)=>{
  let z=merge(sh,4,a,b,label);z.format.fill=C.blueBg;z.format.font.color=C.blue;z.format.font.bold=true;z.format.horizontalAlignment='center';z.format.rowHeight=23;
  z=merge(sh,5,a,b,null);z.format.fill=C.blueBg;z.format.font.color=C.deep;z.format.font.size=16;z.format.font.bold=true;z.format.horizontalAlignment='center';z.format.rowHeight=32;
  fo(sh,col(a)+'5',formula);if(nf)fmt(sh,col(a)+'5',nf);
 };
 init(sh,[112,135,115,115,160,128,99,106,98,94,96,110,98,145,88,98,135,95,100,100,160],to+3);tab(sh,C.teal);
 title(sh,12,'重点来源的赛前观察','最新名单锁定于 '+latest.locked+'（北京时间），依据截至 '+latest.history_through+' 的历史。锁定后开球、且赛前已收到的整单才进入这份统计。');
 sh.getRange('M1:U1').format.fill=C.deep;sh.getRange('M2:U2').format.fill=C.pale;
 merge(sh,3,1,2,null);fo(sh,'A3','HYPERLINK("#\'各家总览\'!A1","返回全部来源")');
 merge(sh,3,3,4,null);fo(sh,'C3','HYPERLINK("各家历史方案参考.xlsx#\'命中率榜\'!A1","查看历史命中率榜")');
 merge(sh,3,5,6,null);fo(sh,'E3','HYPERLINK("各家历史方案参考.xlsx#\'模拟盈亏榜\'!A1","查看历史模拟盈亏榜")');
 merge(sh,3,7,9,null);fo(sh,'G3','HYPERLINK("#\'重点观察\'!A'+detailTitle+'","查看入选后的逐单记录")');
 sh.getRange('A3:I3').format.font.color=C.blue;
 const src='$A$'+ixLatest+':$A$'+last,sums=c=>'SUMIF('+src+',"重点观察",$'+c+'$'+ixLatest+':$'+c+'$'+last+')';
 card(1,2,'本期重点来源','COUNTIF('+src+',"重点观察")');
 card(3,4,'重点组赛前登记',sums('H'));card(5,6,'重点组已核赛前单',sums('I'));
 card(7,8,'重点组赛前命中率','IF('+sums('I')+'=0,"",'+sums('J')+'/'+sums('I')+')',pct);
 card(9,10,'重点组可计资单',sums('M'));
 card(11,14,'重点组赛前模拟净盈亏（元）','IF('+sums('M')+'=0,"",'+sums('N')+')',net);
 const rr=latest.rule;
 let z=merge(sh,6,1,14,'重点组需同时满足历史命中率 ≥ '+Math.round(rr.minHit*100)+'%、均赔下限 ≥ '+rr.minOdds.toFixed(2)+' 倍、净盈亏下限为正，至少 '+rr.minDecided+' 期有胜负、计资覆盖 ≥ '+Math.round(rr.minCoverage*100)+'%。其余两组留作对照。');z.format.fill=C.amber;z.format.font.color=C.amberInk;
 merge(sh,7,1,7,'锁定时的历史成绩及分类。各批名单中每家只列一次。').format.fill=C.amber;merge(sh,7,8,17,'名单锁定后的赛前成绩。待开奖、无效或缺少结算依据时不计模拟盈亏。').format.fill=C.pale;merge(sh,7,18,21,'锁定依据可与历史榜核对。').format.fill=C.amber;
 hd(sh,8,['观察分类','来源','历史命中率','历史均赔下限','历史净盈亏下限（元）','历史净回报率','历史胜负期','赛前登记','已核单','主选命中','待核单','赛前命中率','模拟可算单','赛前模拟净盈亏（元）','仅防守','未中','无效单','历史可计资期','历史已判期','历史盈亏名次','名单锁定时间']);
 body(sh,first,last,'U');sh.getRange('A8:G8').format.fill='#806031';
 for(const [i,{m,c}] of people.entries()){
  const r=first+i;row(sh,r,[m.tier,m.group,m.rate,m.odds_lo,m.net_lo,m.roi_lo,m.wins+m.losses,null,null,null,null,null,null,null,null,null,null,m.priced,m.judged,m.net_rank,dt(c.locked)]);
  if(gSheets.has(m.group))fo(sh,'B'+r,'HYPERLINK('+quoted("#'"+m.group.replaceAll("'","''")+"'!A1")+','+quoted(m.group)+')');
  const args=[rrange('B'),'$B'+r,rrange('Q'),'$U'+r,rrange('I'),'"赛前"'].join(',');
  const count=(verdict)=>'COUNTIFS('+args+(verdict?','+rrange('J')+','+quoted(verdict):'')+')';
  for(const [out,pass] of [['H',null],['J','命中'],['O','仅防守'],['P','未中'],['Q','无效']])fo(sh,out+r,count(pass));
  fo(sh,'I'+r,'SUM(J'+r+',O'+r+':P'+r+')');fo(sh,'K'+r,'H'+r+'-I'+r+'-Q'+r);fo(sh,'L'+r,'IF(I'+r+'=0,"",J'+r+'/I'+r+')');
  fo(sh,'M'+r,'SUMIFS('+rrange('M')+','+args+')');fo(sh,'N'+r,'IF(M'+r+'=0,"",SUMIFS('+rrange('N')+','+args+'))');
  sh.getRange('A'+r).format.fill=m.tier==='重点观察'?C.pale:m.tier==='高赔率对照'?C.amber:C.blueBg;
 }
 for(const [r,label] of [[core,'本期重点组合计'],[all,'全部名单合计']]){
  cv(sh,'A'+r,label);for(const k of ['H','I','J','K','M','O','P','Q'])fo(sh,k+r,r===core?sums(k):'SUM('+k+first+':'+k+last+')');
  fo(sh,'L'+r,'IF(I'+r+'=0,"",J'+r+'/I'+r+')');fo(sh,'N'+r,'IF(M'+r+'=0,"",'+(r===core?sums('N'):'SUM(N'+first+':N'+last+')')+')');
  const z=sh.getRange('A'+r+':U'+r);z.format.fill=C.pale;z.format.font.bold=true;z.format.rowHeight=27;
 }
 for(const [r,nf] of [['C'+first+':C'+last,pct],['D'+first+':D'+last,odds],['E'+first+':E'+last,net],['F'+first+':F'+last,pct],['L'+first+':L'+all,pct],['N'+first+':N'+all,net],['U'+first+':U'+last,'yyyy-mm-dd hh:mm:ss']])fmt(sh,r,nf);
 const tiers=latest.members.map(m=>m.group);
 if(tiers.includes('阿水文')&&tiers.includes('斗梦楼'))merge(sh,all+2,1,15,'同选提示　阿水文和斗梦楼在 2026 年 11 月 23 至 27 日连续五天给出相同选项。两家各自统计，合看时需留意重复。');
 z=merge(sh,detailTitle,1,17,'入选后的逐单记录');z.format.fill=C.deep;z.format.font.color=C.white;z.format.font.bold=true;z.format.font.size=14;z.format.rowHeight=31;
 merge(sh,detailTitle+1,1,17,'赛前模拟沿用当批名单的固定投入。仅有清楚的单一含本报价、各场只有一个主选且无防守的整单计资。复式、区间或分注不明的只记赛果。');
 merge(sh,detailTitle+2,1,17,'净盈亏在独立核对赛果后计算。赛前原图已印的命中标记不作结算依据。名单更新前后的开球场次分别归入对应批次。');
 hd(sh,head,['观察分类','来源','收到时间','首场开球','赛前原文','方案编号','图示投入','图示返还','样本类别','独立赛果','结算依据','固定投入（元）','可计资','单笔模拟净额（元）','模拟投入','模拟返还','所属名单锁定时间']);
 body(sh,from,to,'Q');
 legs.sort((a,b)=>a.p.first.localeCompare(b.p.first)||a.p.id.localeCompare(b.p.id));
 for(const [i,rec] of legs.entries()){
  const {c,m,p}=rec,r=from+i,shname=ref(gSheets.get(p.group).name),a=k=>shname+k+p.r,one=p.legs.every(l=>l.main.length===1&&!(l.cover||[]).length);
  rec.r=r;const numeric=(k)=>'IF(ISNUMBER('+a(k)+'),'+a(k)+',"")';
  row(sh,r,[m.tier,p.group,null,null,null,p.id,null,null,null,null,null,c.unit,null,null,null,null,dt(c.locked)]);
  fo(sh,'C'+r,numeric('C'));fo(sh,'D'+r,numeric('E'));fo(sh,'E'+r,a('D'));
  fo(sh,'G'+r,numeric('H'));fo(sh,'H'+r,'IF('+a('I')+'="","",'+a('I')+')');fo(sh,'I'+r,a('F'));fo(sh,'J'+r,a('G'));
  if(one)fo(sh,'K'+r,'IF(AND(ISNUMBER(G'+r+'),G'+r+'>0,ISNUMBER(H'+r+'),H'+r+'>=G'+r+'),"单一报价","报价待核")');else cv(sh,'K'+r,'分注待核');
  fo(sh,'M'+r,'IF(AND(I'+r+'="赛前",K'+r+'="单一报价",OR(J'+r+'="命中",J'+r+'="未中")),1,0)');
  fo(sh,'O'+r,'IF(M'+r+'=1,L'+r+',"")');fo(sh,'P'+r,'IF(M'+r+'=0,"",IF(J'+r+'="未中",0,ROUND(L'+r+'*H'+r+'/G'+r+',2)))');
  fo(sh,'N'+r,'IF(M'+r+'=0,"",P'+r+'-O'+r+')');
 }
 for(const [range,nf] of [['C'+from+':D'+to,dateFormat],['N'+from+':N'+to,net],['O'+from+':P'+to,cash],['Q'+from+':Q'+to,'yyyy-mm-dd hh:mm:ss']])fmt(sh,range,nf);
 sh.getRange('E'+from+':F'+to).format.wrapText=true;sh.getRange('A'+from+':Q'+to).format.rowHeight=34;
 sh.freezePanes.freezeRows(8);
 return {first,last,core,all,detailHead:head,details:legs};
}
