"""qposts.py —— 她最近发过的 QQ 空间说说（2026-12-15）

目的：发新说说前能看到自己最近说过什么，别连着重复同一个话题。
"""

import json
import os
import time

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FILE = os.path.join(BASE_DIR, "qzone_posts.json")


def _load():
    try:
        with open(FILE, encoding="utf-8") as f:
            d = json.load(f)
    except Exception:
        return []
    return d if isinstance(d, list) else (d.get("posts") or [])


def _save(items):
    try:
        with open(FILE, "w", encoding="utf-8") as f:
            json.dump(items[-60:], f, ensure_ascii=False, indent=1)
    except Exception:
        pass


def add(text, at=None):
    t = str(text or "").strip()
    if not t:
        return None
    items = _load()
    item = {"at": int(at or time.time() * 1000), "text": t[:500]}
    items.append(item)
    _save(items)
    return item


def recent(n=8):
    return _load()[-int(n):]


def for_prompt(n=8):
    items = recent(n)
    if not items:
        return ""
    lines = []
    for x in items:
        ts = time.strftime("%m-%d %H:%M", time.localtime((x.get("at") or 0) / 1000))
        lines.append(f"- [{ts}] {str(x.get('text') or '')[:120]}")
    return "\n".join(lines)
