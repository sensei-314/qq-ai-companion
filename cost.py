"""cost.py —— API 花费统计（2026-12-05 主人要求；2026-12-15 按官网价重写）

口径（2026-12-15 更新）：
- 按 DeepSeek 官方 deepseek-flash 价目，分「缓存命中 / 缓存未命中 / 输出」，
  并区分「高峰 / 空闲」时段（都是元 / 百万 tokens）：
    缓存命中：空闲 0.02 / 高峰 0.04
    缓存未命中：空闲 1 / 高峰 2
    输出：空闲 4 / 高峰 8
  高峰：周一至周五 9:00-12:00、14:00-18:00（北京时间），其余空闲。
- 记的是「小肥鱼的两个 key」：主 key（聊天/工具/看动态等）+ 压缩 key（记忆压缩）。
- Search API 按次计费：5 元 / 1000 次成功请求（0.005 / 次），也记进来。

（旧版按输入 0.5 / 输出 2 一刀切算，没算缓存命中折扣，也没记压缩 key/搜索，
 所以会把实际 ¥0.98 算成 ¥2.33；旧数据已另存 costs_old_flat.json。）
"""

import json
import os
import time
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FILE = os.path.join(BASE_DIR, "costs.json")

# deepseek-flash 官方价：元 / 百万 tokens
PRICE = {
    "peak": {"hit": 0.04, "miss": 2.0, "out": 8.0},
    "idle": {"hit": 0.02, "miss": 1.0, "out": 4.0},
}
SEARCH_PRICE = 5.0 / 1000.0  # 元 / 次

# 起始基线：平台筛选「小肥鱼在qq + 小肥鱼的压缩助手」两个 key 的合计。
# 2026-12-15 主人给的两个月数：11 月 ¥51.09 + 12 月 ¥30.87 = ¥81.96；
# 减去本地已记的今日 ¥0.981031，起始 = ¥80.978969。
BASELINE = 80.978969


def is_peak(ts=None):
    """北京时间高峰：周一至周五 9:00-12:00、14:00-18:00。"""
    d = datetime.fromtimestamp(ts if ts is not None else time.time())
    if d.weekday() >= 5:
        return False
    h = d.hour
    return (9 <= h < 12) or (14 <= h < 18)


def _load():
    try:
        with open(FILE, encoding="utf-8") as f:
            return json.load(f) or {}
    except Exception:
        return {}


def _save(d):
    try:
        with open(FILE, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
    except Exception:
        pass


def record(usage, at=None):
    """记一次模型调用的 usage（含缓存命中/未命中）。"""
    if not isinstance(usage, dict):
        return 0.0
    hit = int(usage.get("prompt_cache_hit_tokens") or 0)
    miss = usage.get("prompt_cache_miss_tokens")
    if miss is None:
        # 老格式/没有缓存拆分：按 prompt_tokens 全算未命中
        pin = int(usage.get("prompt_tokens") or 0)
        miss = max(0, pin - hit)
    miss = int(miss or 0)
    pout = int(usage.get("completion_tokens") or 0)
    if not hit and not miss and not pout:
        return 0.0
    p = PRICE["peak" if is_peak(at) else "idle"]
    cost = hit / 1e6 * p["hit"] + miss / 1e6 * p["miss"] + pout / 1e6 * p["out"]
    day = time.strftime("%Y-%m-%d", time.localtime(at if at is not None else time.time()))
    d = _load()
    rec = d.setdefault(
        day, {"in": 0, "out": 0, "hit": 0, "miss": 0, "cost": 0.0, "calls": 0, "search": 0}
    )
    rec["hit"] = int(rec.get("hit") or 0) + hit
    rec["miss"] = int(rec.get("miss") or 0) + miss
    rec["in"] = int(rec.get("in") or 0) + hit + miss
    rec["out"] = int(rec.get("out") or 0) + pout
    rec["cost"] = round(float(rec.get("cost") or 0) + cost, 6)
    rec["calls"] = int(rec.get("calls") or 0) + 1
    _save(d)
    return cost


def record_search(n=1):
    """记一次 DeepSeek Search API 成功请求（按次计费）。"""
    n = max(0, int(n or 0))
    if not n:
        return 0.0
    day = time.strftime("%Y-%m-%d")
    d = _load()
    rec = d.setdefault(
        day, {"in": 0, "out": 0, "hit": 0, "miss": 0, "cost": 0.0, "calls": 0, "search": 0}
    )
    rec["search"] = int(rec.get("search") or 0) + n
    rec["calls"] = int(rec.get("calls") or 0) + n
    cost = n * SEARCH_PRICE
    rec["cost"] = round(float(rec.get("cost") or 0) + cost, 6)
    _save(d)
    return cost


def today():
    """今天的花费（含 tokens）。"""
    d = _load()
    day = time.strftime("%Y-%m-%d")
    return d.get(day) or {
        "in": 0, "out": 0, "hit": 0, "miss": 0, "cost": 0.0, "calls": 0, "search": 0
    }


def total():
    """本地累计 + 基线（仅小肥鱼两个 key）。"""
    d = _load()
    local = sum(float(v.get("cost") or 0) for v in d.values())
    return {
        "local": round(local, 4),
        "baseline": BASELINE,
        "total": round(BASELINE + local, 4),
        "days": len(d),
        "calls": sum(int(v.get("calls") or 0) for v in d.values()),
    }
