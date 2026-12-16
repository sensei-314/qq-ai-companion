"""digests.py —— 更早对话的压缩摘要（2026-11-21 主人定的）

设计：
- 原文永远保留在 people/QQ<qq>.json 里，不删；
- 超过 24 小时的对话，按「人 × 日」压成一条 80-120 字摘要；
- 上下文里在「别人那边」之前挂最近 7 天摘要，让她能看到更早发生过什么；
- 摘要不覆盖原文，只是多一层「回忆」。
"""

import json
import os
import time

from tips import Tips

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FILE = os.path.join(BASE_DIR, "digests.json")
MAX_DAYS_KEEP = 60
MAX_DAYS_SHOW = 7


def load():
    try:
        with open(FILE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save(d):
    try:
        with open(FILE, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
    except Exception:
        pass


def _summarize(name, day, lines):
    import llm

    system = Tips.providers.digest_system
    body = "\n".join(lines)
    prompt = Tips.providers.digest_prompt.format(day=day, name=name, body=body[:6000])
    r = llm.chat_result(system, [{"role": "user", "text": prompt}], max_tokens=400)
    if r.is_err():
        return ""
    return str(r.unwrap()).strip()[:600]


def build_for_person(qq, name, msgs, min_age_hours=24):
    """把这个人 24h 前的消息按天压成摘要（已存在的日期跳过）。"""
    cutoff = time.time() - min_age_hours * 3600
    by_day = {}
    for m in msgs:
        at = (m.get("at") or 0) / 1000
        if not at or at > cutoff:
            continue
        day = time.strftime("%Y-%m-%d", time.localtime(at))
        by_day.setdefault(day, []).append(m)

    d = load()
    person = d.setdefault(str(qq), {})
    made = 0
    for day in sorted(by_day):
        if day in person:
            continue
        texts = []
        for m in by_day[day][-60:]:
            who = "她" if m.get("role") == "assistant" else (name or "对方")
            t = str(m.get("text") or "").strip()
            if t:
                texts.append(f"{who}：{t[:80]}")
        if not texts:
            continue
        s = _summarize(name or str(qq), day, texts)
        if s:
            person[day] = s
            made += 1
    # 裁剪太老的日期
    for qq_key in list(d.keys()):
        days = sorted(d[qq_key].keys())
        for old in days[:-MAX_DAYS_KEEP]:
            d[qq_key].pop(old, None)
    save(d)
    return made


def for_prompt(qq, days=MAX_DAYS_SHOW):
    """渲染某人最近几天的摘要（给她的上下文）。"""
    d = load()
    person = d.get(str(qq)) or {}
    if not person:
        return ""
    rows = sorted(person.items())[-days:]
    out = ["（这些是你跟他更早聊过的、收成摘要的回忆——原文还留着，想细看可以 search_history）"]
    for day, s in rows:
        text = str(s or "").strip()
        if "承诺：" in text or "概要：" in text:
            # 结构化摘要：多行缩进显示
            out.append(f"- {day}：")
            for ln in text.splitlines():
                ln = ln.strip()
                if ln:
                    out.append(f"    {ln}")
        else:
            out.append(f"- {day}：{text}")
    return "\n".join(out)


def stats():
    d = load()
    total = sum(len(v) for v in d.values())
    return {"people": len(d), "days": total}
