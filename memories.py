"""memories.py —— 详略记忆（2026-12-14 主人设计）

详：people/QQ<qq>.json     全部原文（memory.py 维护）
略：people/QQ<qq>.略.json  每轮会话的概括（只追加，旧的绝不改写）

一轮会话：相邻两条消息间隔超过 30 分钟（群聊 10 分钟）就断开成一个新轮。
压缩：每轮单独调一次 DS flash（单独的 key），第一人称「我」，一两句话。
呈现：压缩内容在前，最近的详细原文在后；详细不足限定条数时，把上一轮
      的「压缩」解开（改显示原文），直到够数。

注意：这里的「详细时间」用两个字段存——at（毫秒时间戳）和 time（可读文本），
已经是两个参数，不再额外加 time_data（主人说名字按原本的来）。
"""

import json
import os
import re
import threading
import time

import config
import memory

try:
    import fcntl
except Exception:  # Windows 本地跑测试时没有 fcntl
    fcntl = None

PRIVATE_GAP_SEC = 30 * 60
GROUP_GAP_SEC = 10 * 60

# 2026-12-14 主人重设的「原先限定条数」
PRIVATE_DETAIL = 100        # 跟某个人私聊时：当前对话者
OTHER_ACTIVE_DETAIL = 60    # 其他活跃用户（2 天内有来往）
GROUP_CHAT_DETAIL = 200     # 在群里聊时：该群
TOOL_ACTIVE_DETAIL = 60     # 终端/工具时：活跃用户
TOOL_GROUP_DETAIL = 100     # 终端/工具时：群聊
ACTIVE_SECONDS = 2 * 86400
GROUP_CHAT_TOKEN_CAP = 5000
TOOL_GROUP_TOKEN_CAP = 2500
MAX_SUMMARY_LINES = 40
DETAIL_CHARS = 80
COMPRESS_MAX_INPUT = 4000

_lock = threading.Lock()


# ==================== 基础 ====================

def is_group(qq):
    try:
        from config import GROUP_IDS

        return str(qq) in {str(g) for g in (GROUP_IDS or [])}
    except Exception:
        return False


def _gap_ms(qq):
    return (GROUP_GAP_SEC if is_group(qq) else PRIVATE_GAP_SEC) * 1000


def _summary_path(qq):
    return os.path.join(config.PEOPLE_DIR, f"QQ{qq}.略.json")


def _load_summary_file(qq):
    """返回 {start_ms: {"start", "end", "summary"}}。"""
    try:
        with open(_summary_path(qq), encoding="utf-8") as f:
            d = json.load(f) or {}
    except Exception:
        return {}
    out = {}
    for row in d.get("sessions") or []:
        try:
            out[int(row.get("start") or 0)] = row
        except Exception:
            continue
    return out


def summaries_map(qq):
    """给 tools 用的公开版。"""
    return _load_summary_file(qq)


def _append_summary(qq, start, end, text):
    """只追加：已经有的（按 start）绝不改写（旧的不动）。"""
    try:
        with open(_summary_path(qq), encoding="utf-8") as f:
            d = json.load(f) or {}
    except Exception:
        d = {}
    rows = d.get("sessions") or []
    for row in rows:
        try:
            if int(row.get("start") or 0) == int(start):
                return False
        except Exception:
            continue
    rows.append({"start": int(start), "end": int(end), "summary": str(text)})
    rows.sort(key=lambda x: int(x.get("start") or 0))
    d["qq"] = str(qq)
    d["sessions"] = rows
    tmp = _summary_path(qq) + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
        os.replace(tmp, _summary_path(qq))
    except Exception as e:
        print(f"[memories] save fail: {e}")
        return False
    return True


def _msgs(qq):
    p, j = memory.find_person(qq)
    return (j or {}).get("messages") or []


def split_sessions(msgs, gap_ms):
    """按间隔切会话（轮）。"""
    out = []
    cur = []
    prev = None
    for m in msgs:
        at = int(m.get("at") or 0)
        if cur and prev is not None and at - prev > gap_ms:
            out.append(cur)
            cur = []
        cur.append(m)
        prev = at
    if cur:
        out.append(cur)
    return out


def sessions(qq, msgs=None):
    if msgs is None:
        msgs = _msgs(qq)
    return split_sessions(msgs, _gap_ms(qq))


# ==================== 压缩 ====================

def _compress_session(qq, sess):
    lines = []
    for m in sess:
        t = str(m.get("text") or "").strip()
        if not t:
            continue
        who = "我" if m.get("role") == "assistant" else "对方"
        lines.append(f"{who}：{t[:300]}")
    body = "\n".join(lines)[:COMPRESS_MAX_INPUT]
    if not body:
        return ""
    import llm

    system = (
        "你是小肥鱼。下面是你和别人的一段聊天记录。\n"
        "记录里「我：」是你自己说的话；「对方：」或「群友：」是别人说的话。\n"
        "你叫你的主人为「主人」（那是你对他的称呼，不是他在叫你主人）。\n"
        "请用「我」的第一人称，用一两句话（不超过 80 字）概括这一轮聊了什么："
        "谁说了什么、你答应或决定了什么。\n"
        "如果这一轮只有「我：」的话（对方没回），就只写你发了什么/做了什么，"
        "不要写「对方说/问/指出」，也不要编对方的话。\n"
        "只写记录里真实出现的内容，不要编造，不要用「可能」「似乎」。"
    )
    text, err = llm.compress(system, f"聊天记录：\n{body}")
    if err or not text:
        return ""
    return re.sub(r"\s+", " ", str(text)).strip()[:160]


def _compress_closed_impl(qq, max_calls=5):
    msgs = _msgs(qq)
    sess_all = split_sessions(msgs, _gap_ms(qq))
    if not sess_all:
        return 0
    smap = _load_summary_file(qq)
    now_ms = int(time.time() * 1000)
    gap_ms = _gap_ms(qq)
    made = 0
    for i, s in enumerate(sess_all):
        if made >= max_calls:
            break
        start = int(s[0].get("at") or 0)
        end = int(s[-1].get("at") or 0)
        if not start:
            continue
        if start in smap:
            continue
        # 已结束：后面还有新一轮，或者这一轮最后一条已经超过间隔
        if i == len(sess_all) - 1 and now_ms - end <= gap_ms:
            continue
        text = _compress_session(qq, s)
        if text and _append_summary(qq, start, end, text):
            made += 1
    return made


def compress_closed(qq, max_calls=5):
    """把已经结束、还没压缩的会话压掉；旧的（有概括的）不动。返回新压条数。"""
    with _lock:
        if fcntl is None:
            return _compress_closed_impl(qq, max_calls)
        lock_file = os.path.join(config.BASE_DIR, ".memories.lock")
        lf = None
        try:
            lf = open(lock_file, "w")
            fcntl.flock(lf, fcntl.LOCK_EX)
            return _compress_closed_impl(qq, max_calls)
        except Exception:
            return _compress_closed_impl(qq, max_calls)
        finally:
            if lf is not None:
                try:
                    fcntl.flock(lf, fcntl.LOCK_UN)
                    lf.close()
                except Exception:
                    pass


def compress_all(batch=20):
    made = 0
    for p, j in memory.iter_people():
        if made >= batch:
            break
        qq = str(j.get("qq") or "")
        if not re.fullmatch(r"\d{5,12}", qq):
            continue
        made += compress_closed(qq, max_calls=batch - made)
    return made


# ==================== 呈现 ====================

def _ts(ms):
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime((int(ms or 0)) / 1000))


def estimate_tokens(text):
    """粗估 token（DeepSeek 中文约 0.6 token/字）。"""
    return int(len(str(text or "")) * 0.6) + 1


def _estimate_split(comp, det, smap, qq=None, summary_limit=MAX_SUMMARY_LINES):
    """按「概括 + 真正的详细原文（不截断）」估算 token（含每条消息的固定开销）。"""
    summary = _render(comp, [], smap, qq=qq, summary_limit=summary_limit) if comp else ""
    chars = len(summary)
    n = 0
    for s in det:
        for m in s:
            chars += len(str(m.get("text") or ""))
            n += 1
    return int(chars * 0.6) + n * 8 + 40


def _render(comp, det, smap, qq=None, detail_chars=DETAIL_CHARS, summary_limit=MAX_SUMMARY_LINES):
    parts = []
    if comp:
        rows = comp[-summary_limit:] if summary_limit else []
        lines = []
        for s in rows:
            start = int(s[0].get("at") or 0)
            end = int(s[-1].get("at") or 0)
            sm = (smap.get(start) or {}).get("summary") or "（这一轮还没压缩）"
            lines.append(f"- {_ts(start)} — {_ts(end)}：{sm}")
        if lines:
            head = "（压缩过的较早对话）"
            if len(comp) > len(rows):
                head = f"（压缩过的较早对话，共 {len(comp)} 轮，这里只列最近 {len(rows)} 轮）"
            parts.append(head + "\n" + "\n".join(lines))
    if det:
        lines = []
        grp = is_group(qq) if qq is not None else False
        for s in det:
            for m in s:
                t = str(m.get("text") or "").strip()
                if not t:
                    continue
                who = "我" if m.get("role") == "assistant" else ("群友" if grp else "对方")
                lines.append(f"- [{_ts(m.get('at') or 0)}] {who}：{t[:detail_chars]}")
        if lines:
            parts.append("（最近的详细对话）\n" + "\n".join(lines))
    return "\n".join(parts)


def split_display(qq, detail_n, token_cap=None, summary_limit=MAX_SUMMARY_LINES, msgs=None):
    """返回 (compressed_sessions, detail_sessions)。

    从最新往回数，凑够 detail_n 条；再往前属于被压缩的会话。
    若给 token_cap，从最旧的详细会话开始砍（有概括的放回压缩区），直到不超。
    """
    sess_all = sessions(qq, msgs)
    if not sess_all:
        return [], []
    cut = len(sess_all) - 1
    cnt = 0
    while cut >= 0 and cnt < detail_n:
        cnt += len(sess_all[cut])
        cut -= 1
    comp = sess_all[: cut + 1] if cut >= 0 else []
    det = sess_all[cut + 1 :]
    if token_cap:
        smap = _load_summary_file(qq)

        def _tok():
            return _estimate_split(comp, det, smap, qq=qq, summary_limit=summary_limit)

        while _tok() > token_cap and det:
            old = det.pop(0)
            try:
                start = int(old[0].get("at") or 0)
            except Exception:
                start = 0
            if start in smap:
                comp = comp + [old]
        while _tok() > token_cap and comp:
            comp = comp[1:]
        while _tok() > token_cap and det:
            if len(det[0]) > 1:
                det[0] = det[0][1:]
            else:
                det = det[1:]
    return comp, det


def detail_messages(qq, detail_n, token_cap=None, msgs=None):
    comp, det = split_display(qq, detail_n, token_cap=token_cap, msgs=msgs)
    return comp, [m for s in det for m in s]


def summary_text(qq, detail_n, token_cap=None, summary_limit=MAX_SUMMARY_LINES):
    comp, det = split_display(qq, detail_n, token_cap=token_cap, summary_limit=summary_limit)
    if not comp:
        return ""
    smap = _load_summary_file(qq)
    return _render(comp, [], smap, qq=qq, summary_limit=summary_limit).replace(
        "（压缩过的较早对话）\n", ""
    )


def _name_of(j):
    return str(j.get("name") or j.get("qq") or "")


def _header(j, active, qq):
    name = _name_of(j)
    remark = "、".join(memory.remarks_of(j)) or "none"
    kind = "群" if is_group(qq) else "QQ"
    state = "最近聊过" if active else "很久没聊"
    return f"【{name}（{kind} {qq}，备注/别名：{remark}，只用于认人，别当面/发消息叫）｜{state}】"


def _person_block(qq, detail_n, token_cap=None, msgs=None, summary_limit=MAX_SUMMARY_LINES):
    comp, det = split_display(qq, detail_n, token_cap=token_cap, summary_limit=summary_limit, msgs=msgs)
    smap = _load_summary_file(qq)
    return _render(comp, det, smap, qq=qq, summary_limit=summary_limit)


def others_context(exclude_qq):
    """私聊时「别人那边」：活跃（2天内）压缩+前60条详细；不活跃仅压缩；群聊不进上下文。"""
    now_ms = int(time.time() * 1000)
    blocks = []
    for p, j in memory.iter_people():
        qq = str(j.get("qq") or "")
        if qq == str(exclude_qq) or not re.fullmatch(r"\d{5,12}", qq):
            continue
        if is_group(qq):
            continue  # 2026-12-14 主人：私聊时群聊不加入上下文
        name = _name_of(j)
        if name in ("我的电脑", "我的手机", "我的Pad", "我的pad"):
            continue
        msgs = j.get("messages") or []
        if not msgs:
            continue
        last = int(msgs[-1].get("at") or 0)
        active = (now_ms - last) <= ACTIVE_SECONDS * 1000
        if active:
            block = _person_block(qq, OTHER_ACTIVE_DETAIL, msgs=msgs, summary_limit=30)
        else:
            block = _person_block(qq, 0, msgs=msgs, summary_limit=15)
        if block:
            blocks.append(_header(j, active, qq) + "\n" + block)
    return "\n\n".join(blocks)


def _group_blocks_cap(groups, detail_n, cap):
    entries = []
    for qq, j, active, msgs in groups:
        comp, det = split_display(qq, detail_n, msgs=msgs)
        entries.append(
            {"qq": qq, "j": j, "active": active, "msgs": msgs, "comp": comp, "det": det,
             "smap": _load_summary_file(qq)}
        )

    def rendered():
        blocks = []
        for e in entries:
            b = _render(e["comp"], e["det"], e["smap"], qq=e["qq"], summary_limit=40)
            if b:
                blocks.append(_header(e["j"], e["active"], e["qq"]) + "\n" + b)
        return "\n\n".join(blocks)

    while estimate_tokens(rendered()) > cap:
        changed = False
        ordered = sorted(
            entries,
            key=lambda x: -len(_render(x["comp"], x["det"], x["smap"], qq=x["qq"], summary_limit=40)),
        )
        for e in ordered:
            if e["det"]:
                old = e["det"].pop(0)
                try:
                    start = int(old[0].get("at") or 0)
                except Exception:
                    start = 0
                if start in e["smap"]:
                    e["comp"] = e["comp"] + [old]
                changed = True
                break
            if e["comp"]:
                e["comp"] = e["comp"][1:]
                changed = True
                break
        if not changed:
            break
    return rendered()


def tool_context():
    """终端/工具时：活跃用户 压缩+60 详细；不活跃 仅压缩；群聊 压缩+100 详细（群聊总量 ≤2500 token）。"""
    now_ms = int(time.time() * 1000)
    users, groups = [], []
    for p, j in memory.iter_people():
        qq = str(j.get("qq") or "")
        if not re.fullmatch(r"\d{5,12}", qq):
            continue
        name = _name_of(j)
        if name in ("我的电脑", "我的手机", "我的Pad", "我的pad"):
            continue
        msgs = j.get("messages") or []
        if not msgs:
            continue
        last = int(msgs[-1].get("at") or 0)
        active = (now_ms - last) <= ACTIVE_SECONDS * 1000
        if is_group(qq):
            groups.append((qq, j, active, msgs))
        else:
            users.append((qq, j, active, msgs))
    out = []
    user_blocks = []
    users.sort(key=lambda x: -(int((x[3][-1].get("at") or 0))))
    for qq, j, active, msgs in users:
        if active:
            b = _person_block(qq, TOOL_ACTIVE_DETAIL, msgs=msgs, summary_limit=25)
        else:
            b = _person_block(qq, 0, msgs=msgs, summary_limit=10)
        if b:
            user_blocks.append(_header(j, active, qq) + "\n" + b)
    if user_blocks:
        out.append("【用户】\n" + "\n\n".join(user_blocks))
    gb = _group_blocks_cap(groups, TOOL_GROUP_DETAIL, TOOL_GROUP_TOKEN_CAP)
    if gb:
        out.append("【群聊】\n" + gb)
    return "\n\n".join(out)


def resolve_target(target):
    """把「主人」「洋洋」「鲸鱼咖啡厅」或 QQ/群号解析成 qq。找不到返回空串。"""
    t = str(target or "").strip()
    if not t:
        return ""
    if re.fullmatch(r"\d{5,12}", t):
        return t
    if t in ("主人", "master", "owner"):
        return str(getattr(config, "OWNER_UIN", "") or "")
    groups = {str(g): str(v) for g, v in (getattr(config, "GROUP_INFO", {}) or {}).items()}
    for p, j in memory.iter_people():
        qq = str(j.get("qq") or "")
        names = [
            str(j.get("name") or ""),
            str(j.get("qqRemark") or ""),
        ]
        names.extend(memory.remarks_of(j))
        if qq in groups:
            names.append(groups[qq])
        for nm in names:
            nm = nm.strip()
            if nm and (t == nm or t in nm or nm in t):
                return qq
    return ""


def stats():
    """给面板/调试用：压缩了多少轮。"""
    total, done = 0, 0
    for p, j in memory.iter_people():
        qq = str(j.get("qq") or "")
        if not re.fullmatch(r"\d{5,12}", qq):
            continue
        s_all = split_sessions(j.get("messages") or [], _gap_ms(qq))
        total += len(s_all)
        done += len(_load_summary_file(qq))
    return {"sessions": total, "compressed": done}
