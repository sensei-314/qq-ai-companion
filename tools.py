"""
tools.py —— 她的工具定义与执行（2026-11-13 function calling 大改）

模型通过 tool_calls 调用这些工具，代码执行后把结果回灌。
不再依赖 <note>/<search> 这类文本标签。
"""

import json
import os
import re
import time

import actions
import aliveness
import config
import feed_seen
import memory
import memories
import mom_chat
import short_notes
import state

# 动态缓存：tid -> {uin, abstime, nickname}（2026-11-21 点赞要 target_uin+abstime）
FEED_CACHE = {}


def _feed_image_urls(f):
    """把一条说说里的配图 URL 抠出来（2026-12-15）。"""
    out = []
    for it in f.get("images") or []:
        if isinstance(it, str):
            if it.startswith("http"):
                out.append(it)
        elif isinstance(it, dict):
            u = it.get("url") or it.get("imgurl") or it.get("bigurl") or it.get("smallurl") or ""
            if isinstance(u, str) and u:
                out.append(u)
    return out
import notes
import promises
import qposts
import search
import stickers
from tips import Tips

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "write_note",
            "description": (
                Tips.tools.write_note
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "content": {"type": "string", "description": "要记的内容"},
                    "category": {"type": "string", "description": "分类，如 心情/偏好/主人"},
                },
                "required": ["content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_short_note",
            "description": (
                Tips.tools.write_short_note
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "content": {"type": "string", "description": "要记的承诺/约定/待办"},
                    "category": {"type": "string", "description": "分类，可省略"},
                },
                "required": ["content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_promise",
            "description": (
                Tips.tools.write_promise
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "who": {"type": "string", "description": "答应了谁（名字或 QQ）"},
                    "text": {"type": "string", "description": "答应了什么事"},
                    "due": {"type": "string", "description": "期限（可选，如 2026-12-25）"},
                },
                "required": ["who", "text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "finish_promise",
            "description": Tips.tools.finish_promise,
            "parameters": {
                "type": "object",
                "properties": {"id": {"type": "string", "description": "答应事项的 id"}},
                "required": ["id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_news",
            "description": (
                Tips.tools.read_news
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_web",
            "description": Tips.tools.search_web,
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string", "description": "搜索关键词"}},
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "send_message",
            "description": (
                Tips.tools.send_message
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "qq": {"type": "string", "description": "对方的 QQ 号"},
                    "content": {"type": "string", "description": "要发的话"},
                },
                "required": ["qq", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "poke",
            "description": Tips.tools.poke,
            "parameters": {
                "type": "object",
                "properties": {"qq": {"type": "string", "description": "对方的 QQ 号"}},
                "required": ["qq"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_timer",
            "description": Tips.tools.set_timer,
            "parameters": {
                "type": "object",
                "properties": {
                    "minutes": {"type": "number", "description": "多少分钟后"},
                    "note": {"type": "string", "description": "到点要做的事"},
                },
                "required": ["minutes", "note"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "recall_msg",
            "description": Tips.tools.recall_msg,
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_history",
            "description": (
                Tips.tools.search_history
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "target": {"type": "string", "description": "人名 / 备注 / QQ 号 / 群号"},
                    "keyword": {"type": "string", "description": "关键词"},
                    "time": {"type": "string", "description": "时间点，如 2026-12-14 18:35（到分钟）"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_actions",
            "description": Tips.tools.search_actions,
            "parameters": {
                "type": "object",
                "properties": {"keyword": {"type": "string", "description": "关键词"}},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "like_feed",
            "description": (
                Tips.tools.like_feed
            ),
            "parameters": {
                "type": "object",
                "properties": {"tid": {"type": "string", "description": "动态的 tid"}},
                "required": ["tid"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_remark",
            "description": (
                Tips.tools.set_remark
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "qq": {"type": "string", "description": "对方的 QQ 号"},
                    "remark": {"type": "string", "description": "要加的备注（可多个，用、隔开）"},
                    "remove": {"type": "string", "description": "要删掉的备注（可选）"},
                    "clear": {"type": "boolean", "description": "true = 清空所有备注（可选）"},
                },
                "required": ["qq"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_qq_remark",
            "description": Tips.tools.set_qq_remark,
            "parameters": {
                "type": "object",
                "properties": {
                    "qq": {"type": "string", "description": "对方的 QQ 号"},
                    "remark": {"type": "string", "description": "新的 QQ 备注；空字符串表示清掉"},
                },
                "required": ["qq", "remark"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "send_group",
            "description": Tips.tools.send_group,
            "parameters": {
                "type": "object",
                "properties": {
                    "group_id": {"type": "string", "description": "群号"},
                    "content": {"type": "string", "description": "要说的话"},
                },
                "required": ["group_id", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_guilds",
            "description": Tips.tools.read_guilds,
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_feeds",
            "description": (
                Tips.tools.read_feeds
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "profile_like",
            "description": Tips.tools.profile_like,
            "parameters": {
                "type": "object",
                "properties": {"qq": {"type": "string", "description": "对方的 QQ 号"}},
                "required": ["qq"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_comments",
            "description": Tips.tools.read_comments,
            "parameters": {
                "type": "object",
                "properties": {"tid": {"type": "string", "description": "动态的 tid"}},
                "required": ["tid"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "comment_feed",
            "description": (
                Tips.tools.comment_feed
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "tid": {"type": "string", "description": "动态的 tid"},
                    "content": {"type": "string", "description": "评论内容"},
                    "parent_comment_id": {
                        "type": "string",
                        "description": "回复某条评论时填那条评论的 comment_id（可选）",
                    },
                },
                "required": ["tid", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "post_qzone",
            "description": (
                Tips.tools.post_qzone
            ),
            "parameters": {
                "type": "object",
                "properties": {"content": {"type": "string", "description": "说说内容，一两句"}},
                "required": ["content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_sleep",
            "description": (
                Tips.tools.set_sleep
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "sleep": {"type": "boolean", "description": "false = 不睡/起床"},
                    "duration_min": {"type": "integer", "description": "睡多少分钟（午觉/补觉，1-1440）"},
                    "sleep_at": {"type": "string", "description": "几点开始睡（HH:MM），可与 wake_at 搭配"},
                    "wake_at": {"type": "string", "description": "几点醒（HH:MM）"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "talk_to_mom",
            "description": (
                Tips.tools.talk_to_mom
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "content": {"type": "string", "description": "想对妈妈说的话，一两句"},
                },
                "required": ["content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "note_sticker",
            "description": (
                Tips.tools.note_sticker
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "index": {"type": "integer", "description": "表情包编号"},
                    "note": {"type": "string", "description": "你的备注，一句话"},
                },
                "required": ["index", "note"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_stickers",
            "description": Tips.tools.list_stickers,
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "send_sticker",
            "description": Tips.tools.send_sticker,
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string", "description": "描述或用途关键词"}},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "skip_reply",
            "description": Tips.tools.skip_reply,
            "parameters": {"type": "object", "properties": {}},
        },
    },
]



# 群聊场景只给这些（2026-11-21 成本控制：群聊高频，工具全量太贵）
GROUP_TOOL_NAMES = {
    "send_group",
    "skip_reply",
    "search_history",
    "list_stickers",
    "send_sticker",
    "read_feeds",
    "write_note",
    "talk_to_mom",
    "note_sticker",
}
TOOLS_GROUP = [t for t in TOOLS if t["function"]["name"] in GROUP_TOOL_NAMES]


def like_failed_recently(tid, hours=24):
    """这条之前点失败过（接口拿不到详情），24h 内别再试。"""
    d = state.get("like_failed") or {}
    return time.time() - float(d.get(str(tid)) or 0) < hours * 3600


def like_mark_failed(tid):
    def _f(st):
        d = st.get("like_failed") or {}
        d[str(tid)] = time.time()
        if len(d) > 200:
            d = dict(sorted(d.items(), key=lambda kv: kv[1])[-200:])
        st["like_failed"] = d

    state.update(_f)


def like_allowed(tid, hours=24):
    """同一条动态 N 小时内只赞一次（2026-11-21）。"""
    d = state.get("liked") or {}
    last = float(d.get(str(tid)) or 0)
    return time.time() - last > hours * 3600


def like_record(tid):
    def _f(st):
        d = st.get("liked") or {}
        d[str(tid)] = time.time()
        # 只留最近 200 条
        if len(d) > 200:
            items = sorted(d.items(), key=lambda kv: kv[1])[-200:]
            d = dict(items)
        st["liked"] = d

    state.update(_f)


def _sleep_window_ok(sleep_at, wake_at):
    """作息窗口：最早 23:50 睡，最晚 07:00 醒（2026-11-29 主人）。

    返回 (ok, 原因)
    """
    import re as _re

    def mins(t):
        m = _re.fullmatch(r"(\d{1,2}):(\d{2})", str(t or "").strip())
        if not m:
            return None
        h, mi = int(m.group(1)), int(m.group(2))
        if not (0 <= h <= 23 and 0 <= mi <= 59):
            return None
        return h * 60 + mi

    sm = mins(sleep_at)
    wm = mins(wake_at)
    if sm is None:
        return False, "睡觉时间格式不对（要 HH:MM）"
    if wm is None:
        return False, "起床时间格式不对（要 HH:MM）"
    # 睡觉：23:50 之后（含）或 00:00-07:00 之间
    if not (sm >= 23 * 60 + 50 or sm <= 7 * 60):
        return False, "别睡太早，最早 23:50"
    # 起床：不能晚于 07:00
    if wm > 7 * 60:
        return False, "最晚 07:00 起"
    return True, ""


def _text_similar(a, b):
    """粗略判断两句话是否重复（2026-11-21）。"""
    ka = set(re.findall(r"[\u4e00-\u9fa5A-Za-z0-9]{2,}", str(a)))
    kb = set(re.findall(r"[\u4e00-\u9fa5A-Za-z0-9]{2,}", str(b)))
    if not ka or not kb:
        return False
    return len(ka & kb) / max(1, min(len(ka), len(kb))) >= 0.6


def _said_in_group(gid, limit=15):
    """她在这个群最近说过的话（从 people 群文件读，不依赖 state）。"""
    try:
        _p, j = memory.find_person(str(gid))
    except Exception:
        return []
    out = []
    for m in (j or {}).get("messages") or []:
        if m.get("role") == "assistant":
            t = str(m.get("text") or "").strip()
            if t:
                out.append(t)
    return out[-limit:]


def _ts(ms):
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime((int(ms or 0)) / 1000))


def _parse_time_minute(s):
    """解析时间点（到分钟即可，秒可有可无）；返回毫秒时间戳或 None。"""
    import datetime as _dt

    t = str(s or "").strip().replace("/", "-")
    m = re.fullmatch(
        r"(\d{4})-(\d{1,2})-(\d{1,2})(?:[ T](\d{1,2}):(\d{2})(?::(\d{2}))?)?", t
    )
    if not m:
        return None
    try:
        args = [int(m.group(1)), int(m.group(2)), int(m.group(3))]
        if m.group(4):
            args += [int(m.group(4)), int(m.group(5))]
            if m.group(6):
                args.append(int(m.group(6)))
        return int(_dt.datetime(*args).timestamp() * 1000)
    except Exception:
        return None


def _list_history_targets(prefix=""):
    rows = []
    for _p, _j in memory.iter_people():
        _n = len(_j.get("messages") or [])
        _nm = str(_j.get("name") or "")
        _qq = str(_j.get("qq") or "")
        if not _n or _nm in ("我的电脑", "我的手机", "我的Pad", "我的pad"):
            continue
        kind = "群" if memories.is_group(_qq) else "QQ"
        rows.append((_n, f"- {_nm}（{kind} {_qq}）：{_n} 条"))
    rows.sort(reverse=True)
    if not rows:
        return "现在还没有可以翻的记录"
    return (prefix + "\n" if prefix else "") + "\n".join(x[1] for x in rows[:15])


def _search_sessions_for_target(qq, keyword=""):
    """在某个人的会话里按关键词找命中轮；keyword 空则取最近 2 轮。"""
    _p, j = memory.find_person(qq)
    if not j:
        return "", [], {}
    sess = memories.sessions(qq, j.get("messages") or [])
    kw = str(keyword or "").strip()
    if kw:
        hits = [s for s in sess if any(kw in str(m.get("text") or "") for m in s)]
    else:
        hits = sess[-2:]
    return str(j.get("name") or qq), hits, memories.summaries_map(qq)


def _render_search_block(qq, name, sess_list, smap):
    group = memories.is_group(qq)
    lines = [f"【{name}（{'群' if group else 'QQ'} {qq}）】"]
    for s in sess_list:
        st = int(s[0].get("at") or 0)
        en = int(s[-1].get("at") or 0)
        lines.append(f"── 一轮会话（{_ts(st)} — {_ts(en)}）")
        sm = (smap.get(st) or {}).get("summary") or ""
        lines.append("概括：" + (sm or "（这一轮还没压缩）"))
        for m in s:
            who = "我" if m.get("role") == "assistant" else ("群友" if group else "对方")
            txt = str(m.get("text") or "")
            if len(txt) > 300:
                txt = txt[:300] + "…"
            lines.append(f"- [{_ts(m.get('at') or 0)}] {who}：{txt}")
    return "\n".join(lines)


def execute_tool(name, args, ctx):
    """执行一个工具调用。ctx: {bot, conv, user_id, can_send}"""
    # 统一记录：她做过的每个操作都留痕（2026-11-21）
    try:
        _brief = str(args.get("content") or args.get("text") or args.get("query") or args.get("tid") or "")[:40]
        actions.log_action("调用", f"{name}" + (f"：{_brief}" if _brief else ""))
    except Exception:
        pass
    bot = ctx.get("bot")
    conv = ctx.get("conv") or {}
    user_id = str(ctx.get("user_id") or "")
    can_send = ctx.get("can_send") or (lambda: True)
    try:
        if name == "write_note":
            body = str(args.get("content") or "").strip()
            if not body:
                return "内容为空，没记"
            try:
                for _n in (notes.load().get("notes") or [])[-80:]:
                    if notes._similar(body, str(_n.get("text") or "")):
                        return "记事本里已经有一条差不多的了，别重复写"
            except Exception:
                pass
            notes.add(body, str(args.get("category") or "").strip())
            ctx["_notes_changed"] = True
            actions.log_action("记事", body[:80])
            return "已写进记事本"
        if name == "write_short_note":
            body = str(args.get("content") or "").strip()
            if not body:
                return "内容为空，没记"
            far = None
            try:
                far = short_notes.due_too_far(body)
            except Exception:
                pass
            if far:
                return (
                    f"这条写的是 {far.month}月{far.day}日，离现在超过 {short_notes.KEEP_DAYS} 天，"
                    "短期备忘会在那之前过期。请改用 write_note（长期记住），"
                    "要提醒/答应的事用 write_promise（写清 due）。"
                )
            try:
                for _n in short_notes.load():
                    if notes._similar(body, str(_n.get("text") or "")):
                        return "短期备忘里已经有一条差不多的了，别重复写"
            except Exception:
                pass
            item = short_notes.add(body, str(args.get("category") or "").strip())
            if not item:
                return "没写进去（文件读写失败）"
            actions.log_action("短期备忘", body[:60])
            return "记进短期备忘了（5 天后自动消失）"
        if name == "write_promise":
            who = str(args.get("who") or "").strip()
            body = str(args.get("text") or "").strip()
            due = str(args.get("due") or "").strip()
            if not who or not body:
                return "要写清答应了谁、答应了什么"
            item = promises.add(who, body, due)
            if not item:
                return "没写进去（文件读写失败）"
            ctx["_notes_changed"] = True
            actions.log_action(
                "答应别人", f"答应{who}：{body[:60]}" + (f"（{due} 前）" if due else "")
            )
            return f"记进「答应别人的事」了（id={item.get('id')}）"
        if name == "finish_promise":
            pid = args.get("id")
            item = promises.finish(pid)
            if not item:
                return f"没有 id={pid} 的答应事项"
            ctx["_notes_changed"] = True
            actions.log_action("做到答应的事", f"id={pid}：{str(item.get('text') or '')[:60]}")
            return f"已标记做完：{item.get('text')}"
        if name == "read_news":
            import news as _news

            item, remaining = _news.next_unread()
            if not item:
                return "今天的新闻看完了（或者今天还没抓到新闻）"
            t = str(item.get("title") or "")
            sm = str(item.get("summary") or "").strip()
            idx = item.get("id")
            msg = f"【新闻 {idx}/10】{t}"
            if sm:
                msg += f"\n{sm}"
            msg += f"\n\n今天还有 {remaining} 条没看。"
            actions.log_action("看新闻", f"{idx}. {t}｜{sm[:100]}" if sm else f"{idx}. {t}")
            return msg
        if name == "search_web":
            q = str(args.get("query") or "").strip()
            if not q:
                return "没给关键词"
            r = search.search_web(q)
            actions.log_action("搜索", f"搜了「{q}」")
            return r[:4000]
        if name == "send_message":
            qq = str(args.get("qq") or "")
            body = str(args.get("content") or "").strip()
            if not re.fullmatch(r"\d{5,12}", qq) or not body:
                return "参数错误：需要 qq 和 content"
            if not can_send():
                return "发送太频繁，先不发"
            # 同一人 24h 内主动最多 3 次（2026-11-14）
            check = ctx.get("proactive_ok")
            if check and not check(qq):
                return "今天找这个人已经够多了，先别找了"
            bot.send_private(qq, body)
            memory.append(qq, "assistant", body)
            rec = ctx.get("proactive_record")
            if rec:
                rec(qq)
            actions.log_action("找人", f"发给 {qq}：{body[:50]}")
            return f"已发给 QQ {qq}"
        if name == "poke":
            qq = str(args.get("qq") or "")
            if not re.fullmatch(r"\d{5,12}", qq):
                return "参数错误：需要 qq"
            bot.send_poke(qq)
            actions.log_action("戳人", f"戳了 QQ {qq}")
            return f"戳了 QQ {qq}"
        if name == "set_timer":
            try:
                minutes = float(args.get("minutes") or 0)
            except Exception:
                minutes = 0
            note = str(args.get("note") or "").strip()
            if minutes <= 0 or not note:
                return "参数错误：需要 minutes 和 note"
            if minutes > 1440:
                minutes = 1440
            ctx.get("schedule_reminder")(minutes, note)
            return f"定了 {minutes:g} 分钟后的闹钟"
        if name == "recall_msg":
            mids = list(ctx.get("last_sent") or [])
            if not mids:
                return "没有可撤回的消息"
            bot.delete_msg(mids[-1])
            actions.log_action("撤回", f"撤回了 {mids[-1]}")
            return "撤回成功"
        if name == "search_history":
            kw = str(args.get("keyword") or "").strip()
            tgt = str(args.get("target") or args.get("name") or args.get("qq") or "").strip()
            tm = str(args.get("time") or "").strip()

            # ---------- 方法 2：按时间点（到分钟） ----------
            if tm:
                ts_ms = _parse_time_minute(tm)
                if ts_ms is None:
                    return "时间格式不对，例：2026-12-14 18:35（到分钟就行）"
                lo = ts_ms - 60 * 1000
                hi = ts_ms + 60 * 1000
                target_qq = memories.resolve_target(tgt) if tgt else ""
                if target_qq:
                    qq_list = [target_qq]
                else:
                    qq_list = []
                    for _p, _j in memory.iter_people():
                        q = str(_j.get("qq") or "")
                        if re.fullmatch(r"\d{5,12}", q):
                            qq_list.append(q)
                hits = []
                for q in qq_list:
                    _p, _j = memory.find_person(q)
                    if not _j:
                        continue
                    for s in memories.sessions(q, _j.get("messages") or []):
                        st = int(s[0].get("at") or 0)
                        en = int(s[-1].get("at") or 0)
                        if st <= hi and en >= lo:
                            hits.append((q, _j.get("name") or q, s))
                if not hits:
                    return "这个时间点附近没找到会话记录"
                hits.sort(key=lambda x: int(x[2][0].get("at") or 0))
                blocks = []
                for q, nm, s in hits[:3]:
                    blocks.append(_render_search_block(q, nm, [s], memories.summaries_map(q)))
                extra = "（同一时间有更多会话，只列了前 3 个）" if len(hits) > 3 else ""
                return "这是你才找的聊天记录：\n\n" + "\n\n".join(blocks) + (("\n\n" + extra) if extra else "")

            # ---------- 方法 1：target + keyword ----------
            if tgt:
                target_qq = memories.resolve_target(tgt)
                if not target_qq:
                    return _list_history_targets(f"没找到「{tgt}」。能翻的有：")
                nm, sess_list, smap = _search_sessions_for_target(target_qq, kw)
                if not sess_list:
                    return f"和「{nm}」的记录里没找到「{kw}」"
                blocks = [_render_search_block(target_qq, nm, sess_list[-3:], smap)]
                return "这是你才找的聊天记录：\n\n" + "\n\n".join(blocks)

            # ---------- 兼容旧用法：只填 keyword ----------
            if not kw:
                return _list_history_targets("可以翻这些（把名字/号码当 target 再查，或直接填 time）：")
            target_qq = memories.resolve_target(kw)
            if target_qq:
                nm, sess_list, smap = _search_sessions_for_target(target_qq, "")
                if not sess_list:
                    return f"和「{nm}」还没有聊天记录"
                blocks = [_render_search_block(target_qq, nm, sess_list[-2:], smap)]
                return "这是你才找的聊天记录：\n\n" + "\n\n".join(blocks)
            cur = str(ctx.get("user_id") or "")
            if not cur:
                return "要查谁？填 target（人名/QQ/群号）+ keyword，或者填 time（如 2026-12-14 18:35）"
            nm, sess_list, smap = _search_sessions_for_target(cur, kw)
            if not sess_list:
                return f"没找到和「{kw}」有关的记录"
            blocks = [_render_search_block(cur, nm, sess_list[-3:], smap)]
            return "这是你才找的聊天记录：\n\n" + "\n\n".join(blocks)
        if name == "search_actions":
            kw = str(args.get("keyword") or "").strip()
            hits = actions.search(kw)
            if not hits:
                return "没有相关操作记录"
            lines = []
            for a in hits:
                ts = time.strftime("%m-%d %H:%M", time.localtime((a.get("at") or 0) / 1000))
                lines.append(f"- [{ts}] {a.get('kind')}：{a.get('detail')}")
            return "\n".join(lines)
        if name == "like_feed":
            tid = str(args.get("tid") or "")
            if not tid:
                return "缺 tid"
            # 短 key 不是真 tid，点了也是假成功（2026-11-21）
            if len(tid) < 20 or not re.fullmatch(r"[0-9a-fA-F]+", tid):
                return "这条动态的赞点不了（接口只认 tid，这个只是列表标识），只能看看"
            # 2026-12-15 主人：不再硬拦截「已经赞过」「之前失败过」——靠说理，别一直刷
            _c = FEED_CACHE.get(tid) or {}
            # 缓存没有（比如重启过）→ 自动拉一次 feed 找这条的 uin/时间（2026-11-21）
            if not _c.get("uin") or not _c.get("abstime"):
                try:
                    _fs = (bot.get_qzone_feeds(20) or {}).get("feeds") or []
                    for _f in _fs:
                        if str(_f.get("tid") or "") == tid:
                            _c = {
                                "uin": str(_f.get("uin") or ""),
                                "abstime": int(_f.get("time") or 0),
                            }
                            FEED_CACHE[tid] = _c
                            break
                except Exception:
                    _c = {}
            if not _c.get("uin") or not _c.get("abstime"):
                like_mark_failed(tid)
                actions.log_action("点赞失败", f"{tid}（拿不到详情）")
                return "这条动态的详情拿不到（可能已经删了，或者不在你的动态列表里），点不了赞，别再试了"
            rr = bot.like_qzone(tid, _c.get("uin", ""), _c.get("abstime", 0))
            if (rr or {}).get("status") != "ok":
                return f"点赞失败：{(rr or {}).get('wording') or ''}"
            like_record(tid)
            try:
                feed_seen.mark_like(
                    tid,
                    uin=str(_c.get("uin") or ""),
                    nick=str(_c.get("nickname") or ""),
                )
            except Exception:
                pass
            # 找一下这条动态是谁发的、说了啥（2026-11-15）
            who, what = "?", ""
            try:
                feeds = (bot.get_qzone_feeds(20) or {}).get("feeds") or []
                hit = next(
                    (f for f in feeds if str(f.get("tid") or "") == tid or str(f.get("key") or "") == tid),
                    None,
                )
                if hit:
                    who = f"{hit.get('nickname') or hit.get('uin')}({hit.get('uin')})"
                    what = re.sub(r"<[^>]+>", " ", str(hit.get("html") or ""))
                    what = re.sub(r"\s+", " ", what).strip()[:50]
            except Exception:
                pass
            if who != "?":
                actions.log_action("点赞", f"给 {who} 的动态点了赞：{what}")
                return f"赞了 {who} 的动态：{what or '(没文字)'}"
            actions.log_action("点赞", f"给动态 {tid} 点了赞")
            return f"赞了 {tid}"
        if name == "set_remark":
            qq = str(args.get("qq") or "")
            remark = str(args.get("remark") or "").strip()
            remove = str(args.get("remove") or "").strip()
            clear = bool(args.get("clear"))
            if not re.fullmatch(r"\d{5,12}", qq):
                return "参数错误：需要 qq"
            p_, j_ = memory.find_person(qq)
            if not p_:
                return f"没有 QQ {qq} 的记录"
            cur = memory.remarks_of(j_)
            if not remark and not remove and not clear:
                return f"QQ {qq} 现在的备注：{'、'.join(cur) or 'none'}"
            if clear:
                cur = []
            if remove:
                rms = [s.strip() for s in re.split(r"[、,，]", remove) if s.strip()]
                cur = [x for x in cur if x not in rms]
            if remark:
                for rm in re.split(r"[、,，]", remark):
                    rm = rm.strip()
                    if rm and rm not in cur:
                        cur.append(rm)
            memory.set_remarks(j_, cur)
            try:
                with open(p_, "w", encoding="utf-8") as f:
                    json.dump(j_, f, ensure_ascii=False, indent=1)
            except Exception as e:
                return f"保存失败：{e}"
            actions.log_action("改备注", f"给 {qq} 的备注：{'、'.join(cur) or 'none'}")
            return f"改好了：{'、'.join(cur) or 'none'}"
        if name == "send_group":
            gid = str(args.get("group_id") or "")
            body = str(args.get("content") or "").strip()
            if not re.fullmatch(r"\d{5,12}", gid) or not body:
                return "参数错误：需要 group_id 和 content"
            if not ctx.get("group_speak_ok", lambda g, c: True)(gid, body):
                return "这句话你在群里说过了，别重复"
            # 硬去重：和她在该群最近 15 条发言太像 → 拒绝（2026-11-21）
            for _old in _said_in_group(gid):
                if _text_similar(_old, body):
                    return "这句话你在这个群说过（或太像了），换一句吧"
            bot.send_group(gid, body)
            rec = ctx.get("group_record")
            if rec:
                rec(gid)
            memory.append(gid, "assistant", body)
            actions.log_action("群发言", f"在群 {gid} 说：{body[:40]}")
            return f"在群 {gid} 说了"
        if name == "set_qq_remark":
            qq = str(args.get("qq") or "")
            remark = str(args.get("remark") or "").strip()
            if not re.fullmatch(r"\d{5,12}", qq):
                return "参数错误：需要 qq"
            r = bot.set_friend_remark(qq, remark)
            # 兼容不同返回（dict / 其他），别让非 dict 把工具打崩（2026-11-22）
            if isinstance(r, dict):
                if r.get("status") not in (None, "ok"):
                    return f"改失败了：{r.get('wording') or r}"
            elif r is None:
                return "改失败了：接口没有返回"
            p_, j_ = memory.find_person(qq)
            if p_:
                j_["qqRemark"] = remark
                try:
                    with open(p_, "w", encoding="utf-8") as f:
                        json.dump(j_, f, ensure_ascii=False, indent=1)
                except Exception:
                    pass
            actions.log_action("改QQ备注", f"把 {qq} 的备注改成「{remark or '清空'}」")
            return f"QQ 备注改好了：{remark or '已清空'}"
        if name == "read_guilds":
            guilds = bot.get_guild_list()
            if not guilds:
                return "（还没加入任何频道）"
            lines = [f"- {g.get('guild_name') or '频道'}（guild_id={g.get('guild_id')}）" for g in guilds]
            actions.log_action("看频道", f"查了 {len(guilds)} 个频道")
            return "\n".join(lines)
        if name == "read_feeds":
            data = bot.get_qzone_feeds(15)
            feeds = data.get("feeds") or []
            blocks = []
            _feed_imgs = []
            _mark_seen = []
            for f in feeds:
                uin = str(f.get("uin") or "")
                # 广告直接跳过（2026-11-22）
                if uin == "0" or not uin:
                    continue
                nick = str(f.get("nickname") or uin)
                tid = str(f.get("tid") or "")
                like = f.get("like_count")
                html = str(f.get("html") or "")

                # 正文：有 tid 用 detail 的 content（干净），否则清理 html
                content = ""
                comments = []
                if tid:
                    FEED_CACHE[tid] = {
                        "uin": uin,
                        "abstime": int(f.get("time") or 0),
                        "nickname": nick,
                    }
                    _seen_label = feed_seen.label(tid)
                    try:
                        det = bot.qzone_detail(tid) or {}
                        content = str(det.get("content") or "").strip()
                        comments = det.get("comments") or []
                    except Exception:
                        content = ""
                else:
                    _seen_label = ""

                # 从 html 里抠「谁赞了」
                like_names = ""
                m = re.search(r"\+\s*\d+\s*([^+]{2,120}?)\s*等?\s*(\d+)?\s*人觉得很赞", html)
                if m:
                    like_names = re.sub(r"\s+", " ", m.group(1)).strip(" 、,，")

                if not content:
                    txt = re.sub(r"<[^>]+>", " ", html)
                    txt = txt.replace("&nbsp;", " ").replace("&amp;", "&")
                    txt = re.sub(r"\s+", " ", txt).strip()
                    # 去掉开头「昵称 (昨天 )?时间」
                    txt = re.sub(
                        r"^" + re.escape(nick) + r"\s*(昨天\s*)?\d{1,2}:\d{2}\s*", "", txt
                    )
                    # 正文在「+1 …觉得很赞」或「评论」之前 —— 直接截断
                    cut = re.search(r"\+\s*\d+\s*|\d+\s*人觉得很赞|\s评论\s", txt)
                    if cut:
                        txt = txt[: cut.start()]
                    txt = re.sub(r"浏览\s*\d+\s*次", " ", txt)
                    txt = re.sub(r"\s*(查看详情|全文)\s*$", "", txt)
                    content = re.sub(r"\s+", " ", txt).strip()

                content = content[:160] or "（没文字）"

                # 组装
                line = f"- 【{nick}（{uin}）】正文：{content}"
                extra = []
                if _seen_label:
                    extra.append(_seen_label)
                if like:
                    extra.append(f"赞 {like} 条" + (f"（{like_names}）" if like_names else ""))
                if comments:
                    cl = []
                    for c in comments[:3]:
                        cu = str(c.get("uin") or c.get("name") or "?")
                        cc = str(c.get("content") or c.get("text") or "").strip()[:40]
                        cid = str(c.get("comment_id") or c.get("id") or "")
                        if cc:
                            cl.append(f"{cu}：{cc}" + (f"（回复用 id={cid}）" if cid else ""))
                    extra.append("评论 " + "；".join(cl))
                else:
                    extra.append("评论：暂时读不到")

                if tid:
                    extra.append(f"可以点赞/评论（tid={tid}）")
                else:
                    extra.append("拿不到 tid，点不了赞")
                if tid:
                    _mark_seen.append({"tid": tid, "uin": uin, "nick": nick, "text": content[:80]})
                _urls = _feed_image_urls(f)
                if _urls:
                    extra.append(f"配图 {len(_urls)} 张（会一起给你看）")
                    if len(_feed_imgs) < 6:
                        _feed_imgs.append(
                            {"nick": nick, "uin": uin, "text": content[:20], "urls": _urls[:4]}
                        )
                return_ = line + "\n    " + "｜".join(extra)
                blocks.append(return_)

            if _mark_seen:
                try:
                    feed_seen.mark_seen_many(_mark_seen)
                except Exception:
                    pass
            if _feed_imgs:
                _old = ctx.get("_feed_images") or []
                ctx["_feed_images"] = list(_old) + _feed_imgs
                # 只留最多 6 条动态的图，避免一次塞太多
                ctx["_feed_images"] = ctx["_feed_images"][-6:]
            actions.log_action("看动态", f"刷了 {len(blocks)} 条好友动态")
            return "\n".join(blocks) or "（没有新动态）"

        if name == "profile_like":
            qq = str(args.get("qq") or "")
            if not re.fullmatch(r"\d{5,12}", qq):
                return "参数错误：需要 qq"
            bot.send_like(qq)
            actions.log_action("主页赞", f"给 QQ {qq} 的主页点了赞")
            return f"给 {qq} 的主页点了赞"
        if name == "read_comments":
            tid = str(args.get("tid") or "")
            if not tid:
                return "缺 tid"
            d = bot.qzone_detail(tid)
            lines = []
            for c in d.get("comments") or []:
                lines.append(f"- {c.get('name') or c.get('uin')}：{c.get('content') or ''}（comment_id={c.get('comment_id')}）")
            actions.log_action("看评论", f"动态 {tid} 的评论")
            return "\n".join(lines) or "这条动态还没有评论"
        if name == "comment_feed":
            tid = str(args.get("tid") or "")
            body = str(args.get("content") or "").strip()
            if tid and (len(tid) < 20 or not re.fullmatch(r"[0-9a-fA-F]+", tid)):
                return "这条动态评不了（接口只认 tid，这个只是列表标识），只能看看"
            parent = str(args.get("parent_comment_id") or "").strip() or None
            if not tid or not body:
                return "缺 tid 或内容"
            # 2026-12-15 主人：取消「同一条动态只能评论一次」的硬拦截（改为说理，别刷屏）
            # 补 target_uin：NapCat 不传会默认当自己的空间，评论发不到对方动态下
            _c = FEED_CACHE.get(tid) or {}
            target_uin = str(_c.get("uin") or "")
            if not target_uin:
                try:
                    for _f in (bot.get_qzone_feeds(20) or {}).get("feeds") or []:
                        if str(_f.get("tid") or "") == tid:
                            target_uin = str(_f.get("uin") or "")
                            FEED_CACHE[tid] = {
                                "uin": target_uin,
                                "abstime": int(_f.get("time") or 0),
                                "nickname": str(_f.get("nickname") or ""),
                            }
                            break
                except Exception:
                    pass
            _prior_comments = 0
            try:
                _prior_comments = int(feed_seen.status(tid).get("comment_count") or 0)
            except Exception:
                pass
            rr = bot.comment_qzone(tid, body, parent, target_uin=target_uin or None)
            _ok = (
                isinstance(rr, dict)
                and rr.get("status") == "ok"
                and int(rr.get("retcode") or 0) == 0
            )
            if not _ok:
                _why = ""
                if isinstance(rr, dict):
                    _why = str(rr.get("wording") or rr.get("message") or "")
                try:
                    log(f"[comment] fail tid={tid} uin={target_uin} resp={str(rr)[:200]}")
                except Exception:
                    pass
                try:
                    actions.log_action("评论失败", f"动态 {tid}：{body[:30]}（{_why[:30]}）")
                except Exception:
                    pass
                return f"没评论上（QQ空间那边没成功：{_why or '接口拒绝'}）"
            rec_c = ctx.get("comment_record")
            if rec_c:
                rec_c(tid)
            try:
                feed_seen.mark_comment(
                    tid,
                    body,
                    uin=target_uin,
                    nick=str((FEED_CACHE.get(tid) or {}).get("nickname") or ""),
                )
            except Exception:
                pass
            actions.log_action("评论", f"动态 {tid}：{body[:40]}")
            _note = f"（这条你之前已经评论过 {_prior_comments} 次了，下次别重复）" if _prior_comments else ""
            return f"评论了 {tid}{_note}"
        if name == "post_qzone":
            body = str(args.get("content") or "").strip()
            if not body:
                return "内容为空"
            if not ctx.get("qzone_ok", lambda: True)():
                return "今天说说发够了（24h 最多 3 条），别再刷了"
            rr = bot.send_qzone_msg(body)
            if isinstance(rr, dict) and rr.get("status") not in (None, "ok"):
                return f"说说没发出去：{rr.get('wording') or rr.get('message') or '接口拒绝'}"
            qposts.add(body)
            rec_qz = ctx.get("qzone_record")
            if rec_qz:
                rec_qz()
            actions.log_action("说说", body[:80])
            return "说说已发"
        if name == "set_sleep":
            from sleep import sleep_cycle

            want = args.get("sleep")
            duration = args.get("duration_min")
            sleep_at = str(args.get("sleep_at") or "").strip()
            wake_at = str(args.get("wake_at") or "").strip()

            if want is False:
                r = sleep_cycle.stop()
                actions.log_action("作息", f"不睡了：{r}")
                return r + "（想睡的话：duration_min=60 睡一小时、或 sleep_at + wake_at 定时间段；什么时候睡都行，只是建议晚上/中午睡）"
            if duration:
                r = sleep_cycle.start(duration_min=duration)
                actions.log_action("作息", f"开始睡：{r}")
                return r
            if sleep_at and wake_at:
                r = sleep_cycle.start(sleep_at=sleep_at, wake_at=wake_at)
                actions.log_action("作息", f"开始睡：{r}")
                return r
            return "要么给 duration_min（睡多久，午觉用 60），要么给 sleep_at + wake_at（00:30 / 07:00）；不想睡就 sleep=false"
        if name == "talk_to_mom":
            body = str(args.get("content") or "").strip()
            if not body:
                return "内容为空，没写"
            item = mom_chat.add("fish", body)
            if not item:
                return "没写进去（文件读写失败）"
            actions.log_action("找妈妈", body[:60])
            # 通知主人（60 秒内只发一条，别刷屏，2026-11-21）
            try:
                bot = ctx.get("bot")
                _last = getattr(bot, "_mom_notice_at", 0) if bot else 0
                if bot and time.time() - _last > 60:
                    try:
                        bot._mom_notice_at = time.time()
                    except Exception:
                        pass
                    bot.send_private(
                        config.OWNER_UIN,
                        "她给妈妈写了句话，在等你（mom_chat.jsonl）。你叫我来读、来回就行。",
                    )
            except Exception:
                pass
            return "写给妈妈了。她看到会回你（主人会叫我来看）"
        if name == "note_sticker":
            _f, _m = stickers.by_index(args.get("index"))
            if not _f:
                return "没有这个编号的表情包"
            note = str(args.get("note") or "").strip()
            if not note:
                return "备注是空的"
            stickers.describe(_f, note=note)
            actions.log_action("表情包备注", f"{_f}：{note[:40]}")
            return f"记住了（{_m.get('idx')}）：{note[:40]}"
        if name == "list_stickers":
            return stickers.list_for_prompt()
        if name == "send_sticker":
            _ix = args.get("index")
            if _ix not in (None, ""):
                _f, _m = stickers.by_index(_ix)
                path = os.path.join(stickers.STICKERS_DIR, _f) if _f else None
                if not path or not os.path.exists(path):
                    return f"没有编号 {_ix} 的表情包，先 list_stickers 看看"
            else:
                path = stickers.find(str(args.get("query") or ""))
            if not path:
                # 没匹配就随机给一张（别让她放弃发表情，2026-11-15）
                import glob as _g

                cands = sorted(_g.glob("stickers/*.jpg") + _g.glob("stickers/*.png") + _g.glob("stickers/*.gif"))
                if cands:
                    import random as _rnd

                    path = _rnd.choice(cands)
                else:
                    return "表情包库是空的"
            cid = str(conv.get("id") or "")
            if not cid.isdigit():
                # 主动/定时/aftertalk 路径没有聊天窗口，用 target_qq 兜底（2026-11-17）
                cid = str(args.get("qq") or ctx.get("target_qq") or "").strip()
            if not cid.isdigit():
                return "这次没有明确的发送对象，表情包发不了；可以直接跳过"
            if conv.get("kind") == "group":
                bot.send_group_image(cid, path)
            else:
                bot.send_private_image(cid, path)
            return "表情包已发"
        if name == "skip_reply":
            # 有人在跟她说话时，必须回（2026-11-19 主人）
            if ctx.get("must_reply"):
                return "这轮必须回：对方在跟你说话，先回一句（可以很短），不能跳过"
            return "__skip__"
        return f"未知工具：{name}"
    except Exception as e:
        return f"工具执行失败：{e}"
