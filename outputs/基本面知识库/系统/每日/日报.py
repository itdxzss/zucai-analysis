"""仅发布日更汇总，快照和逐场原件留在本机。"""
import re
from collections import Counter
from datetime import datetime

from 每日.通用 import ROOT, local_day, read, replace
from 同场核名 import BJ
from 时间 import iso_time


def fmt(seconds):
    return f'{seconds:.2f} 秒' if seconds is not None else '未记独立计时'


def old_metrics(folder):
    stats=Counter()
    stages=('赛后定位','赛后欧足联','赛后补拉','赛后赛程','赛后预告','赛后实际','赛后球员统计')
    for name in stages:
        path=folder/(name+'.json')
        if not path.is_file():
            continue
        obj=read(path)
        n=obj.get('请求数',0)
        if name=='赛后补拉':
            n=sum(sum(site['请求'].values()) for site in obj.values())
        if name=='赛后定位':
            n=sum(site['请求数'] for site in obj.values())
        if name=='赛后赛程':
            n=sum(site['请求数'] for site in obj['各站'].values())
        stats['请求数']+=n
        stats['可计秒']+=obj.get('用时秒',0)
    return stats


def api_section(early, noon):
    """D-031：只写请求数、对上多少场、对不上的场次和失败。赔率和名单不进仓库。
    对不上的场次写两队简称（D-032），没有简称的才退回编号。"""
    def vs(d):
        if d.get('主队') and d.get('客队'):
            return f"{d['主队']}－{d['客队']}"
        return f"体彩 {d['比赛']}" if d.get('比赛') else str(d.get('比赛ID'))
    if not early and not noon:
        return []
    r=['','## API-Football（D-031）','']
    total=(early or {}).get('请求数',0)+(noon or {}).get('请求数',0)
    r.append(f'今天共请求 {total} 次（早 {(early or {}).get("请求数","未运行")}，午 {(noon or {}).get("请求数","未运行")}）。')
    a=(early or {}).get('9.1')
    if a:
        r.append(f"- 9.1 赛果：API 完场 {a['API完场']} 场，对上 {a['对上']} 场（三家一致 {a['三家一致']}、"
                 f"两家一致 {a['两家一致']}），「单源（待核）」升级 {a['升级']} 场；比分不一致 {len(a['不一致'])} 场，"
                 f"库里配不上 {len(a['对不上'])} 场。")
        for d in a['不一致']:
            others='、'.join(f'{k} {v}' for k,v in d.items() if k in ('体彩官网','球探','库内'))
            r.append(f"  - 不一致：{d['赛事']} {d['日期']} {vs(d)}，API {d['API']}，{others}。结算以体彩为准。")
        for d in a['对不上']:
            r.append(f"  - 配不上：{d['赛事']} {d['日期']} {vs(d)}（{d['原因']}）。")
    b=(early or {}).get('9.4')
    if b:
        r.append(f"- 9.4 首发：昨天今日名单 {b['名单场数']} 场，有 API 编号 {b['有编号']} 场，拿到首发 {b['有首发']} 场"
                 + (f"；补请求今天的赛程 {b['补今天赛程']} 次" if b.get('补今天赛程') else '') + '。')
        for d in b['对不上']:
            r.append(f"  - 配不上：{d['赛事']} {vs(d)}（{d['原因']}）。")
        for d in b.get('未完场',[]):
            r.append(f"  - 未完场：{d['赛事']} {vs(d)}，{d['开球']} 开球，不到 150 分钟，没请求。")
        for d in b.get('未打完',[]):
            r.append(f"  - 未打完：{d['赛事']} {vs(d)}，状态 {d['状态']}，不存首发。")
    if noon:
        r.append(f"- 9.2：今日名单 {noon['名单场数']} 场，对上编号 {noon['对上']} 场；伤停 {noon['伤停条数']} 条；"
                 f"赔率存了 {noon['赔率场数']} 场" + (f"，额度不够跳过 {noon['赔率跳过']} 场" if noon['赔率跳过'] else '') + '。')
        for d in noon['对不上']:
            r.append(f"  - 配不上：{d['赛事']} {vs(d)}（{d['原因']}）。")
    t=(early or {}).get('对照表')
    if t:
        r.append(f"- 球队对照表 API 三列改了 {t['改动行']} 行，冲突 {len(t['冲突'])} 队。")
        for c in t['冲突']:
            r.append(f"  - 冲突：{c['球队']}（{c['球队ID']}），原编号 {c['原编号'] or '无'}，新编号 {c['新编号']}。")
    fails=[*(early or {}).get('失败',[]),*(noon or {}).get('失败',[])]
    r.extend(['','### 失败',''])
    r.extend([f"- {f['步骤']}：{f.get('请求','')} {f['原因']}".replace('  ',' ') for f in fails] or ['- 无。'])
    return r


def report(day):
    folder=local_day(day)
    def file(name):
        path=folder/(name+'.json')
        return read(path) if path.is_file() else None
    early,lunch,update,late=[file(s) for s in ('早更新','今日名单','近况刷新','赛后核对')]
    cap=file('早采集')
    trial_info=file('试跑报告附加')
    retrial=(folder/'第一次试跑/试跑报告附加.json').is_file()
    step1=cap['统计'] if cap else {}
    step2=lunch['统计'] if lunch else {}
    step4=old_metrics(folder) if trial_info else Counter()
    if lunch:
        stage2=f"{len(lunch['场次'])} 场，{len(lunch['球队'])} 支队"
    else:
        stage2='还未完成'
    light_trial = update is not None and '逐场' in update
    edition = (' · 第三次试跑（D-026）' if light_trial and retrial else
               ' · 第二次试跑（D-025）' if retrial else '试跑' if trial_info else '')
    r=[f'# {day} 每日更新'+edition,'','以下时间和日期均为北京时间。只发布处理结果和汇总。','']
    if light_trial and retrial:
        r.extend(['本轮按 D-026 重跑 9.3。早更新及今日名单沿用 D-025 第二次试跑，赛后核对沿用首次试跑。',''])
    r.extend(['| 步骤 | 用时 | 原站请求 | 结果 |','| --- | ---: | ---: | --- |'])
    if early:
        combined=step1.get('用时秒',0)+early['用时秒']
        r.append(f"| 9.1 早更新 | {fmt(combined)} | {step1.get('请求数',0)} | "
                 f"入库 {early['入库']} 场，双源一致 {early['双源一致']} 场，新增 {early['其中新增']} 场 |")
    else:
        r.append('| 9.1 早更新 | — | — | 未运行 |')
    r.append(f"| 9.2 午更新 | {fmt(step2.get('用时秒'))} | {step2.get('请求数','—')} | {stage2} |")
    if update:
        queries=update.get('模型',{}).get('网页检索词数',update['检索数'])
        r.append(f"| 9.3 近况刷新 | {fmt(update['用时秒'])} | {update['请求数']} | {queries} 句检索，"
                 f"{len(update['核查页'])} 页核查，{len(update['改动'])} 页事实有改动 |")
    else:
        r.append('| 9.3 近况刷新 | — | — | 未运行 |')
    if late:
        elapsed = (f"试跑历时 {fmt(trial_info['赛后历时秒'])}，其中比对 {fmt(late['用时秒'])}" if trial_info
                   else fmt(late['用时秒']))
        r.append(f"| 9.4 赛后核对{'（沿用首次）' if retrial else ''} | {elapsed} | {late['请求数']+step4['请求数']} | "
                 f"{late['场数']} 场，{late['对']} 对、{late['错']} 错、{late['未核']} 未核 |")
    else:
        r.append('| 9.4 赛后核对 | — | — | 未运行 |')
    if early:
        e=early
        counts=e['来源计数']
        r.extend(['','## 早更新','',f"赛果日期 {cap['赛果日期']}。按赛事、核定主客队配对，北京时间前后各放一天。"
                  f"体彩完场 {e['体彩完场数']} 场、球探完场 {e['球探完场数']} 场，"
                  f"体彩与球探一致 {counts.get('体彩加球探',0)} 场，"
                  f"本机 Football-data 与球探一致 {counts.get('本机文件加球探',0)} 场。"
                  f"体彩缺对应或比分有差异 {len(e['体彩差异'])} 场。结算以体彩为准。",''])
        singles=Counter(d['赛事'] for d in e['球探单源'])
        if singles:
            detail='、'.join(f'{name} {n} 场' for name,n in sorted(singles.items()))
            r.append(f"- {sum(singles.values())} 场以球探比分入库，标为「单源（待核）」"
                     f"（{detail}）。体彩没有对应、本机未有同场结果。积分榜和走势均已计入。")
        for d in e['体彩差异']+e['球探缺口']:
            r.append(f"- {d['赛事']} {d['主队']}－{d['客队']}：{d['原因']}。")
        r.extend(['',f"更新 {len(e['比对覆盖'])} 个赛事的库内积分榜，"
                     f"{sum(v['对照行']>0 for v in e['比对覆盖'].values())} 个有 Sportsmole 可比较的行，共 {len(e['榜差异'])} 行有差异。"
                     "下列差异保留双方原值，未用渠道覆盖库内运算。",''])
        for league,c in e['比对覆盖'].items():
            if not c['对照行']:
                m=cap['Sportsmole'][league]
                status=m.get('status')
                if status in (301,302,303,307,308) and m.get('location'):
                    why=f'HTTP {status} 跳转，按每赛事一次请求留缺'
                else:
                    why=m.get('缺') or ('页面没有可比同季榜' if status==200 else f'HTTP {status}')
                r.append(f"- {league}：重算 {c['库榜行']} 行，渠道无可比行（{why}）。")
            elif c['对照行']!=c['库榜行']:
                r.append(f"- {league}：可比 {c['对照行']}/{c['库榜行']} 行。")
        for l in e['榜差异']:
            r.append(f"- {l['赛事']} · {l['球队']}："+'、'.join(l['差异'])+'。'+l['说明'])
        if any(l['赛事'] in ('荷甲','荷乙') for l in e['榜差异']):
            r.extend(['','荷兰联赛名次口径和已核的规程出处见[积分榜核对](../积分榜核对.md)。'])
        fd=e['本机文件']
        r.extend(['',f"球探未赛 {e['未赛场数']} 场，公布至 {e['未赛公布截止'] or '未见'}。"
                  f"本机 Football-data 新增或改动 {len(fd['变动'])} 个，缺 {', '.join(fd['缺']) or '无'}。未请求站点。"])
    if lunch:
        r.extend(['','## 今日名单与近况','',
                 f"采集于 {iso_time(lunch['来源']['checked']):%Y-%m-%d %H:%M:%S}。接口应纳入的窗口为当日 12:00 至次日 12:00（不含终点）。"
                 f"按挂牌及双方本季范围筛选，计入暂停销售的场次，结果 {stage2}。"])
        if '挂牌' in lunch:
            r.append(f"接口挂牌 {lunch['挂牌']} 场，其中销售暂停 {lunch['暂停']} 场，实时可售 {lunch['全部在售']} 场。")
        if lunch['场次'] and all('销售状态' in g for g in lunch['场次']):
            states=Counter(g['销售状态'] for g in lunch['场次'])
            r.append('入选场次的销售状态为'+'、'.join(f'{k} {n} 场' for k,n in sorted(states.items()))+'。')
        if update:
            if not update['排入']:
                r.append('今日名单没有可刷新球队，近况程序走空队列，无检索、无文件改动。本次没有实测非空队列的模型检索。')
            else:
                r.append('')
                r.extend(f"- {i['页']}：{'、'.join(i['改动']) or '仅更新时间和核查记录'}。" for i in update['核查页'])
                if update['超额']:
                    r.extend(['',f"按开球顺序取前 {update['排入']} 支，后面 {update['超额']} 支待刷。"])
    if late:
        r.extend(['','## 赛后核对','',*(['沿用首次试跑结果，本轮未重跑 9.4。',''] if retrial else []),f"{late['范围']}。{late['场数']} 场中，查到实际名单 {late['有实际名单']} 场，"
                 f"{late['可计分场数']} 场有可计分的明确赛前声明。按渠道、赛事、球队与球员去重。"
                 "并列多家声明分别计分。入选替补不等于登场。",''])
        for c in late['逐渠道']:
            r.append(f"- {c['赛事']} · {c['渠道']}：{c.get('对',0)} 对、{c.get('错',0)} 错、{c.get('未核',0)} 未核。")
        for e in late['错误']:
            r.append(f"- 判错：{e['赛事']} {e['比赛']}，{e['球员']}，{e['说明']}。")
        for g in late['场次']:
            if '赛事' in g and (not g['实际'] or not g['已核声明']):
                r.append(f"- 未核场次 {g['比赛']}（{g['主队']}－{g['客队']}）："+
                         ('缺同场实际名单。' if not g['实际'] else '没有可计分的赛前缺阵声明。'))
        r.extend(['','逐球员结果和双方证据链接见[渠道记分](../../数据/渠道记分.csv)。'])
    audit=file('日更自查')
    if audit:
        access=audit['访问']
        scope = '本轮'
        if light_trial and retrial and access['总请求']>update['请求数']:
            scope = '含首场诊断的审计时段'
        r.extend(['',f"{scope}原站请求 {access['总请求']} 次（含 robots.txt），"
                     f"最短同站间隔 {access['最短同站间隔']} 秒，北京时间当日单站最高 {access['北京日单站最高']} 次。"
                     f"日更 {audit['外链数']} 个外链逐个核对。[引用和访问自查](../../实施/证据/阶段5/{day}-引用自查.json)"])
    r.extend(api_section(file('接口早'),file('接口午')))
    previous_update = folder/'第二次试跑/近况刷新.json'
    previous = read(previous_update) if previous_update.is_file() else None
    r.extend(['','## 9.3 模型用量与周额度','',*usage_report(update,previous),
              '', '未安装或改动任何定时任务。'])
    path=ROOT/'报告/每日'/f'{day}.md'
    replace(path,('\n'.join(r)+'\n').encode())
    return path


def light_usage_report(update, previous):
    rows = update['逐场']
    if not rows:
        return ['本轮没有完成逐场会话。']
    n = len(rows)
    net = ['| 比赛 | 模型调用 | 总 tokens | 缓存命中 | 用时 | 检索句 | 读页槽 | 读到正文 | 核查页 |',
           '| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |']
    total = cached = calls = 0
    for g in rows:
        m = g['模型']
        hit = (m['令牌'] or {}).get('cached_input_tokens',0)
        total += m['累计令牌']
        cached += hit
        calls += m['模型调用']
        net.append(f"| {g['主队']}－{g['客队']} | {m['模型调用']} | {m['累计令牌']:,} | {hit:,} | "
                   f"{fmt(g['用时秒'])} | {g['检索']} | {g['读页']} | {g['读取正文']} | {g['发布']} |")
    net.append(f"| 合计（{n}/{update['计划场数']} 场） | {calls:,} | {total:,} | {cached:,} | "
               f"{fmt(update['用时秒'])} | {update['检索数']} | {update['读页']} | "
               f"{sum(g['读取正文'] for g in rows)} | {len(update['核查页'])} |")
    net.extend(['','总 tokens 已含缓存命中的输入。读页槽含试读及同站跳转，robots.txt 计入原站请求。'
                  '读到正文按场内去重后的成功核读计。模型调用按各会话 PreModelRequest 请求次数记，含重试。',
                f"留存 {update['缺阵']} 条带同场正文和时间的缺阵声明，供赛后核对。"])
    above = [f"{g['主队']}－{g['客队']}" for g in rows if g['模型']['累计令牌']>1_000_000]
    if above:
        net.append('超出每场 100 万 tokens 目标：'+'、'.join(above)+'。')
    elif n==update['计划场数']:
        net.append('所有场次均在每场 100 万 tokens 目标内。')
    if n==8:
        net.append('8 场合计超出每天 1,000 万 tokens 的目标。' if total>10_000_000
                   else '8 场合计在每天 1,000 万 tokens 的目标内。')
    if update.get('停止'):
        net.append(update['停止']+'。')
    first = rows[0]['模型'].get('周额度开始')
    last = rows[-1]['模型'].get('周额度结束')
    delta = None
    if first and last:
        def sample(value):
            time = iso_time(value['采样']).astimezone(BJ)
            return f"{time:%H:%M:%S} 已用 {value['周额度已用']:g}%"
        net.append(f"本轮第一个会话最早周额度样本 {sample(first)}，最后会话末样本 {sample(last)}。")
        if first['重置'] and last['重置'] and abs(first['重置']-last['重置'])<60:
            delta = last['周额度已用']-first['周额度已用']
        else:
            net.append('周额度采样跨重置窗口，无法直接相减。')
    else:
        net.append('未取得首场及末场的完整周额度样本。')
    if previous:
        old = previous['模型']
        a,b = (old.get(k) for k in ('周额度开始','周额度结束'))
        weekly = f"，周额度 {a['周额度已用']:g}%→{b['周额度已用']:g}%" if a and b else ''
        net.extend(['',f"第二次试跑同一批 8 场、{previous['排入']} 支队共 "
                       f"{old['模型调用']:,} 次模型调用、{old['累计令牌']:,} tokens"
                       f"（缓存命中 {old['令牌']['cached_input_tokens']:,}）、"
                       f"{old['网页检索词数']:,} 句检索{weekly}。"])
    net.extend(['','按本次逐场均值线性估算。假设每场两队、同等新闻量与缓存情况、无冬窗加搜。'
                  '周末情景包含 30 场的完整工作量，单次试跑仍按 40 支队封顶。'
                  f"平均每场 {update['检索数']/n:.2f} 句检索、{update['读页']/n:.2f} 次读页、"
                  f"{calls/n:.2f} 次模型调用，折合每队 {update['检索数']/(2*n):.2f} 句检索。",'',
                '| 假设 | 模型调用 | 检索句 | 读页槽 | 总 tokens | 缓存命中 |',
                '| --- | ---: | ---: | ---: | ---: | ---: |'])
    for label,games in (('平常 8 场 / 16 队',8),('周末 30 场 / 60 队',30)):
        numbers = [calls,update['检索数'],update['读页'],total,cached]
        net.append(f"| {label} | "+' | '.join(f'{round(v*games/n):,}' for v in numbers)+' |')
    if delta is not None and delta>0:
        net.extend(['',f"按周额度的整数读数直接外推，8 场约 {delta*8/n:.2g} 个点，"
                       f"30 场约 {delta*30/n:.2g} 个点。读数跨档及账号同期使用都会影响这个粗估。"])
    elif delta==0:
        net.extend(['','本轮周额度显示值未变，无法用整数读数折算实际百分点。表内用量以各场会话令牌为准。'])
    if any(g['缺口'] for g in rows):
        net.extend(['','**逐场缺口**',''])
        for g in rows:
            if g['缺口']:
                # 缺口只公布摘要，原始网址和完整核查文本留本机。
                reasons = [re.sub(r'https?://[^\s、；，。！？（）]+','原站页面',v).strip('。；')
                           for v in g['缺口']]
                net.append(f"- {g['主队']}－{g['客队']}。"+'。'.join(dict.fromkeys(reasons))+'。')
    return net


def usage_report(update,previous=None):
    if update and '逐场' in update:
        return light_usage_report(update,previous)
    if not update or not update.get('排入'):
        return ['近况没有启动模型，暂无非空队列的日常额度实测。']
    model=update.get('模型',{})
    usage=model.get('令牌') or {}
    calls=model.get('模型调用')
    a,b=(model.get(k) for k in ('周额度开始','周额度结束'))
    lines=[f"新会话模型调用 {calls if calls is not None else '未取得'} 次"
           "（按 token_count 中累计令牌上升的次数）。"]
    if usage:
        total=usage['input_tokens']+usage['output_tokens']
        cached=usage.get('cached_input_tokens',0)
        lines.append(f"共 {total:,} tokens，输入 {usage['input_tokens']:,}（其中缓存命中 {cached:,}），"
                     f"输出 {usage['output_tokens']:,}。")
    if a and b:
        def sample(value):
            stamp=iso_time(value['采样']).astimezone(BJ)
            return f"{stamp:%H:%M:%S} 已用 {value['周额度已用']:g}%"
        lines.append(f"同一新会话周额度最早样本 {sample(a)}，最后样本 {sample(b)}。"
                     "最早样本采于首次返回用量时。百分比是账号周窗口读数。")
        same_window=(a['重置'] is not None and b['重置'] is not None and abs(a['重置']-b['重置'])<60)
        if same_window:
            delta=b['周额度已用']-a['周额度已用']
            lines.append(f"窗口内显示变化 {delta:+g} 个百分点。")
        else:
            lines.append("跨周窗口或重置时间缺失，百分比无法直接相减。")
    else:
        same_window=False
        lines.append('该会话缺可核实的周额度起止读数。')
    teams=update['排入']
    queries=model.get('网页检索词数',update['检索数'])
    if queries!=update['检索数']:
        lines.append(f"新会话的工具记录有 {queries} 句搜索，逐队核查记录列了其中 {update['检索数']} 句。")
    average=queries/teams
    factor=16/teams
    lines.append(f"平常一天按 8 场、16 支不重复球队、每队 {average:.1f} 句检索（本轮 {queries} 句除以 {teams} 支）估算，"
                 f"约 {round(16*average)} 句检索。")
    if usage:
        uncached=total-cached
        lines.append(f"按队数线性折算约 {round(total*factor):,} tokens"
                     f"（去掉缓存命中的输入后约 {round(uncached*factor):,}）。单个长会话扩充上下文时，成本可能高于线性值。")
    if same_window:
        if delta>0:
            lines.append(f"按显示变化折算约 {delta*factor:.2g} 个周额度百分点/天。"
                         "账号读数可能包含其他会话，并受显示精度影响，按数量级参考。")
        elif delta==0:
            lines.append("起止百分比显示相同。以整数百分点读数作粗估，"
                         f"普通日的消耗低于约 {factor:g} 个百分点的可辨读数；实际分数无法由本轮读出。")
        else:
            lines.append('周额度读数倒退，本轮无法从百分比估算每日消耗。')
    return lines
