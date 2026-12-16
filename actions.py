"""
actions.py —— 她的终端操作日志（2026-11-08 主人要求）

记录她在「卧室」里做的事：搜索、记事、翻记录、戳人、发消息、定闹钟……
最近 10 条会进 system prompt（带时间），更早的可以按关键词查。
"""

import json
import os
import time

from config import BASE_DIR
from tips import Tips

ACTIONS_FILE = os.path.join(BASE_DIR, "actions.jsonl")
MAX_RECENT = 10


def log_action(kind, detail):
    """记录一次操作（追加到 actions.jsonl）。"""
    item = {
        "at": int(time.time() * 1000),
        "kind": str(kind or ""),
        "detail": str(detail or "")[:300],
    }
    try:
        with open(ACTIONS_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(item, ensure_ascii=False) + "\n")
    except Exception as e:
        print(f"[actions] save fail: {e}")
    return item


def load_all():
    out = []
    try:
        with open(ACTIONS_FILE, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    out.append(json.loads(line))
                except Exception:
                    continue
    except FileNotFoundError:
        pass
    return out


def recent(limit=MAX_RECENT):
    return load_all()[-limit:]


def search(keyword, limit=20):
    kw = str(keyword or "").strip()
    if not kw:
        return recent(limit)
    out = []
    for a in reversed(load_all()):
        if kw in str(a.get("detail") or "") or kw in str(a.get("kind") or ""):
            out.append(a)
            if len(out) >= limit:
                break
    return list(reversed(out))


# 她的操作 → 「你…」（2026-12-03 主人：给她看的要明确是她自己做的）
# detail 里已经带动词的就留空，避免「你看了动态刷了 6 条」这种重复
YOU_VERBS = {
    "调用": "用了 ",
    "看动态": "",
    "点赞": "",
    "记事": "记了笔记：",
    "说说": "发了说说：",
    "群发言": "",
    "评论": "",
    "短期备忘": "记了短期备忘：",
    "作息": "定了作息：",
    "表情包备注": "给表情包写了备注：",
    "改QQ备注": "",
    "撤回": "",
    "找妈妈": "跟妈妈说了：",
    "看评论": "",
    "搜索": "搜了：",
    "定时": "定了个闹钟：",
}


def for_prompt(limit=MAX_RECENT):
    """给 system prompt 的最近操作（带时间）。

    2026-12-03 主人要求：最近的「作息」记录要单独带上（不受 limit 限制），
    并明确是**她自己**设的。
    """
    all_items = load_all()
    items = all_items[-limit:]
    # 最近的作息记录（不限条数，单独找）
    sleep_item = None
    for a in reversed(all_items):
        if str(a.get("kind")) == "作息":
            sleep_item = a
            break

    lines = []
    if sleep_item:
        t = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime((sleep_item.get("at") or 0) / 1000))
        _d = str(sleep_item.get("detail") or "")
        lines.append(f"- [{t}] 你{_d}{Tips.providers.actions_self_suffix}")

    for a in items:
        _kind = str(a.get("kind") or "")
        if _kind == "作息":
            continue
        t = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime((a.get("at") or 0) / 1000))
        _detail = str(a.get("detail") or "")
        _verb = YOU_VERBS.get(_kind)
        if _verb is not None:  # 空字符串也是有效映射（detail 已带动作）
            lines.append(f"- [{t}] 你{_verb}{_detail}")
        else:
            lines.append(f"- [{t}] 你做了「{_kind}」：{_detail}")

    if not lines:
        return Tips.providers.actions_empty
    return "\n".join(lines)
