"""news.py —— 每日新闻（2026-12-11 主人设计）

流程：
  0:00 抓百度热搜 10 条 → daily_news.json（全 False）
  她调 read_news() → 返回下一篇未读（标题 + 摘要），标 True
  已读的（标题 + 摘要）进上下文

数据结构 daily_news.json：
{
  "date": "2026-12-11",
  "news": [
    {"id": 1, "title": "...", "summary": "...", "read": false},
    ...
  ]
}
"""

import json
import os
import re
import time

from tips import Tips

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FILE = os.path.join(BASE_DIR, "daily_news.json")


def _today():
    return time.strftime("%Y-%m-%d")


def load():
    """读今天的新闻（跨天自动重置为空）。"""
    try:
        with open(FILE, encoding="utf-8") as f:
            d = json.load(f) or {}
    except Exception:
        d = {}
    if d.get("date") != _today():
        return {"date": _today(), "news": []}
    return d


def save(d):
    try:
        with open(FILE, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
    except Exception:
        pass


# 敏感词：她在 QQ 里发出来会被过滤，干脆新闻源里就不给（2026-12-12）
SENSITIVE = (
    "习近平", "习近", "总书记", "中共", "党中央", "政治局", "国务院", "中央纪委",
    "纪委", "双开", "落马", "贪腐", "违纪", "违法", "两会", "人大", "政协",
    "主席", "总理", "政府", "官员", "领导", "政策", "揭幕", "表彰",
    "G20", "峰会", "外交", "特朗普", "美国", "台湾", "香港", "新疆", "西藏",
)


def _is_sensitive(t):
    return any(k in t for k in SENSITIVE)


def fetch(count=10):
    """抓百度热搜，过滤敏感词后返回最多 count 条。"""
    try:
        import requests

        r = requests.get(
            "https://top.baidu.com/board?tab=realtime",
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
            timeout=12,
        )
        if r.status_code != 200:
            return []
        titles = re.findall(r'"word":"([^"]{4,40})"', r.text)
        seen, out = set(), []
        for t in titles:
            t = t.strip()
            if not t or t in seen:
                continue
            seen.add(t)
            if _is_sensitive(t):
                continue  # 源头掐断
            out.append(t)
            if len(out) >= count:
                break
        return out
    except Exception:
        return []


def refresh():
    """0:00 抓最新（覆盖，全 False）。返回抓到的条数。"""
    titles = fetch(10)
    if not titles:
        # 抓不到就保留旧的（别清空）
        return 0
    d = {
        "date": _today(),
        "news": [{"id": i + 1, "title": t, "summary": "", "read": False} for i, t in enumerate(titles)],
    }
    save(d)
    return len(titles)


def _summary(title):
    """用 DS 搜这条新闻的摘要（100-150 字）。失败返回空。"""
    try:
        import search

        r = search.search_deepseek(f"{title} {time.strftime('%Y年%m月%d日')}", count=3)
        if not r:
            return ""
        # search_deepseek 的格式：
        # 1. 标题
        #   内容（可能多行）
        #    来源：url
        # 只取「内容」行，跳过标题行/来源行/说明行
        for line in r.splitlines():
            s = line.strip()
            if not s:
                continue
            if s.startswith(("来源：", "来源:", "以下是", "如果")):
                continue
            if re.match(r"^\d+\.\s", s):
                continue
            if len(s) >= 30:
                return re.sub(r"\s+", " ", s)[:150]
        return ""
    except Exception:
        return ""


def next_unread():
    """返回下一篇未读的 (item, 剩余条数)；全看完返回 (None, 0)。"""
    d = load()
    if not d.get("news"):
        # 今天还没抓 → 现场抓一次
        refresh()
        d = load()
    for item in d.get("news") or []:
        if not item.get("read"):
            item["read"] = True
            if not item.get("summary"):
                item["summary"] = _summary(item.get("title") or "")
            save(d)
            remaining = sum(1 for x in d.get("news") or [] if not x.get("read"))
            return item, remaining
    return None, 0


def for_prompt(limit=8):
    """已读的新闻（标题 + 摘要）进上下文。"""
    d = load()
    read = [x for x in (d.get("news") or []) if x.get("read")]
    if not read:
        return ""
    rows = read[-limit:]
    lines = [Tips.providers.news_header.format(count=len(read))]
    for x in rows:
        lines.append(f"{x.get('id')}. {x.get('title')}")
        if x.get("summary"):
            lines.append(f"   {x['summary'][:150]}")
    return "\n".join(lines)


def stats():
    d = load()
    news = d.get("news") or []
    return {
        "date": d.get("date"),
        "total": len(news),
        "read": sum(1 for x in news if x.get("read")),
    }
