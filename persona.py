"""
persona.py —— 人设加载与 system prompt 拼装

persona.md 和 DSH 版 core.md 同构（人设 + 规则），这里只负责读和拼。
"""

import os

from config import BASE_DIR
from tips import Tips

PERSONA_FILE = os.path.join(BASE_DIR, "persona.md")


def load_persona():
    try:
        with open(PERSONA_FILE, "r", encoding="utf-8") as f:
            return f.read()
    except FileNotFoundError:
        return Tips.providers.persona_fallback


def build_system(now_text, events=None, others=None):
    parts = [load_persona()]
    # 时间统一由 context 的「现在的时间（最准）」段给（中文、带时段），
    # 这里不再重复塞一段英文时间（2026-12-05 修：两处时间会让她误解成中午）
    if events:
        parts.append("\n# 最近发生的事\n" + "\n".join(f"- {e}" for e in events[-10:]))
    if others:
        parts.append(
            "\n# 别人那边最近在说什么\n"
            + others
            + "\n（这是别的会话里的聊天记录，不是你现在这个对话。话题相关时可以用，"
            "但别把别的会话里的话当成这个人现在跟你说的。）"
        )
    return "\n".join(parts)
