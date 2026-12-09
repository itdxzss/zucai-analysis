"""仅发布日更汇总，快照和逐场原件留在本机。"""
from collections import Counter
from datetime import datetime

from 每日.通用 import ROOT, local_day, read, replace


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


def report(day):
    folder=local_day(day)
    def file(name):
        path=folder/(name+'.json')
        return read(path) if path.is_file() else None
    early,lunch,update,late=[file(s) for s in ('早更新','今日名单','近况刷新','赛后核对')]
    cap,begin,end=[file(s) for s in ('早采集','额度开始','额度结束')]
    trial_info=file('试跑报告附加')
    step1=cap['统计'] if cap else {}
    step2=lunch['统计'] if lunch else {}
    step4=old_metrics(folder) if trial_info else Counter()
    if lunch:
        stage2=f"{len(lunch['场次'])} 场，{len(lunch['球队'])} 支队"
    else:
        stage2='还未完成'
    r=[f'# {day} 每日更新'+('试跑' if trial_info else ''),'','以下时间和日期均为北京时间。只发布处理结果和汇总。','',
       '| 步骤 | 用时 | 原站请求 | 结果 |','| --- | ---: | ---: | --- |']
    if early:
        combined=step1.get('用时秒',0)+(trial_info['早入库用时秒'] if trial_info else early.get('用时秒',0))
        new=trial_info.get('新增',early['其中新增']) if trial_info else early['其中新增']
        r.append(f"| 9.1 早更新 | {fmt(combined)} | {step1.get('请求数',0)} | 双源一致 {early['双源一致']} 场，新增 {new} 场 |")
    else:
        r.append('| 9.1 早更新 | — | — | 未运行 |')
    r.append(f"| 9.2 午更新 | {fmt(step2.get('用时秒'))} | {step2.get('请求数','—')} | {stage2} |")
    if update:
        r.append(f"| 9.3 近况刷新 | {fmt(update['用时秒'])} | {update['请求数']} | {update['检索数']} 条检索，"
                 f"{len(update['核查页'])} 页核查，{len(update['改动'])} 页事实有改动 |")
    else:
        r.append('| 9.3 近况刷新 | — | — | 未运行 |')
    if late:
        elapsed = (f"试跑历时 {fmt(trial_info['赛后历时秒'])}，其中比对 {fmt(late['用时秒'])}" if trial_info
                   else fmt(late['用时秒']))
        r.append(f"| 9.4 赛后核对 | {elapsed} | {late['请求数']+step4['请求数']} | "
                 f"{late['场数']} 场，{late['对']} 对、{late['错']} 错、{late['未核']} 未核 |")
    else:
        r.append('| 9.4 赛后核对 | — | — | 未运行 |')
    if early:
        e=early
        r.extend(['','## 早更新','',f"赛果日期 {cap['赛果日期']}。附录 A 内体彩完场 {e['体彩完场数']} 场、球探完场 "
            f"{e['球探完场数']} 场，双源比分一致 {e['双源一致']} 场，体彩无对应或比分差异 {len(e['体彩差异'])} 场。"
            f"球探未配对 {len(e['球探单源'])} 场，未作为双源结果入库；结算以体彩为准。"])
        for d in e['体彩差异']+e['球探单源']:
            r.append(f"- {d['赛事']} {d['主队']}－{d['客队']}：{d['原因']}。")
        r.extend(['',f"更新 {len(e['比对覆盖'])} 个赛事的库内积分榜，"
                     f"{sum(v['对照行']>0 for v in e['比对覆盖'].values())} 个有 Sportsmole 可比较的行，共 {len(e['榜差异'])} 行有差异。"
                     "下列差异保留双方原值，未用渠道覆盖库内运算。"])
        for league,c in e['比对覆盖'].items():
            if not c['对照行']:
                m=cap['Sportsmole'][league]
                why=m.get('缺') or ('有响应但没有可比同季榜' if m.get('status')==200 else f"HTTP {m.get('status')}")
                r.append(f"- {league}：重算 {c['库榜行']} 行，渠道无可比行（{why}）。")
            elif c['对照行']!=c['库榜行']:
                r.append(f"- {league}：可比 {c['对照行']}/{c['库榜行']} 行。")
        for l in e['榜差异']:
            r.append(f"- {l['赛事']} · {l['球队']}："+'；'.join(l['差异'])+'。')
        fd=e['本机文件']
        r.extend(['',f"球探未赛 {e['未赛场数']} 场，公布至 {e['未赛公布截止'] or '未见'}。"
                  f"本机 Football-data 新增或改动 {len(fd['变动'])} 个，缺 {', '.join(fd['缺']) or '无'}。未请求站点。"])
    if lunch:
        r.extend(['','## 今日名单与近况','',
                 f"采集于 {datetime.fromisoformat(lunch['来源']['checked']):%Y-%m-%d %H:%M:%S}。接口应纳入的窗口为当日 12:00 至次日 12:00（不含终点）。"
                 f"筛选条件是实际在售且双方都在本季范围，结果 {stage2}。"])
        if '挂牌' in lunch:
            r.append(f"接口挂牌 {lunch['挂牌']} 场，其中销售暂停 {lunch['暂停']} 场，实时可售 {lunch['全部在售']} 场。")
        if update:
            if not update['排入']:
                r.append('今日名单没有可刷新球队，近况程序走空队列，无检索、无文件改动。本次没有实测非空队列的模型检索。')
            else:
                r.extend(f"- {i['页']}：{', '.join(i['改动']) or '仅更新时间和核查记录'}。" for i in update['核查页'])
                if update['超额']:
                    r.append(f"按开球顺序取前 {update['排入']} 支，后面 {update['超额']} 支待刷。")
    if late:
        r.extend(['','## 赛后核对','',f"{late['范围']}。{late['场数']} 场中，查到实际名单 {late['有实际名单']} 场，"
                 f"{late['可计分场数']} 场有可计分的明确赛前声明。按渠道、赛事、球队与球员去重。"
                 "并列多家声明分别计分。入选替补不等于登场。"])
        for c in late['逐渠道']:
            r.append(f"- {c['赛事']} · {c['渠道']}：{c.get('对',0)} 对、{c.get('错',0)} 错、{c.get('未核',0)} 未核。")
        for e in late['错误']:
            r.append(f"- 判错：{e['赛事']} {e['比赛']}，{e['球员']}，{e['说明']}。")
        for g in late['场次']:
            if '赛事' in g and (not g['实际'] or not g['已核声明']):
                r.append(f"- 未核场次 {g['比赛']}（{g['主队']}－{g['客队']}）："+
                         ('缺同场实际名单。' if not g['实际'] else '没有可计分的赛前缺阵声明。'))
        r.append('逐球员结果和双方证据链接见[渠道记分](../../数据/渠道记分.csv)。')
    if trial_info:
        r.extend(['',*trial_info.get('核对说明',[])])
    r.extend(['','## 周额度',''])
    if begin and end:
        a,b=begin['周额度已用'],end['周额度已用']
        if (begin.get('重置') is not None and end.get('重置') is not None and
                abs(begin['重置']-end['重置'])<60):
            r.append(f"Codex 会话 token_count：周额度已用 {a:g}% → {b:g}%，变动 {b-a:+g} 个百分点。"
                     "它是账号窗口的读数，不是 9.3 单独用量。" + ("本次近况队列为空。" if update and not update["排入"] else ""))
            if begin.get('令牌') and end.get('令牌'):
                t0,t1=begin['令牌']['total_tokens'],end['令牌']['total_tokens']
                r.append(f"本次调度会话累计处理量增加 {t1-t0:,} tokens（含缓存和实现、调试，不作为日常成本）。")
        else:
            r.append(f"前 {a:g}%，后 {b:g}%；采样间周窗口重置，不能相减。")
    else:
        r.append('当前进程没有可核的会话周额度起止状态，未估算试跑实际百分比。')
    r.extend(['','普通日暂按 8 场、16 支不重复球队，每队英语和当地语言共 20 句检索'
              '（6 句伤停、10 句场外、2 句教练、2 句转会）估算，共约 320 句；另读每队约 6～10 个原站正文。'
              '程序取数与比较不启动模型。以 D-024 的 107 页、约 1 个周额度百分点作粗锚，并给每日四块刷新留出更宽的余量，'
              '普通日先按约 0.15～0.4 个百分点估算，折合一周约 1～3 个百分点。'
              '这是数量级估算，不是本次空队列实测。若开足 40 支，检索约 800 句，额度需另测。',
              '', '未安装或改动任何定时任务。'])
    path=ROOT/'报告/每日'/f'{day}.md'
    replace(path,('\n'.join(r)+'\n').encode())
    return path
