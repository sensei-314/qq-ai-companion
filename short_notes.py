"""short_notes.py —— 短期备忘（承诺/约定/要做的事，5 天有效）

和长期记事本（notes.py）的区别（2026-12-15 更新）：
- 长期：心情、感受、想法、对自己的认识、长期要守的承诺 → write_note，永久
- 短期：这几天要办的临时事、临时约定 → write_short_note，5 天后自动消失
"""

import json
import os
import re
import time
import datetime

from tips import Tips

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FILE = os.path.join(BASE_DIR, "short_notes.jsonl")
KEEP_DAYS = 5
MAX_LINES = 200


def add(text, category=""):
    t = str(text or "").strip()
    if not t:
        return None
    item = {
        "at": int(time.time() * 1000),
        "time": time.strftime("%Y-%m-%d %H:%M"),
        "text": t[:300],
        "cat": str(category or "")[:20],
    }
    try:
        with open(FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(item, ensure_ascii=False) + "\n")
    except Exception:
        return None
    _trim()
    return item


def load(only_valid=True):
    items = []
    try:
        with open(FILE, encoding="utf-8") as f:
            for ln in f:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    items.append(json.loads(ln))
                except Exception:
                    continue
    except FileNotFoundError:
        return []
    except Exception:
        return []
    if only_valid:
        cutoff = time.time() - KEEP_DAYS * 86400
        items = [i for i in items if (i.get("at") or 0) / 1000 >= cutoff]
    return items


def _trim():
    items = load(only_valid=False)[-MAX_LINES:]
    try:
        with open(FILE, "w", encoding="utf-8") as f:
            for i in items:
                f.write(json.dumps(i, ensure_ascii=False) + "\n")
    except Exception:
        pass


def for_prompt():
    items = load()
    if not items:
        return ""
    lines = [Tips.providers.short_notes_head.format(days=KEEP_DAYS)]
    for it in items:
        t = it.get("time") or ""
        cat = f"【{it['cat']}】" if it.get("cat") else ""
        lines.append(f"- [{t}] {cat}{it.get('text')}")
    return "\n".join(lines)


def days_left(item):
    at = (item.get("at") or 0) / 1000
    left = KEEP_DAYS - (time.time() - at) / 86400
    return max(0.0, left)


def due_too_far(text, days=KEEP_DAYS, today=None):
    """文字里明确提到/暗示的日期超过 days 天时，返回那个日期；否则 None。

    只做常见写法：12月23日 / 12-23 / 2026-12-23 / 下周三 / 8天后 / 下个月。
    认不出来的日期不拦（宁可放过，不误伤）。
    """
    s = str(text or "")
    today = today or datetime.date.today()
    found = []
    for m in re.finditer(r"(\d+)\s*天(?:后|以后|之后)", s):
        found.append(today + datetime.timedelta(days=int(m.group(1))))
    for m in re.finditer(r"(\d+)\s*周(?:后|以后|之后)", s):
        found.append(today + datetime.timedelta(weeks=int(m.group(1))))
    for m in re.finditer(
        r"(?:(\d{4})\s*[年./-])?\s*(\d{1,2})\s*[月./-]\s*(\d{1,2})\s*[日号]?", s
    ):
        y = int(m.group(1)) if m.group(1) else today.year
        try:
            d = datetime.date(y, int(m.group(2)), int(m.group(3)))
        except Exception:
            continue
        if not m.group(1) and d < today - datetime.timedelta(days=180):
            try:
                d = d.replace(year=d.year + 1)
            except Exception:
                pass
        found.append(d)
    wd_map = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6}
    monday = today - datetime.timedelta(days=today.weekday())
    for m in re.finditer(r"(下下|下|这|本)?\s*(?:周|星期)([一二三四五六日天])", s):
        prefix = m.group(1) or ""
        wd = wd_map.get(m.group(2))
        if wd is None:
            continue
        base = monday
        if prefix == "下":
            base = monday + datetime.timedelta(days=7)
        elif prefix == "下下":
            base = monday + datetime.timedelta(days=14)
        found.append(base + datetime.timedelta(days=wd))
    for m in re.finditer(r"下下(?:周|星期)", s):
        found.append(monday + datetime.timedelta(days=14))
    for m in re.finditer(r"下(?:周|星期)(?![一二三四五六日天])", s):
        found.append(monday + datetime.timedelta(days=7))
    if "下个月" in s or "下月" in s:
        ny = today.year + (1 if today.month == 12 else 0)
        nm = 1 if today.month == 12 else today.month + 1
        found.append(datetime.date(ny, nm, 1))
    if "月底" in s:
        nxt = datetime.date(today.year + (1 if today.month == 12 else 0), 1 if today.month == 12 else today.month + 1, 1)
        found.append(nxt - datetime.timedelta(days=1))
    future = [d for d in found if d > today]
    for d in future:
        if (d - today).days > days:
            return d
    return None
