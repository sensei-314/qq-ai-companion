"""feed_seen.py — 记住她看过/评论过/赞过的空间动态（2026-12-16 主人）

背景：小肥鱼在同一条动态下反复评论（洋洋 12-13 那条，actions 里能看到 5 次）。
这里只做「标记 + 明说」，不硬拦：
- read_feeds / 机会事件里展示过的动态 → 标【看过】
- 评论成功 → comment_count +1
- 点赞成功 → like_count +1
- 展示时把标记写进动态列表，让她自己看到「你看过/评论过 N 次，别再重复评论」。
"""

import json
import re
import time

import state

MAX_ITEMS = 300
KEY = "feed_seen"


def _trim(d):
    if len(d) <= MAX_ITEMS:
        return d
    def _last(it):
        return max(
            float(it.get("seen") or 0),
            float(it.get("commented") or 0),
            float(it.get("liked") or 0),
        )
    return dict(sorted(d.items(), key=lambda kv: _last(kv[1]))[-MAX_ITEMS:])


def _update(tid, fn):
    tid = str(tid or "").strip()
    if not tid:
        return
    def _f(st):
        d = st.get(KEY) or {}
        it = d.get(tid) or {}
        fn(it)
        d[tid] = it
        st[KEY] = _trim(d)
    state.update(_f)


def mark_seen_many(items):
    """items: [{'tid','uin','nick','text'}, ...]；一次写盘。"""
    rows = [x for x in (items or []) if str(x.get("tid") or "").strip()]
    if not rows:
        return
    now = time.time()
    def _f(st):
        d = st.get(KEY) or {}
        for x in rows:
            tid = str(x.get("tid") or "").strip()
            it = d.get(tid) or {}
            it["seen"] = now
            if x.get("uin"):
                it["uin"] = str(x.get("uin"))
            if x.get("nick"):
                it["nick"] = str(x.get("nick"))
            if x.get("text"):
                it["text"] = str(x.get("text"))[:200]
            d[tid] = it
        st[KEY] = _trim(d)
    state.update(_f)


def mark_seen(tid, uin="", nick="", text=""):
    mark_seen_many([{"tid": tid, "uin": uin, "nick": nick, "text": text}])


def mark_comment(tid, body="", uin="", nick="", post_text=""):
    def _f(it):
        now = time.time()
        it["seen"] = now
        it["commented"] = now
        it["comment_count"] = int(it.get("comment_count") or 0) + 1
        if body:
            it["last_comment"] = str(body)[:200]
        if uin:
            it["uin"] = str(uin)
        if nick:
            it["nick"] = str(nick)
        if post_text:
            it["text"] = str(post_text)[:200]
    _update(tid, _f)


def mark_like(tid, uin="", nick="", post_text=""):
    def _f(it):
        now = time.time()
        it["seen"] = now
        it["liked"] = now
        it["like_count"] = int(it.get("like_count") or 0) + 1
        if uin:
            it["uin"] = str(uin)
        if nick:
            it["nick"] = str(nick)
        if post_text:
            it["text"] = str(post_text)[:200]
    _update(tid, _f)


def status(tid):
    tid = str(tid or "").strip()
    if not tid:
        return {}
    st = state.load()
    it = dict((st.get(KEY) or {}).get(tid) or {})
    # 兼容旧状态：comment_times / liked 里已有记录
    ct = (st.get("comment_times") or {}).get(tid)
    if ct:
        it.setdefault("commented", float(ct))
        it["comment_count"] = max(int(it.get("comment_count") or 0), 1)
        it.setdefault("seen", float(ct))
    lt = (st.get("liked") or {}).get(tid)
    if lt:
        it.setdefault("liked", float(lt))
        it["like_count"] = max(int(it.get("like_count") or 0), 1)
        it.setdefault("seen", float(lt))
    return it


def label(tid):
    it = status(tid)
    if not it:
        return ""
    parts = ["你看过了"]
    cc = int(it.get("comment_count") or 0)
    if cc:
        parts.append(f"评论过 {cc} 次，别再重复评论")
    lc = int(it.get("like_count") or 0)
    if lc:
        parts.append(f"赞过 {lc} 次，别再反复点")
    return "【" + "；".join(parts) + "】"


def migrate_actions(path):
    """把历史 actions 里的评论次数、state 里的评论/点赞记录补进 feed_seen。

    幂等：计数取 max。只跑一次用于旧数据。
    """
    comments = {}
    try:
        with open(path, encoding="utf-8") as f:
            for ln in f:
                try:
                    d = json.loads(ln)
                except Exception:
                    continue
                if d.get("kind") != "评论":
                    continue
                m = re.match(r"动态\s+([0-9a-fA-F]+)[：:](.*)", str(d.get("detail") or ""))
                if not m:
                    continue
                tid = m.group(1)
                body = m.group(2).strip()
                at = float(d.get("at") or 0) / 1000
                c = comments.setdefault(tid, {"count": 0, "last": 0.0, "last_text": ""})
                c["count"] += 1
                if at >= c["last"]:
                    c["last"] = at
                    c["last_text"] = body[:200]
    except FileNotFoundError:
        pass

    def _f(st):
        d = st.get(KEY) or {}
        for tid, c in comments.items():
            it = d.get(tid) or {}
            it["comment_count"] = max(int(it.get("comment_count") or 0), c["count"])
            it["commented"] = max(float(it.get("commented") or 0), c["last"])
            it["seen"] = max(float(it.get("seen") or 0), c["last"])
            if c["last_text"]:
                it["last_comment"] = c["last_text"]
            d[tid] = it
        for tid, ts in (st.get("comment_times") or {}).items():
            it = d.get(str(tid)) or {}
            it["comment_count"] = max(int(it.get("comment_count") or 0), 1)
            it["commented"] = max(float(it.get("commented") or 0), float(ts or 0))
            it["seen"] = max(float(it.get("seen") or 0), float(ts or 0))
            d[str(tid)] = it
        for tid, ts in (st.get("liked") or {}).items():
            it = d.get(str(tid)) or {}
            it["like_count"] = max(int(it.get("like_count") or 0), 1)
            it["liked"] = max(float(it.get("liked") or 0), float(ts or 0))
            it["seen"] = max(float(it.get("seen") or 0), float(ts or 0))
            d[str(tid)] = it
        st[KEY] = _trim(d)
    state.update(_f)
    return comments
