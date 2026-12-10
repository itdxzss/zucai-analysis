"""9.1、9.2 的公开端点。每次获取的原件只写入本机快照。"""
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from urllib.parse import urlencode

from 每日.通用 import ARCHIVE, ROOT, SPORT, MOLE, TITAN, SPORT_RESULT, SPORT_LIST
from 每日.通用 import Blocker, Client, Unavailable, batch_name, local_day, save
from 存量赛程 import csv_rows
from 时间 import iso_time

DAY = timedelta(days=1)


def result_rows(client, day):
    records = {}
    page, pages, total = 1, 1, None
    while page <= pages:
        query = urlencode(dict(matchBeginDate=day, matchEndDate=day, leagueId='', pageSize=100,
                               pageNo=page, isFix=0, matchPage=1, pcOrWap=1))
        meta, payload = client.required(SPORT+SPORT_RESULT+query)
        try:
            if page==1 and payload['total']==0 and payload['pages']==0 and (
                    payload['pageNo'] in (0,1) and not payload['matchResult']):
                return []
            if page != payload['pageNo'] or (total is not None and total != payload['total']):
                raise Blocker('体彩页码或总数不一致')
            pages, total = int(payload['pages']),int(payload['total'])
            if pages < page and total:
                raise Blocker('体彩赛果分页异常')
            for row in payload['matchResult']:
                ident = str(row['matchId'])
                if row['matchDate'] != str(day) or ident in records:
                    raise Blocker('体彩赛果重复或日期不符')
                records[ident] = dict(row, 来源=meta)
        except (KeyError,TypeError,ValueError) as exc:
            raise Blocker('体彩赛果字段变了') from exc
        page += 1
    if len(records) != total:
        raise Blocker('体彩赛果页数与总场次不符')
    return list(records.values())


def calendar(client, report_day, result_day):
    archive = {}
    def get(day, prefix):
        filename = f'{prefix}_{day:%Y%m%d}.htm'
        try:
            m,b = client.fetch(TITAN+'/football/'+filename,'htm')
        except Unavailable as exc:
            return dict(缺=str(exc))
        title = re.search(r'<title[^>]*>(.*?)</title>',b.decode('gb18030',errors='replace'),re.S|re.I)
        if m['status']!=200 or not title or day.strftime('%Y年%m月%d日') not in title[1]:
            return dict(缺=f"HTTP {m['status']}，没有该日有效日历")
        return dict(m, 文件名=filename)
    # 完场页可能把凌晨场列在上一天，另看当日邻页，最后按行内北京时间筛。
    for day in (result_day-DAY,result_day,result_day+DAY):
        archive[f'Over_{day:%Y%m%d}.htm'] = get(day,'Over')
    cutoff = None
    # 首个无已公布日历的日期止步。按站点账本控制请求上限。
    day = report_day
    while True:
        result = get(day,'Next')
        archive[f'Next_{day:%Y%m%d}.htm'] = result
        if '缺' in result:
            break
        cutoff = str(day)
        day += DAY
    return dict(各页=archive, 未赛公布截止=cutoff)


def standings_pages(client, day):
    result = {}
    for row in csv_rows('赛事.csv'):
        slug, league = row['Sportsmole代码'], row['中文名']
        path = '/football/'+slug+'/table.html'
        if league in {'欧冠','欧罗巴','欧协联'}:
            path = '/football/'+slug+'/'
        if league in {'瑞超','芬超'}:
            # 这两项已核实使用年份路径和站方大小写。
            path = f'/football/{slug.title()}/{day.year}/table.html'
        try:
            m,_ = client.fetch(MOLE+path)
            result[league] = m
        except Unavailable as exc:
            result[league] = dict(缺=str(exc))
    return result


def morning(day,result_day):
    from time import monotonic
    start = monotonic()
    folder = ARCHIVE/str(day)/('早-'+batch_name())
    clients = [Client(folder/part) for part in ('体彩','球探','Sportsmole')]
    with ThreadPoolExecutor(2) as pool:
        one = pool.submit(calendar,clients[1],day,result_day)
        two = pool.submit(standings_pages,clients[2],day)
        official = {str(d):result_rows(clients[0], d) for d in (result_day, result_day-DAY, result_day+DAY)}
        calendars,tables = one.result(),two.result()
    metrics = dict(用时秒=round(monotonic()-start,2),请求数=sum(sum(c.counts.values()) for c in clients),
                   按站请求={s:n for c in clients for s,n in c.counts.items()},
                   渠道缺口=sorted(set.union(*(c.gaps for c in clients))))
    data = dict(赛果日期=str(result_day),体彩=official[str(result_day)],体彩各日=official,
                球探=calendars,Sportsmole=tables,统计=metrics)
    save(local_day(day)/'早采集.json',data)
    return data


def selling(payload, scope, day):
    from datetime import datetime, time
    from 每日.通用 import now
    begin = datetime.combine(day,time(12),tzinfo=now().tzinfo)
    end = begin+DAY
    fixtures = []
    listed = all_selling = suspended = 0
    ids = set()
    try:
        for group in payload['matchInfoList']:
            for row in group['subMatchList']:
                listed += 1
                suspended += row['matchStatus']=='Selling' and row['sellStatus']==2
                all_selling += row['matchStatus']=='Selling' and row['sellStatus']==1
                kickoff = iso_time(row['matchDate']+'T'+row['matchTime']+'+08:00')
                h,a = str(row['homeTeamId']),str(row['awayTeamId'])
                if not begin <= kickoff < end or not {h,a} <= scope.keys():
                    continue
                ident = str(row['matchId'])
                if ident in ids or h==a:
                    raise Blocker('今日名单赛程重复或主客队相同')
                ids.add(ident)
                fixtures.append(dict(比赛=ident,赛事=row['leagueAbbName'],开球=kickoff.isoformat(),
                                     销售状态=('在售' if row['sellStatus']==1 else '暂停销售' if row['sellStatus']==2 else '其他')
                                     if row['matchStatus']=='Selling' else row['matchStatus'],
                                     比赛状态码=row['matchStatus'],销售状态码=row['sellStatus'],
                                     主队ID=h,客队ID=a,主队=scope[h]['简称'],客队=scope[a]['简称']))
    except (KeyError,TypeError,ValueError) as exc:
        raise Blocker('体彩在售接口字段变了') from exc
    fixtures.sort(key=lambda row:(row['开球'],row['比赛']))
    teams = list(dict.fromkeys(row[key] for row in fixtures for key in ('主队ID','客队ID')))
    return dict(日期=str(day),窗口=[begin.isoformat(),end.isoformat()],场次=fixtures,球队=teams,
                挂牌=listed,暂停=suspended,全部在售=all_selling)


def midday(day):
    from time import monotonic
    start=monotonic()
    client=Client(ARCHIVE/str(day)/('午-'+batch_name()))
    meta,payload=client.required(SPORT+SPORT_LIST)
    scope={r['体彩teamId']:r for r in csv_rows('球队对照表.csv') if r['本季范围']=='是'}
    result=selling(payload,scope,day)
    result.update(来源=meta,统计=dict(用时秒=round(monotonic()-start,2),请求数=sum(client.counts.values())))
    save(local_day(day)/'今日名单.json',result)
    return result
