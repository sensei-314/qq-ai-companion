"""context.py —— 上下文构建器（2026-11-21 从 main.build_full_system 抽出）

每次聊天/操作前，把「她是谁、在跟谁说话、规则、工具、记忆、背景」拼成 system。
顺序原则：越靠后越重要（近因效应）。

可变依赖（赠言/手册/人设/回忆）通过回调注入，避免和 main 循环引用。
"""

import os
import actions
import config
import memory
import mom_chat
import notes
import promises
import qposts
import short_notes
import system_events
from tips import Tips


def sep(title):
    return f"\n\n---------------- {title} ----------------\n"


class ContextBuilder:
    """一次上下文构建。"""

    def __init__(
        self,
        user_id,
        display,
        with_others=True,
        *,
        peer_id=None,
        kind="private",
        letter_fn=None,
        manual_fn=None,
        persona_fn=None,
        recall_fn=None,
    ):
        self.user_id = str(user_id)
        self.display = display or self.user_id
        self.with_others = with_others
        self.peer_id = str(peer_id or user_id)
        self.kind = kind or "private"
        self._letter_fn = letter_fn
        self._manual_fn = manual_fn
        self._persona_fn = persona_fn
        self._recall_fn = recall_fn
        self.parts = []

    # ---------- 构建 ----------

    def build(self):
        # 最顶部的时间锚：她看错时间太多次了（2026-12-12）
        try:
            from datetime import datetime as _dt

            _n = _dt.now()
            _h = _n.hour
            if _h < 5:
                _p = "凌晨"
            elif _h < 8:
                _p = "清晨"
            elif _h < 11:
                _p = "上午"
            elif _h < 13:
                _p = "中午"
            elif _h < 17:
                _p = "下午"
            elif _h < 19:
                _p = "傍晚"
            else:
                _p = "晚上"
            _h12 = _h % 12 or 12
            self._add(
                Tips.basic.time_anchor_title,
                Tips.basic.time_anchor.format(
                    month=_n.month,
                    day=_n.day,
                    period=_p,
                    h12=_h12,
                    minute=_n.minute,
                    h24=_h,
                ),
            )
        except Exception:
            pass
        self._identity()
        self._who()
        self._letter()
        self._persona()
        self._manual()
        self._rules()
        self._tools()
        self._stickers()
        self._actions()
        self._system_events()
        self._mem_summaries()
        self._mom()
        self._others()
        self._notes()
        self._recall()
        self._news()
        self._today_material()
        self._sleep()
        self._now()
        return "\n".join(self.parts)

    def _add(self, title, body):
        self.parts.append(sep(title) + body)

    # ---------- 各段 ----------

    def _identity(self):
        self._add(
            Tips.basic.identity_title,
            Tips.basic.identity,
        )

    def _who(self):
        try:
            _p, _j = memory.find_person(self.user_id)
            _name = str((_j or {}).get("name") or self.display or self.user_id).strip()
            _remark = "、".join(memory.remarks_of(_j)) or "none"
        except Exception:
            _name = str(self.display or self.user_id)
            _remark = "none"
        _alias_txt = "" if _remark == "none" else f"；备注/别名：{_remark}（只用来认人，不是当面称呼）"

        if self.user_id == str(config.OWNER_UIN):
            who = Tips.basic.who_owner.format(
                owner=config.OWNER_UIN, display=self.display, alias_txt=_alias_txt
            )
        elif config.MAIN_USER_QQ and self.user_id == str(config.MAIN_USER_QQ):
            who = Tips.basic.who_main.format(
                main_qq=config.MAIN_USER_QQ,
                display=self.display,
                name=_name,
                alias_txt=_alias_txt,
            )
        else:
            who = Tips.basic.who_other.format(
                user_id=self.user_id,
                display=self.display,
                name=_name,
                alias_txt=_alias_txt,
            )
        self._add(Tips.basic.who_title, who)
        self._add(
            Tips.basic.time_how_title,
            Tips.basic.time_how,
        )

    def _letter(self):
        if not self._letter_fn:
            return
        letter = self._letter_fn()
        if letter:
            self._add(Tips.sections.letter_title, letter)

    def _persona(self):
        if self._persona_fn:
            self._add(Tips.sections.persona_title, self._persona_fn())

    def _manual(self):
        if not self._manual_fn:
            return
        manual = self._manual_fn()
        if manual:
            self._add(Tips.sections.manual_title, manual)

    def _rules(self):
        self._add(Tips.rules.title, Tips.rules.numbered())

    def _tools(self):
        self._add(Tips.tools.title, Tips.tools.summary)

    def _stickers(self):
        """表情包清单：编号 + 描述 + 她的备注（2026-11-21）。"""
        import stickers

        t = stickers.list_for_prompt()
        if t:
            self._add(Tips.sections.stickers_title, t)

    def _actions(self):
        self._add(
            Tips.sections.actions_title,
            actions.for_prompt() + Tips.sections.actions_hint,
        )

    def _system_events(self):
        self._add(Tips.sections.system_events_title, system_events.for_prompt())
        # 她的实际睡眠记录（2026-12-13 主人要求）
        try:
            import json as _json
            import time as _time

            sp = {}
            try:
                with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "sleep_plan.json"), encoding="utf-8") as _f:
                    sp = _json.load(_f) or {}
            except Exception:
                sp = {}
            if not sp.get("sleep_at") and not sp.get("wake_at"):
                return
            _now = _time.time()
            _start = float(sp.get("start") or 0)
            _end = float(sp.get("end") or 0)
            _fs = _time.strftime("%m-%d %H:%M", _time.localtime(_start)) if _start else "?"
            _fe = _time.strftime("%m-%d %H:%M", _time.localtime(_end)) if _end else "?"
            if _start <= _now < _end:
                txt = f"你现在正在睡（{_fs} 开始，预计 {_fe} 醒）"
            elif _now >= _end and _end:
                txt = f"你上次睡：{_fs} 开始，{_fe} 醒（已醒）"
            else:
                txt = f"你的作息：{sp.get('sleep_at') or '?'} 睡，{sp.get('wake_at') or '?'} 醒"
            self._add(Tips.sections.sleep_actual_title, txt)
        except Exception:
            pass

    def _mem_summaries(self):
        """压缩过的较早对话（2026-12-14 新记忆：每轮会话的概括，原文还留着）。"""
        try:
            import memories
        except Exception:
            return
        try:
            if self.kind == "group":
                txt = memories.summary_text(
                    self.peer_id,
                    memories.GROUP_CHAT_DETAIL,
                    token_cap=memories.GROUP_CHAT_TOKEN_CAP,
                )
                title = Tips.sections.mem_summary_title_group
            else:
                txt = memories.summary_text(
                    self.peer_id, memories.PRIVATE_DETAIL
                )
                title = Tips.sections.mem_summary_title_private.format(display=self.display)
            if txt:
                self._add(
                    title,
                    txt + Tips.sections.mem_summary_hint,
                )
        except Exception:
            pass

    def _mom(self):
        mom = mom_chat.for_prompt()
        if mom:
            self._add(Tips.sections.mom_title, mom)

    def _others(self):
        if not self.with_others:
            return
        try:
            import memories

            others = memories.others_context(self.user_id)
        except Exception as e:
            print(f"[ctx] others fail: {e}")
            others = ""
        if others:
            self._add(
                Tips.sections.others_title,
                others + Tips.sections.others_hint,
            )

    def _notes(self):
        sn = short_notes.for_prompt()
        if sn:
            self._add(Tips.sections.short_notes_title, sn)
        self._add(Tips.sections.promises_title, promises.for_prompt())
        self._add(Tips.sections.notes_title, notes.for_prompt())
        qp = qposts.for_prompt()
        if qp:
            self._add(Tips.sections.qzone_posts_title, qp + Tips.sections.qzone_posts_hint)

    def _today_material(self):
        """今天别人说过的话（给她当话题素材，2026-12-04）。"""
        try:
            from datetime import datetime

            import memory

            today = datetime.now().strftime("%Y-%m-%d")
            rows = []
            import memories as _memories

            for p_, j in memory.iter_people():
                _qq = str(j.get("qq") or "")
                if _memories.is_group(_qq):
                    continue  # 群聊不加入上下文（2026-12-14 主人：她想找可以自己查）
                name = str(j.get("name") or j.get("qq") or "")
                for m in (j.get("messages") or [])[-60:]:
                    if m.get("role") != "user":
                        continue
                    if not str(m.get("time") or "").startswith(today):
                        continue
                    t = str(m.get("text") or "").strip()
                    if not t or t.startswith("[CQ:"):
                        continue
                    rows.append((str(m.get("time") or ""), name, t[:60]))
            rows.sort()
            rows = rows[-12:]
            if rows:
                txt = "\n".join(f"- [{ts[11:16]}] {n}：{t}" for ts, n, t in rows)
                self._add(Tips.sections.today_material_title, txt)
        except Exception:
            pass

    def _news(self):
        """今天她看过的新闻（2026-12-11）。"""
        try:
            import news

            t = news.for_prompt()
            if t:
                self._add(Tips.sections.news_title, t)
        except Exception:
            pass

    def _sleep(self):
        """睡眠状态（2026-12-01）。"""
        try:
            from sleep import sleep_cycle

            t = sleep_cycle.text_for_prompt()
            if t:
                self._add(Tips.sections.sleep_title, t)
        except Exception:
            pass

    def _now(self):
        """最下面的当前时间：年月日、星期、时段、时分秒（2026-11-21 主人要求）。"""
        from datetime import datetime

        now = datetime.now()
        weekdays = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]
        wd = weekdays[now.weekday()]
        h = now.hour
        # 23 点算「晚上」，不算「深夜」（2026-12-08：她 23 点就催人睡觉，太早了）
        if h < 5:
            period = "凌晨"
        elif h < 8:
            period = "清晨"
        elif h < 11:
            period = "上午"
        elif h < 13:
            period = "中午"
        elif h < 17:
            period = "下午"
        elif h < 19:
            period = "傍晚"
        else:
            period = "晚上"

        # 今天还剩多久
        left_min = (24 * 60) - (h * 60 + now.minute)
        left_txt = f"{left_min // 60} 小时 {left_min % 60} 分钟" if left_min >= 60 else f"{left_min} 分钟"

        # 12 小时制 + 时段，括号里给 24 小时制（2026-12-09：
        # 之前写「下午 14 点」自相矛盾，她看糊涂了，把下午两点看成晚上十一点）
        h12 = now.hour % 12 or 12
        self._add(
            Tips.basic.now_title,
            Tips.basic.now.format(
                year=now.year,
                month=now.month,
                day=now.day,
                weekday=wd,
                period=period,
                h12=h12,
                minute=now.minute,
                second=now.second,
                h24=now.hour,
                left_txt=left_txt,
            ),
        )
        self._add(
            Tips.basic.now_about_title,
            Tips.basic.now_about,
        )


    def _recall(self):
        if not self._recall_fn:
            return
        try:
            recent = " ".join(str(m.get("text") or "") for m in memory.recent(self.user_id, 2))
            recalled = self._recall_fn(recent)
            if recalled:
                self._add(Tips.sections.recall_title, recalled)
        except Exception as e:
            print(f"[recall] auto fail: {e}")
