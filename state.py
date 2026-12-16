"""state.py —— 频率限制的集中存储（2026-11-21）

原来有四个各自独立的小 JSON（qzone_times / comment_times / proactive / group_sent），
现在合并到一个 state.json，写入用「临时文件 + os.replace」原子替换，避免并发读到半截。

结构：
{
  "qzone_times":   [ts, ...],              # 发说说的时间
  "comment_times": {"<tid>": ts, ...},     # 每条动态评论时间
  "proactive":     {"<qq>": [ts, ...]},    # 主动找人的时间
  "group_sent":    {"<gid>": ["文本", ...]},# 群发言去重
  "feed_seen":     {"<tid>": {"seen": ts, "comment_count": n, "like_count": n, ...}}
}
"""

import json
import os
import tempfile
import threading

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FILE = os.path.join(BASE_DIR, "state.json")
_LOCK = threading.Lock()


def load():
    with _LOCK:
        try:
            with open(FILE, encoding="utf-8") as f:
                d = json.load(f)
            return d if isinstance(d, dict) else {}
        except Exception:
            return {}


def update(fn):
    """读-改-写，原子落盘；fn(state) 可修改 state 并返回任意值。"""
    with _LOCK:
        try:
            with open(FILE, encoding="utf-8") as f:
                state = json.load(f)
            if not isinstance(state, dict):
                state = {}
        except Exception:
            state = {}

        result = fn(state)

        tmp = ""
        try:
            fd, tmp = tempfile.mkstemp(dir=BASE_DIR, prefix=".state-", suffix=".json")
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(state, f, ensure_ascii=False)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, FILE)
            tmp = ""
        except Exception:
            pass
        finally:
            if tmp and os.path.exists(tmp):
                try:
                    os.unlink(tmp)
                except Exception:
                    pass
        return result


def get(key, default=None):
    return load().get(key, default)
