"""API-Football（v3）接口模块，后面各阶段共用（D-028 第 5 条）。

只用标准库，Python 3.9 能跑。做五件事：
- 读 key：~/.config/zucai-kb/keys.json 的 api_football 字段。key 不打印、不落盘。
- 控节奏：两次请求之间至少 7 秒（免费档每分钟 10 次）。跨进程也算，看用量表最后一行。
- 记用量：本机/api-football/用量.csv，每次请求一行，按 UTC 日期计数（额度在 UTC 0 点重置）。
  一天到上限（默认 90 次）就停；/status 不计额度。服务器响应头报的当日已用数也算，取两者大的。
- 存原始响应：本机/api-football/原始/<UTC 日期>/。/status 的 account 段（姓名、邮箱）先删掉。
- 停：HTTP 不是 200（429、5xx 等）、网络错误、errors 里报限流或 key 无效，都停下，不自动重试。
  errors 非空的其他情况（比如免费档查不了这个赛季），这次请求算失败，原文留下，不停。

日志、报错、异常信息里出现 key 的地方，一律换成 ***。
"""
import csv
import fcntl
import hashlib
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from 时间 import iso_time

ROOT = Path(__file__).resolve().parents[2]
BASE = 'https://v3.football.api-sports.io'
KEY_FILE = Path.home() / '.config/zucai-kb/keys.json'
LOCAL = ROOT / '本机/api-football'
INTERVAL = 7.0
DAILY_LIMIT = 90
FREE = {'/status'}
COLUMNS = ['时间UTC', '端点', '参数', 'HTTP状态', '计额度', 'errors摘要',
           '当日上限', '当日剩余', '分钟上限', '分钟剩余']
QUOTA_HEADERS = {'当日上限': 'x-ratelimit-requests-limit', '当日剩余': 'x-ratelimit-requests-remaining',
                 '分钟上限': 'x-ratelimit-limit', '分钟剩余': 'x-ratelimit-remaining'}
# errors 里出现这些字段名，说明继续请求没有意义（限流、额度用完、key 有问题），整轮停下。
STOP_ERROR_FIELDS = re.compile(r'^(?:ratelimit|requests|token|access)$', re.I)


class ApiError(RuntimeError):
    """本模块抛出的所有异常的基类，信息里的 key 已换成 ***。"""


class Stopped(ApiError):
    """不能再发请求：429、5xx、网络错误、限流、key 问题。本客户端之后的请求一律拒绝。

    result：引起停下的那次请求的结果（请求没发出去时为 None）。
    """

    def __init__(self, message, result=None):
        super().__init__(message)
        self.result = result


class QuotaReached(Stopped):
    """当日计额度的请求到了上限。"""


class Failed(ApiError):
    """这一次请求失败（errors 非空），可以接着发别的请求。result 里有 errors 原文。"""

    def __init__(self, message, result):
        super().__init__(message)
        self.result = result


def redact(text, key):
    text = str(text)
    return text.replace(key, '***') if key else text


def errors_present(errors):
    """errors 可能是 []、{}、非空列表或非空字典，也可能缺失（None）。"""
    if errors is None:
        return False
    if isinstance(errors, (list, dict, str)):
        return len(errors) > 0
    return True


def error_fields(errors):
    if isinstance(errors, dict):
        return [str(k) for k in errors]
    return []


def errors_summary(errors, limit=300):
    if not errors_present(errors):
        return ''
    text = json.dumps(errors, ensure_ascii=False, sort_keys=True)
    return text if len(text) <= limit else text[:limit] + '…'


def strip_account(body):
    """删掉 /status 返回的 account 段。response 可能是字典，也可能是列表。"""
    if not isinstance(body, dict):
        return body
    resp = body.get('response')
    if isinstance(resp, dict):
        resp.pop('account', None)
    elif isinstance(resp, list):
        for item in resp:
            if isinstance(item, dict):
                item.pop('account', None)
    body.pop('account', None)
    return body


def read_key(path=KEY_FILE):
    try:
        data = json.loads(Path(path).read_text())
    except FileNotFoundError:
        raise ApiError('找不到 key 文件：' + str(path)) from None
    except ValueError:
        raise ApiError('key 文件不是合法 JSON：' + str(path)) from None
    key = data.get('api_football') if isinstance(data, dict) else None
    if not isinstance(key, str) or not key.strip():
        raise ApiError('key 文件里没有 api_football 字段')
    return key.strip()


def urllib_transport(url, headers, timeout):
    """真正发请求。返回 (HTTP 状态, 响应头字典（小写键）, 响应体字节)。网络错误原样抛 OSError。"""
    try:
        resp = urlopen(Request(url, headers=headers), timeout=timeout)
    except HTTPError as exc:
        resp = exc
    with resp:
        status = resp.status if hasattr(resp, 'status') else resp.code
        head = {k.lower(): v for k, v in resp.headers.items()}
        return status, head, resp.read()


def utc_now(clock):
    return datetime.fromtimestamp(clock(), timezone.utc)


def stderr_log(text):
    print(text, file=sys.stderr, flush=True)


class Client:
    """用法：

        c = Client()
        r = c.request('/fixtures', {'ids': '1-2-3'})   # errors 非空时 r['ok'] 为 False
        r = c.get('/fixtures', {'ids': '1-2-3'})       # errors 非空时抛 Failed

    返回的 r 有：ok、端点、参数、HTTP状态、errors、results、paging、response、原始文件、额度。
    """

    def __init__(self, key=None, key_file=KEY_FILE, local=LOCAL, daily_limit=DAILY_LIMIT,
                 interval=INTERVAL, transport=urllib_transport, clock=time.time, sleep=time.sleep,
                 log=stderr_log, timeout=60):
        self.key = key if key is not None else read_key(key_file)
        self.local = Path(local)
        self.usage = self.local / '用量.csv'
        self.raw = self.local / '原始'
        self.daily_limit = daily_limit
        self.interval = interval
        self.transport = transport
        self.clock = clock
        self.sleep = sleep
        self._log = log
        self.timeout = timeout
        self.stopped = None
        self.server_used = {}  # UTC 日期 -> 服务器报的当日已用数
        self._last = None

    # ---- 工具 ----
    def log(self, text):
        self._log(redact(text, self.key))

    def _stop(self, reason, cls=Stopped, result=None):
        self.stopped = redact(reason, self.key)
        self.log('停下：' + self.stopped)
        raise cls(self.stopped, result)

    def _rows(self):
        if not self.usage.is_file():
            return []
        with self.usage.open(newline='', encoding='utf-8') as f:
            return list(csv.DictReader(f))

    def used_today(self, day=None):
        """本机记的当日计额度请求数，和服务器响应头报的已用数，取大的。"""
        day = day or utc_now(self.clock).date().isoformat()
        local = sum(1 for r in self._rows() if r['时间UTC'].startswith(day) and r['计额度'] == '是')
        return max(local, self.server_used.get(day, 0))

    def _wait(self):
        last = self._last
        rows = self._rows()
        if rows:
            try:
                prev = iso_time(rows[-1]['时间UTC']).timestamp()
                last = prev if last is None else max(last, prev)
            except ValueError:
                pass
        if last is not None:
            gap = last + self.interval - self.clock()
            if gap > 0:
                self.sleep(gap)

    def _append(self, row):
        new = not self.usage.is_file()
        self.usage.parent.mkdir(parents=True, exist_ok=True)
        with self.usage.open('a', newline='', encoding='utf-8') as f:
            w = csv.DictWriter(f, fieldnames=COLUMNS)
            if new:
                w.writeheader()
            w.writerow({k: redact(row.get(k, ''), self.key) for k in COLUMNS})

    def _save_raw(self, start, endpoint, params, status, head, body, text):
        day = start.date().isoformat()
        folder = self.raw / day
        folder.mkdir(parents=True, exist_ok=True)
        tag = hashlib.sha256(json.dumps([endpoint, params], sort_keys=True).encode()).hexdigest()[:10]
        name = start.strftime('%H%M%S-%f') + '-' + endpoint.strip('/').replace('/', '_') + '-' + tag + '.json'
        keep = {k: v for k, v in head.items() if k.startswith('x-ratelimit') or k in ('date', 'content-type')}
        record = {'请求时间UTC': start.isoformat(timespec='milliseconds'), '端点': endpoint, '参数': params,
                  'HTTP状态': status, '响应头': keep}
        if body is not None:
            record['响应'] = body
        else:
            record['响应文本'] = text[:20000]
        data = redact(json.dumps(record, ensure_ascii=False, indent=1), self.key)
        path = folder / name
        path.write_text(data + '\n', encoding='utf-8')
        return path

    # ---- 主入口 ----
    def request(self, endpoint, params=None):
        if not endpoint.startswith('/'):
            endpoint = '/' + endpoint
        params = {k: str(v) for k, v in (params or {}).items()}
        if self.stopped:
            raise Stopped('之前已经停下：' + self.stopped)
        counted = endpoint not in FREE
        self.local.mkdir(parents=True, exist_ok=True)
        with (self.local / '用量.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if counted and self.used_today() >= self.daily_limit:
                self._stop('今天（UTC）已用 %d 次，到上限 %d 次' % (self.used_today(), self.daily_limit),
                           QuotaReached)
            self._wait()
            start = utc_now(self.clock)
            url = BASE + endpoint + ('?' + urlencode(params) if params else '')
            row = {'时间UTC': start.isoformat(timespec='milliseconds'), '端点': endpoint,
                   '参数': urlencode(params), '计额度': '是' if counted else '否'}
            failure = None
            try:
                status, head, raw = self.transport(url, {'x-apisports-key': self.key,
                                                         'Accept': 'application/json'}, self.timeout)
            except Exception as exc:  # 网络错误、超时等，不重试
                failure = redact(type(exc).__name__ + ': ' + str(exc), self.key)[:300]
            self._last = self.clock()
            if failure is not None:
                # 在 except 块外面抛，免得原异常（可能带 key）挂在 __context__ 上被打印出来。
                row['HTTP状态'] = '网络错误'
                row['errors摘要'] = failure
                self._append(row)
                self._stop('网络错误，不重试：' + failure, result={
                    'ok': False, '端点': endpoint, '参数': params, 'HTTP状态': '网络错误', 'errors': failure,
                    'results': None, 'paging': None, 'response': None, '原始文件': None, '额度': {},
                    '时间UTC': row['时间UTC']})
            head = {str(k).lower(): v for k, v in (head or {}).items()}
            quota = {name: head.get(h, '') for name, h in QUOTA_HEADERS.items()}
            row.update(quota)
            row['HTTP状态'] = str(status)
            text = raw.decode('utf-8', errors='replace') if isinstance(raw, bytes) else str(raw)
            try:
                body = json.loads(text)
            except ValueError:
                body = None
            if endpoint == '/status':
                body = strip_account(body)
            errors = body.get('errors') if isinstance(body, dict) else None
            row['errors摘要'] = errors_summary(errors) if body is not None or status != 200 else '响应不是 JSON'
            self._append(row)
            path = self._save_raw(start, endpoint, params, status, head, body, text)
        self._note_server_used(start, quota)
        result = {'ok': False, '端点': endpoint, '参数': params, 'HTTP状态': status, 'errors': errors,
                  'results': body.get('results') if isinstance(body, dict) else None,
                  'paging': body.get('paging') if isinstance(body, dict) else None,
                  'response': body.get('response') if isinstance(body, dict) else None,
                  '原始文件': str(path), '额度': quota, '时间UTC': row['时间UTC']}
        self.log('%s %s → HTTP %s results=%s%s' % (endpoint, urlencode(params), status, result['results'],
                                                   (' errors=' + row['errors摘要']) if row['errors摘要'] else ''))
        if status != 200:
            self._stop('HTTP %s（%s），不重试' % (status, endpoint), result=result)
        if body is None:
            self._stop('响应不是 JSON（%s）' % endpoint, result=result)
        if errors_present(errors):
            if any(STOP_ERROR_FIELDS.match(f) for f in error_fields(errors)):
                self._stop('errors 报限流、额度或 key 问题：' + errors_summary(errors), result=result)
            return result
        result['ok'] = True
        return result

    def get(self, endpoint, params=None):
        r = self.request(endpoint, params)
        if not r['ok']:
            raise Failed(redact('%s 返回 errors：%s' % (endpoint, errors_summary(r['errors'])), self.key), r)
        return r

    def _note_server_used(self, start, quota):
        try:
            used = int(quota['当日上限']) - int(quota['当日剩余'])
        except (TypeError, ValueError):
            return
        day = start.date().isoformat()
        self.server_used[day] = max(self.server_used.get(day, 0), used)
