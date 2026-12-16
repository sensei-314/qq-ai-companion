"""sleep.py —— 睡眠周期（2026-12-01 重构，类实现）

她可以**随时**调 `set_sleep` 睡觉（和别的工具并列）：
  - 晚睡：sleep_at="00:30", wake_at="07:00"
  - 午觉 / 补觉：duration_min=60（从现在睡 60 分钟）
  - 熬夜：sleep=False（今晚不睡）

睡眠期间：
  - **服务不停**，但所有「自动交互」（机会、群观察、作息询问、日摘要）全部暂停；
  - 看门狗照常跑（systemd 独立的）；
  - **只有私聊消息能唤醒她**（群聊不参与）；
  - 被吵醒 → 标记 interrupted，睡眠**立即结束、不延续**；
    回复时她会知道「是被吵醒的」，可以带情绪但礼貌；
  - 醒后系统会提醒她「要不要继续睡 / 重新定时间」。

数据结构（sleep_plan.json）：
{
  "sleep": true,
  "start": 1796000000,      # 开始睡的时间戳（秒）
  "end": 1796020000,        # 预定醒来时间戳
  "sleep_at": "00:30",      # 展示用
  "wake_at": "07:00",
  "interrupted": false,     # 是否被吵醒过
  "wake_reason": "",
  "at": ...                 # 最后一次修改（毫秒）
}
"""

import json
import os
import time
from datetime import datetime, timedelta
from tips import Tips

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_PATH = os.path.join(BASE_DIR, "sleep_plan.json")


class SleepCycle:
    """睡眠周期（单例风格：模块底部建一个实例）。"""

    def __init__(self, path=DEFAULT_PATH):
        self.path = path
        self.data = {}
        self.load()

    # ---------------- 持久化 ----------------
    def load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                self.data = json.load(f) or {}
        except Exception:
            self.data = {}

    def save(self):
        self.data["at"] = int(time.time() * 1000)
        try:
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump(self.data, f, ensure_ascii=False, indent=1)
        except Exception:
            pass

    # ---------------- 状态 ----------------
    def sleeping(self):
        """现在是否在睡（必须在 start 和 end 之间，2026-12-01 修）。"""
        if not self.data.get("sleep"):
            return False
        start = int(self.data.get("start") or 0)
        end = int(self.data.get("end") or 0)
        if not end:
            return False
        now = time.time()
        return start <= now < end

    def remaining_minutes(self):
        """还剩几分钟（不在睡则 0）。"""
        if not self.sleeping():
            return 0
        end = int(self.data.get("end") or 0)
        return max(0, int((end - time.time()) / 60))

    def status(self):
        """给上下文 / 面板用的摘要。"""
        if not self.sleeping():
            return {"sleeping": False}
        end = int(self.data.get("end") or 0)
        return {
            "sleeping": True,
            "wake_at": datetime.fromtimestamp(end).strftime("%H:%M"),
            "remaining_min": self.remaining_minutes(),
            "interrupted": bool(self.data.get("interrupted")),
        }

    def text_for_prompt(self):
        """给 system prompt 的一行说明。"""
        st = self.status()
        if not st.get("sleeping"):
            if self.data.get("interrupted"):
                return Tips.providers.sleep_interrupted
            return ""
        return Tips.providers.sleep_sleeping.format(
            wake_at=st["wake_at"], remaining_min=st["remaining_min"]
        )

    # ---------------- 操作 ----------------
    def start(self, duration_min=None, sleep_at=None, wake_at=None):
        """开始睡。

        duration_min：从现在起睡 N 分钟（午觉/补觉）
        sleep_at/wake_at：按时间点（跨天自动处理）
        返回一句给她的回执。
        """
        now = time.time()
        start_ts = now
        if duration_min:
            try:
                mins = int(duration_min)
            except Exception:
                mins = 0
            if mins <= 0 or mins > 24 * 60:
                return "时长不对（1–1440 分钟）"
            end = now + mins * 60
            label = f"{mins} 分钟"
        elif sleep_at and wake_at:
            try:
                sh, sm = [int(x) for x in sleep_at.split(":")]
                wh, wm = [int(x) for x in wake_at.split(":")]
            except Exception:
                return "时间格式不对（HH:MM）"
            today = datetime.fromtimestamp(now).date()
            start_dt = datetime.combine(today, datetime.min.time()).replace(hour=sh, minute=sm)
            end_dt = datetime.combine(today, datetime.min.time()).replace(hour=wh, minute=wm)
            if end_dt <= start_dt:
                end_dt += timedelta(days=1)
            if start_dt.timestamp() < now - 3600:
                # 时间已过，顺延到明天
                start_dt += timedelta(days=1)
                end_dt += timedelta(days=1)
            if end_dt.timestamp() <= now:
                end_dt += timedelta(days=1)
            start_ts = start_dt.timestamp()
            end = end_dt.timestamp()
            label = f"{sleep_at} – {wake_at}"
        else:
            return "要么给 duration_min（睡多久），要么给 sleep_at + wake_at"

        self.data = {
            "sleep": True,
            "start": int(start_ts),
            "end": int(end),
            "sleep_at": sleep_at or datetime.fromtimestamp(now).strftime("%H:%M"),
            "wake_at": wake_at or datetime.fromtimestamp(end).strftime("%H:%M"),
            "interrupted": False,
            "wake_reason": "",
        }
        self.save()
        return f"睡了（{label}），到 {datetime.fromtimestamp(end).strftime('%H:%M')} 醒"

    def stop(self, reason="自己醒了"):
        """停止睡眠（起床）。"""
        was = self.sleeping()
        self.data["sleep"] = False
        self.data["interrupted"] = bool(self.data.get("interrupted"))
        self.data["wake_reason"] = str(reason)
        self.data["end"] = int(time.time())
        self.save()
        return "醒了" if was else "本来就没在睡"

    def interrupt(self, by="", text=""):
        """被吵醒：睡眠立即结束、不延续。"""
        if not self.sleeping():
            return {"interrupted": False}
        self.data["sleep"] = False
        self.data["interrupted"] = True
        self.data["wake_reason"] = f"被 {by} 的消息吵醒：{str(text)[:40]}"
        self.data["end"] = int(time.time())
        self.save()
        return {"interrupted": True, "by": by, "text": str(text)[:40]}

    def was_interrupted(self):
        """刚被吵醒过（还没重新睡）？"""
        return bool(self.data.get("interrupted")) and not self.sleeping()

    def clear_interrupt(self):
        """清掉「被吵醒」标记（她重新睡或明确不睡了）。"""
        self.data["interrupted"] = False
        self.data["wake_reason"] = ""
        self.save()


# 模块级单例
sleep_cycle = SleepCycle()
