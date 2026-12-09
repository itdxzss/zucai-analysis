"""取赛事队表。只读排名表的球队格，保留队名及原站提供的球队页。"""
import html
import re
from 阶段一取数 import ROOT, fetch, snapshot, now

SLUGS = dict(英超='premier-league',西甲='la-liga',意甲='serie-a',德甲='bundesliga',
             法甲='ligue-1',欧冠='champions-league',欧罗巴='europa-league',
             欧协联='europa-conference-league',英冠='championship',荷甲='eredivisie',
             葡超='primeira-liga',沙职='saudi-pro-league',德乙='2-bundesliga',
             法乙='ligue-2',荷乙='eerste-divisie',瑞超='allsvenskan',挪超='eliteserien',
             芬超='veikkausliiga',日职='j1-league',韩职='k-league-1',澳超='a-league',
             美职='mls',巴甲='brasileiro')


def teams(data):
    result = {}
    for table in re.findall(r'<table\b.*?</table>',data,re.I|re.S):
        if not re.search(r'<th[^>]*>\s*Team\s*</th>',table,re.I):
            continue
        for row in re.findall(r'<tr\b[^>]*>(.*?)</tr>',table,re.I|re.S):
            cells = re.findall(r'<td\b[^>]*>(.*?)</td>',row,re.I|re.S)
            if len(cells)<2:
                continue
            a = re.search(r'<a[^>]*href="(/football/[\w-]+/)"[^>]*>(.*?)</a>',cells[1],re.I|re.S)
            if a:
                result[a[1]] = html.unescape(re.sub('<[^>]+>','',a[2])).strip()
    section = data.partition('id="squads"')[2].split('</section>',1)[0]
    for path, body in re.findall(r'<a href="(/football/[\w-]+/)squad.html"[^>]*>(.*?)</a>',section,re.I|re.S):
        label = re.search(r'<h3[^>]*>(.*?)</h3>',body,re.S)
        if label:
            result[path] = html.unescape(label[1]).strip()
    return result


def read_table(folder, path, filename):
    target = folder/filename
    if not target.exists():
        try:
            _, data = fetch('Sportsmole',path)
        except RuntimeError as exc:
            if str(exc).startswith('未取得公开数据 404 '):
                return ''
            raise
        snapshot(target,data)
    return target.read_text()


def download():
    folder = ROOT/'快照/Sportsmole队表'/str(now().date())
    for league, slug in SLUGS.items():
        path = '/football/'+slug+'/table.html'
        text = read_table(folder,path,slug+'.html')
        clubs = teams(text)
        # 部分联赛把队表放在赛事首页；赛季切换时再读网页给出的上一季入口。
        if text and not clubs:
            home = '/football/'+slug+'/'
            clubs.update(teams(read_table(folder,home,'football_'+slug+'.html')))
        prev = re.search(r'<a href="([^"]+)"[^>]*rel="prev"',text)
        if prev and prev[1].startswith('/football/'):
            filename = prev[1].strip('/').replace('/','_')+'.html'
            clubs.update(teams(read_table(folder,prev[1],filename)))
        print(league,len(clubs),'个有球队链接的队名',flush=True)


if __name__ == '__main__':
    download()
