"""
notes.py —— 她的私人记事本（2026-11-08 主人要求）

- 纯本地文件 notes.json，跟 QQ/腾讯完全无关（不发送、不上传、不交互）；
- 她觉得重要的事可以自己写进来（回复里用 <note>内容</note>）；
- 每轮 system prompt 带最近几条，让她记得自己写过什么。
"""

import json
import os
import time

from config import BASE_DIR
from tips import Tips

NOTES_FILE = os.path.join(BASE_DIR, "notes.json")
MAX_NOTES = 500


def load():
    try:
        with open(NOTES_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and isinstance(data.get("notes"), list):
            return data
    except Exception:
        pass
    return {"notes": []}


def save(data):
    try:
        with open(NOTES_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
    except Exception as e:
        print(f"[notes] save fail: {e}")


def _similar(a, b):
    """粗略判断两条笔记是否同义（2026-11-17 去重）。"""
    import re as _re

    ka = set(_re.findall(r"[\u4e00-\u9fa5A-Za-z0-9]{2,}", str(a)))
    kb = set(_re.findall(r"[\u4e00-\u9fa5A-Za-z0-9]{2,}", str(b)))
    if not ka or not kb:
        return False
    inter = len(ka & kb)
    return inter / max(1, min(len(ka), len(kb))) >= 0.55


def add(text, cat=""):
    t = str(text or "").strip()
    if not t:
        return None
    data = load()
    item = {"at": int(time.time() * 1000), "text": t[:500], "cat": str(cat or "")[:20]}
    data["notes"].append(item)
    if len(data["notes"]) > MAX_NOTES:
        data["notes"] = data["notes"][-MAX_NOTES:]
    save(data)
    return item


def recent(limit=20):
    return load().get("notes", [])[-limit:]


def search(keyword, limit=10):
    kw = str(keyword or "").strip()
    if not kw:
        return []
    out = []
    for n in reversed(load().get("notes", [])):
        if kw in str(n.get("text") or ""):
            out.append(n)
            if len(out) >= limit:
                break
    return list(reversed(out))


def for_prompt():
    """给 system prompt 的记事本内容（2026-11-18 主人：最新在前，旧的放后面并标明是她自己写的）。"""
    items = load().get("notes", [])
    if not items:
        return Tips.providers.notes_empty
    items = items[-40:][::-1]  # 倒序：最新的在最前

    # 主题去重：同一个主题最多展示 2 条（2026-12-03）
    # 否则她上下文里全是「水柱/样子/喊饿」，会照着自己模仿、反复写同样的东西
    def _theme(t):
        if "水柱" in t:
            return "水柱"
        if "蓝头发" in t or "三视图" in t or "立绘" in t or "圣诞装" in t:
            return "样子"
        if "喊饿" in t or "饿了" in t or "白饭" in t:
            return "喊饿"
        if "主人" in t and ("不叫" in t or "只叫" in t or "称呼" in t or ("洋洋" in t and "叫" in t)):
            return "称呼约定"
        return None

    picked = []
    seen = {}
    for n in items:
        th = _theme(str(n.get("text") or ""))
        if th:
            if seen.get(th, 0) >= 2:
                continue
            seen[th] = seen.get(th, 0) + 1
        picked.append(n)
    items = picked

    lines = []
    for idx, n in enumerate(items):
        t = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime((n.get("at") or 0) / 1000))
        cat = f"【{n['cat']}】" if n.get("cat") else ""
        lines.append(f"- [{t}] {cat}{n.get('text') or ''}")
    head = Tips.providers.notes_head
    return head + "\n" + "\n".join(lines)
