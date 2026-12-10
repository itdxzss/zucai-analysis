"""解析 ISO 时间的公用函数（D-032）。/usr/bin/python3 3.9 的 datetime.fromisoformat 不认末尾的 Z，
小数秒也只认 3 位或 6 位，这里先规整再交给它。日期（date.fromisoformat）和钟点不归这里管。"""
import re
from datetime import datetime

_FRACTION = re.compile(r'(T\d{2}:\d{2}:\d{2})\.(\d+)')


def iso_time(text):
    """ISO 8601 字符串（或 bytes）-> datetime。末尾 Z/z 当 +00:00；小数秒补齐或截到 6 位。
    没写时区的照旧返回不带时区的 datetime，和 fromisoformat 一样。"""
    if isinstance(text, bytes):
        text = text.decode('ascii')
    text = text.strip()
    if text[-1:] in ('Z', 'z'):
        text = text[:-1] + '+00:00'
    text = _FRACTION.sub(lambda m: m.group(1) + '.' + (m.group(2) + '000000')[:6], text, count=1)
    return datetime.fromisoformat(text)
