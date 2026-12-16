"""promises.py —— 她答应过别人的事（2026-12-15 主人建议：单独一本）"""

import json
import os
import time

from tips import Tips

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FILE = os.path.join(BASE_DIR, "promises.json")


def _load():
    try:
        with open(FILE, encoding="utf-8") as f:
            d = json.load(f)
    except Exception:
        return []
    if isinstance(d, dict):
        return d.get("promises") or []
    return d if isinstance(d, list) else []


def _save(items):
    try:
        with open(FILE, "w", encoding="utf-8") as f:
            json.dump(items, f, ensure_ascii=False, indent=1)
    except Exception:
        pass


def open_items():
    return [x for x in _load() if str(x.get("status") or "open") == "open"]


def add(who, text, due=""):
    who = str(who or "").strip()
    text = str(text or "").strip()
    if not who or not text:
        return None
    items = _load()
    for x in items:
        if str(x.get("status") or "open") == "open" and str(x.get("to") or "") == who and str(x.get("text") or "") == text:
            return x
    nid = max([int(x.get("id") or 0) for x in items] + [0]) + 1
    item = {
        "id": nid,
        "at": int(time.time() * 1000),
        "to": who,
        "text": text,
        "due": str(due or "").strip(),
        "status": "open",
    }
    items.append(item)
    _save(items)
    return item


def finish(pid):
    items = _load()
    for x in items:
        if str(x.get("id")) == str(pid) and str(x.get("status") or "open") == "open":
            x["status"] = "done"
            x["done_at"] = int(time.time() * 1000)
            _save(items)
            return x
    return None


def for_prompt(limit=30):
    items = open_items()
    if not items:
        return Tips.providers.promises_empty
    lines = []
    for x in items[-limit:]:
        line = f"- [id={x.get('id')}] 答应{x.get('to') or '?'}：{x.get('text')}"
        due = str(x.get("due") or "").strip()
        if due:
            line += f"（期限：{due}）"
        lines.append(line)
    return "\n".join(lines)
