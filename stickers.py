"""
stickers.py —— 表情包库（偷学 + 索引 + 发送）

目录结构：
  stickers/
    ├── index.json    索引：每条 {file, desc, use, at, from}
    └── <hash>.png    图片本体

她要能"看"这个库（system prompt 里列索引），也能自己写描述/用途
（回复里用 <sticker-note file="xxx">描述|用途</sticker-note>）。
"""

import hashlib
import json
import os
import random
import time

import requests

from config import BASE_DIR
from tips import Tips

STICKERS_DIR = os.path.join(BASE_DIR, "stickers")
INDEX_FILE = os.path.join(STICKERS_DIR, "index.json")
MAX_BYTES = 3 * 1024 * 1024


def ensure_dir():
    os.makedirs(STICKERS_DIR, exist_ok=True)


def _ensure_idx(idx):
    """给每张图分配稳定编号（按文件名排序，2026-11-21）。"""
    files = sorted(k for k in idx.keys())
    for i, f in enumerate(files, 1):
        idx[f]["idx"] = i
    return idx


def load_index():
    ensure_dir()
    try:
        with open(INDEX_FILE, "r", encoding="utf-8") as f:
            return _ensure_idx(json.load(f))
    except Exception:
        return {}


def save_index(idx):
    ensure_dir()
    with open(INDEX_FILE, "w", encoding="utf-8") as f:
        json.dump(idx, f, ensure_ascii=False, indent=1)


def _total_size():
    total = 0
    try:
        for f in os.listdir(STICKERS_DIR):
            p = os.path.join(STICKERS_DIR, f)
            if os.path.isfile(p) and f != "index.json":
                total += os.path.getsize(p)
    except Exception:
        pass
    return total


def _trim(max_mb):
    """超出总量上限时删最旧的（2026-11-08 主人要求防撑爆）。"""
    limit = int(max_mb or 0) * 1024 * 1024
    if limit <= 0 or _total_size() <= limit:
        return 0
    idx = load_index()
    items = sorted(idx.items(), key=lambda kv: kv[1].get("at") or 0)
    removed = 0
    while _total_size() > limit and items:
        fname, _meta = items.pop(0)
        try:
            os.unlink(os.path.join(STICKERS_DIR, fname))
        except Exception:
            pass
        idx.pop(fname, None)
        removed += 1
    if removed:
        save_index(idx)
        print(f"[sticker] 超总量上限，删了 {removed} 张最旧的")
    return removed


def _today_count():
    """今天已学了多少张（2026-11-08：配额 13/天）。"""
    idx = load_index()
    today = time.strftime("%Y-%m-%d")
    return sum(
        1 for v in idx.values()
        if time.strftime("%Y-%m-%d", time.localtime((v.get("at") or 0) / 1000)) == today
    )


def learn(url, from_name=""):
    """下载一张图存进库；描述/用途留空，等她以后自己写。"""
    ensure_dir()
    try:
        from config import STICKER_MAX_PER_DAY
        if STICKER_MAX_PER_DAY and _today_count() >= STICKER_MAX_PER_DAY:
            return None
    except Exception:
        pass
    try:
        r = requests.get(url, timeout=15)
        r.raise_for_status()
        data = r.content
        if not data or len(data) > MAX_BYTES:
            return None
        digest = hashlib.sha1(data).hexdigest()[:12]
        ext = ".gif" if data[:3] == b"GIF" else ".jpg" if data[:2] == b"\xff\xd8" else ".png"
        fname = f"{digest}{ext}"
        path = os.path.join(STICKERS_DIR, fname)
        if not os.path.exists(path):
            with open(path, "wb") as f:
                f.write(data)
        idx = load_index()
        if fname not in idx:
            idx[fname] = {
                "file": fname,
                "desc": "",
                "use": "",
                "at": int(time.time() * 1000),
                "from": from_name or "",
            }
            save_index(idx)
            # 总量上限（2026-11-08 防撑爆）
            try:
                from config import STICKERS_TOTAL_MAX_MB
                _trim(STICKERS_TOTAL_MAX_MB)
            except Exception:
                pass
        return path
    except Exception as e:
        print(f"[sticker] learn fail: {e}")
        return None


def describe(fname, desc="", use="", note=""):
    """她给某张图写描述/用途。"""
    idx = load_index()
    if fname not in idx:
        return False
    if desc:
        idx[fname]["desc"] = str(desc)[:60]
    if use:
        idx[fname]["use"] = str(use)[:60]
    if note:
        idx[fname]["note"] = str(note)[:100]
    save_index(idx)
    return True


def by_index(n):
    """按编号取一张（返回 (file, item) 或 (None, None)）。"""
    idx = load_index()
    try:
        n = int(n)
    except Exception:
        return None, None
    for f, m in idx.items():
        if int(m.get("idx") or 0) == n:
            return f, m
    return None, None


def find(query=""):
    """按描述/用途/文件名匹配；找不到随机一张。"""
    idx = load_index()
    if not idx:
        return None
    q = str(query or "").strip().lower()

    def score(item):
        text = (str(item.get("desc") or "") + " " + str(item.get("use") or "") + " " + str(item.get("file") or "")).lower()
        return q in text if q else True

    hits = [v for v in idx.values() if score(v)]
    if not hits:
        hits = list(idx.values())
    if not hits:
        return None
    pick = random.choice(hits)
    path = os.path.join(STICKERS_DIR, pick.get("file") or "")
    return path if os.path.exists(path) else None


def list_for_prompt(limit=20):
    """给上下文的表情包清单：最近的 limit 张（编号 + 描述 + 备注，2026-11-21）。"""
    idx = load_index()
    if not idx:
        return Tips.providers.stickers_empty
    all_rows = sorted(idx.values(), key=lambda m: int(m.get("idx") or 0))
    rows = all_rows[:limit]
    lines = [Tips.providers.stickers_head.format(count=len(rows))]
    for m in rows:
        desc = str(m.get("desc_auto") or m.get("desc") or "").strip() or Tips.providers.stickers_missing_desc
        note = str(m.get("note") or "").strip()
        lines.append(f"{m.get('idx')}. {desc}" + (f"｜我的备注：{note}" if note else "｜我的备注：无"))
    if len(idx) > len(rows):
        lines.append(Tips.providers.stickers_more.format(n=len(idx) - len(rows)))
    return "\n".join(lines)


def count():
    return len(load_index())
