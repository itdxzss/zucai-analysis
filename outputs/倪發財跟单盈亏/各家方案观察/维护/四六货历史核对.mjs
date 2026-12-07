// 历史核对单列。仅用已归档的官方玩法结果结算，不改赛前方案及历史图报。
export function buildHistoricalReview({data:pack,sh,home,family,T}){
  const {init,tab,title,hd,cv,fo,row,merge,fmt,C,dt,ref,quoted}=T;
  const data=pack.data, last=5+data.length, name=ref(sh.name);
  init(sh,[115,93,92,154,147,110,110,83,79,79,108,90,133],last+2);
  tab(sh,C.teal);
  title(sh,13,'四六货历史方案的体彩核对','按竞彩销售日排列，每两场为一张二串一。比分按主队在前。历史复核不计入 12 月 6 日开始的赛前观察。');
  const band=merge(sh,3,1,13,null);band.format.fill=C.pale;band.format.font.bold=true;band.format.rowHeight=30;
  const bs='B6:B'+last,ls='L6:L'+last;
  fo(sh,'A3',`"已核 "&(COUNTIF(${bs},"命中")+COUNTIF(${bs},"未中"))&" 期，整单命中 "&COUNTIF(${bs},"命中")&" 期，未中 "&COUNTIF(${bs},"未中")&" 期。单场命中 "&COUNTIF(${ls},"命中")&" 场，未中 "&COUNTIF(${ls},"未中")&" 场。"`);
  const link=(w,addr,url,label)=>{fo(w,addr,`HYPERLINK(${quoted(url)},${quoted(label)})`);const f=w.getRange(addr).format.font;f.color=C.blue;f.bold=true;};
  for(const [start,end,cell,where,label] of [[1,3,'A4',"#'各家总览'!A1",'返回各家总览'],[4,7,'D4',pack.image,'对照发布者原图'],[8,13,'H4',pack.archive,'查看已保存的体彩回执']]){
    const r=merge(sh,4,start,end,null);r.format.fill=C.blueBg;link(sh,cell,where,label);
  }
  hd(sh,5,['销售日期','整单核对','竞彩场次','主队','客队','玩法','原选','主队让球','半场比分','全场比分','体彩开奖','单场核对','官方出处']);
  for(let i=0;i<data.length;i++){
    const d=data[i],r=6+i;
    if(i%2===0&&data[i+1]?.day!==d.day)throw Error('历史二串一的销售日不一致');
    row(sh,r,[dt(d.day),null,d.number,d.home,d.away,d.market,d.options.join('、'),d.line,d.ht.replace(':','–'),d.ft.replace(':','–'),d.actual,null,null]);
    if(Math.floor(i/2)%2===1)sh.getRange('A'+r+':M'+r).format.fill=C.line;
    const f='IF(OR(G'+r+'="",K'+r+'=""),"待核",IF(ISNUMBER(FIND("、"&K'+r+'&"、","、"&G'+r+'&"、")),"命中","未中"))';
    fo(sh,'L'+r,f);
    if(i%2===0){
      const legs='L'+r+':L'+(r+1);
      fo(sh,'B'+r,'IF(COUNTIF('+legs+',"未中")>0,"未中",IF(COUNTIF('+legs+',"命中")=2,"命中","待核"))');
    }
    link(sh,'M'+r,'https://webapi.sporttery.cn/gateway/uniform/football/getFixedBonusV1.qry?matchId='+d.mid+'&clientCode=3001','查看体彩开奖');
  }
  fmt(sh,'A6:A'+last,'yyyy-mm-dd');fmt(sh,'H6:H'+last,'+0;-0;0');
  sh.getRange('H6:L'+last).format.horizontalAlignment='center';sh.freezePanes.freezeRows(5);
  for(const c of ['B','L'])for(const [txt,fill,ink] of [['未中',C.pink,C.red],['命中',C.pale,C.darkteal]]){
    sh.getRange(c+'6:'+c+last).conditionalFormats.add('expression',{formula:'$'+c+'6='+quoted(txt),format:{fill,font:{color:ink,bold:true}}});
  }
  const target="#'"+sh.name+"'!A1", c=merge(home,1,5,13,null);
  c.format.fill=C.teal;c.format.font.color=C.white;c.format.font.bold=true;c.format.font.size=13;
  const range=name+'B6:B'+last;
  fo(home,'E1','HYPERLINK('+quoted(target)+',"查看四六货历史核对　"&COUNTIF('+range+',"未中")&" 期未中 / "&(COUNTIF('+range+',"命中")+COUNTIF('+range+',"未中"))&" 期")');
  merge(home,1,14,23,null).format.fill=C.deep;
  if(family){const n=family.last+4;merge(family.sh,n,1,9,null).format.fill=C.blueBg;link(family.sh,'A'+n,target,'查看四六货历史核对（11 月 28 日至 12 月 5 日）');}
  return {verify:()=>{
    const read=(cell)=>sh.getRange(cell).values[0][0];
    let hits=0,misses=0,ok=0,fail=0;
    for(let i=0;i<data.length;i++){
      const r=6+i,d=data[i],hit=d.options.includes(d.actual);
      if(read('L'+r)!==(hit?'命中':'未中'))throw Error('历史单场公式与体彩回执不符 '+d.mid);
      if(hit)hits++;else misses++;
      if(i%2===0){
        const pair=data.slice(i,i+2).every(x=>x.options.includes(x.actual));
        if(read('B'+r)!==(pair?'命中':'未中'))throw Error('历史整单合计不符 '+d.day);
        if(pair)ok++;else fail++;
      }
    }
    if(ok+fail!==7||hits+misses!==14)throw Error('历史核对缺少原单');
    console.log('四六货历史核对', {命中期:ok,未中期:fail,命中场:hits,未中场:misses});
  }};
}

