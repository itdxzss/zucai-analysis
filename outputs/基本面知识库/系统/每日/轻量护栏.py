"""逐场账本。搜索和读页在发请求前扣槽，模型进程最多启动 30 次请求。"""
import fcntl
import json
import os
import shlex
import signal
import sys
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

if __package__ in (None, ""):
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

from 每日.通用 import ROOT, read, save

LIMITS = {'检索': 8, '读页': 12, '模型': 30}
ENTRY = ROOT / '系统/每日/每日.py'


@contextmanager
def ledger(work):
    with (work/'计数.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        path = work/'计数.json'
        state = read(path) if path.exists() else dict(检索=[], 读页=[], 模型=[], 缺口=[])
        yield state
        save(path,state)


def reserve(work, kind, entries):
    with ledger(work) as state:
        if len(state[kind])+len(entries)>LIMITS[kind]:
            gap = f'{kind}上限 {LIMITS[kind]}，余项留缺'
            if gap not in state['缺口']:
                state['缺口'].append(gap)
            return False
        state[kind].extend(entries)
        return True


def read_command(work, urls=()):
    return [sys.executable,str(ENTRY),'核读','--工作目录',str(work),*urls]


def approved_read(work, command):
    if not isinstance(command,str):
        return None
    prefix = read_command(work)
    try:
        args = shlex.split(command)
        urls = args[len(prefix):]
        if (args[:len(prefix)]==prefix and urls
                and all(urlsplit(url).scheme=='https' and urlsplit(url).hostname for url in urls)):
            # 不执行原字符串。用只含固定 argv 及逐项转义网址的命令替换它。
            return shlex.join(prefix+urls)
    except ValueError:
        pass
    return None


def search(work, args):
    # Standalone web 工具只许执行检索。open、click、截图和其他直读入口一律拒绝。
    if (not isinstance(args,dict) or not args.keys()<={'search_query','response_length'}
            or not isinstance(args.get('search_query'),list) or len(args['search_query'])!=1):
        return None
    queries = []
    for entry in args['search_query']:
        if not isinstance(entry,dict) or not set(entry)<={'q','domains','recency'}:
            return None
        phrase = entry.get('q')
        if not isinstance(phrase,str) or not phrase.strip() or '\n' in phrase or len(phrase)>180:
            return None
        queries.append(phrase)
    if not reserve(work,'检索',queries):
        return None
    return {'search_query':args['search_query'],'response_length':'short'}


def deny(reason):
    return dict(hookSpecificOutput=dict(hookEventName='PreToolUse',
        permissionDecision='deny',permissionDecisionReason=reason))


def pre_tool(work, event):
    tool, args = event.get('tool_name'), event.get('tool_input')
    if tool=='webrun':
        rewritten = search(work,args)
        if rewritten:
            return dict(hookSpecificOutput=dict(hookEventName='PreToolUse',
                permissionDecision='allow',updatedInput=rewritten))
        return deny('仅允许逐句搜索，最多 8 句。超额或未核到的事项写入缺口。')
    if tool=='Bash' and isinstance(args,dict):
        command = approved_read(work,args.get('command'))
        if command:
            return dict(hookSpecificOutput=dict(hookEventName='PreToolUse',
                permissionDecision='allow',updatedInput={'command':command}))
    return deny('只允许网页标题检索和给定的核读命令。请直接输出 JSON 结果。')


def main(work):
    try:
        event = json.load(sys.stdin)
        if event['hook_event_name']=='PreToolUse':
            print(json.dumps(pre_tool(work,event),ensure_ascii=False))
        elif event['hook_event_name']=='PreModelRequest':
            if not reserve(work,'模型',[event.get('request_id') or event.get('turn_id')]):
                # 钩子是同步的。CLI 不采纳此事件的拒绝返回，因此在钩子返回前结束本场进程组。
                pid = int((work/'进程.pid').read_text())
                if pid!=os.getpgid(pid):
                    raise RuntimeError('逐场进程组不符')
                os.killpg(pid,signal.SIGTERM)
    except (OSError,ValueError,KeyError,RuntimeError) as exc:
        print(str(exc),file=sys.stderr)
        raise SystemExit(2) from exc


if __name__=='__main__':
    main(Path(sys.argv[1]))
