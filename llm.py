"""
llm.py —— DeepSeek 调用（支持 function calling，2026-11-13 大改）

- 普通对话：chat()
- 带工具：chat_with_tools()，模型返回 tool_calls，代码执行后回灌
- 图片：cache: 本地文件 或 URL → data URL
- 视频/动图：ffmpeg 抽帧
"""

import base64
import os
import time
import subprocess
import tempfile

import requests

from config import (
    API_KEY,
    API_URL,
    MODEL,
    THINKING,
    MAX_TOKENS,
    FFMPEG,
    VIDEO_MAX_SECONDS,
    VIDEO_FRAMES,
    VIDEO_COLUMNS,
    VIDEO_FRAME_WIDTH,
)


MAX_IMAGE_SIDE = 8192  # DeepSeek 限制：宽高各自最多 8192px（2026-11-24）


def _shrink_image(data, mime):
    """超过 8192px 的图先缩小（兜底用）。"""
    try:
        import io as _io

        from PIL import Image

        img = Image.open(_io.BytesIO(data))
        if max(img.size) <= MAX_IMAGE_SIDE:
            return data, mime
        img.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE))
        buf = _io.BytesIO()
        img.convert("RGB").save(buf, "JPEG", quality=85)
        return buf.getvalue(), "image/jpeg"
    except Exception:
        return data, mime


def _prepare_image(u):
    """返回 (data_url, note)。

    超大图（宽或高 > 8192）**裁剪中心一块**，并附一句「这是原图中间的一块」，
    而不是缩小——缩小会看不清细节，裁剪至少细节还在（2026-11-24 主人要求）。
    """
    try:
        import io as _io

        from PIL import Image

        if str(u).startswith("cache:"):
            with open(str(u)[6:], "rb") as f:
                data = f.read()
        else:
            r = requests.get(u, timeout=15)
            r.raise_for_status()
            data = r.content

        img = Image.open(_io.BytesIO(data))
        w, h = img.size
        if max(w, h) <= MAX_IMAGE_SIDE:
            return image_data_url(u), None

        cw = min(w, MAX_IMAGE_SIDE)
        ch = min(h, MAX_IMAGE_SIDE)
        left = (w - cw) // 2
        top = (h - ch) // 2
        cropped = img.crop((left, top, left + cw, top + ch))
        buf = _io.BytesIO()
        cropped.convert("RGB").save(buf, "JPEG", quality=88)
        b64 = base64.b64encode(buf.getvalue()).decode()
        return (
            f"data:image/jpeg;base64,{b64}",
            f"这张原图 {w}×{h} 很大，只给你看了中间 {cw}×{ch} 的一块",
        )
    except Exception:
        return image_data_url(u), None


def image_data_url(url, timeout=15):
    # 本地缓存（cache:<path>，2026-11-13）
    if str(url).startswith("cache:"):
        path = str(url)[6:]
        with open(path, "rb") as f:
            data = f.read()
        ext = os.path.splitext(path)[1].lower()
        mime = {".gif": "image/gif", ".png": "image/png", ".webp": "image/webp"}.get(ext, "image/jpeg")
        data, mime = _shrink_image(data, mime)
        return f"data:{mime};base64,{base64.b64encode(data).decode()}"
    r = requests.get(url, timeout=timeout)
    r.raise_for_status()
    mime = (r.headers.get("content-type") or "image/jpeg").split(";")[0]
    if not mime.startswith("image/"):
        mime = "image/jpeg"
    data, mime = _shrink_image(r.content, mime)
    return f"data:{mime};base64,{base64.b64encode(data).decode()}"


def video_contact_sheet(url, timeout=30):
    """视频/动图 → 抽帧拼成一张 PNG。"""
    if not FFMPEG or not os.path.exists(FFMPEG):
        return None
    try:
        if str(url).startswith("cache:"):
            with open(str(url)[6:], "rb") as f:
                data = f.read()
        else:
            r = requests.get(url, timeout=timeout)
            r.raise_for_status()
            data = r.content
        if not data:
            return None
        with tempfile.TemporaryDirectory() as d:
            inp = os.path.join(d, "in.bin")
            out = os.path.join(d, "sheet.png")
            with open(inp, "wb") as f:
                f.write(data)
            rows = max(1, (VIDEO_FRAMES + VIDEO_COLUMNS - 1) // VIDEO_COLUMNS)
            # GIF 短，用更密的 fps（2026-11-14：否则只抽到第一帧）
            fps = 8 if _is_gif(url) else 0.25
            vf = (
                f"fps={fps},scale={VIDEO_FRAME_WIDTH}:-2,"
                f"tile={VIDEO_COLUMNS}x{rows}:padding=4:margin=4"
            )
            subprocess.run(
                [FFMPEG, "-y", "-i", inp, "-t", str(VIDEO_MAX_SECONDS), "-vf", vf, "-frames:v", "1", out],
                capture_output=True,
                timeout=45,
            )
            if not os.path.exists(out):
                return None
            with open(out, "rb") as f:
                png = f.read()
            return "data:image/png;base64," + base64.b64encode(png).decode()
    except Exception as e:
        print(f"[{time.strftime('%H:%M:%S')}] [llm] video frame fail: {e}")
        return None


def _is_video(url):
    u = str(url).lower()
    return any(u.split("?")[0].endswith(ext) for ext in (".mp4", ".mov", ".mkv", ".webm", ".avi"))


def _is_gif(url):
    return ".gif" in str(url).lower().split("?")[0]


def build_messages(system, messages):
    """把内部消息格式转成 API 格式（支持 tool_calls / tool 结果）。"""
    out = [{"role": "system", "content": system}]
    for m in messages:
        role = m.get("role")
        if role == "tool":
            out.append(
                {
                    "role": "tool",
                    "tool_call_id": m.get("tool_call_id") or "",
                    "content": m.get("text") or "",
                }
            )
            continue
        if m.get("tool_calls"):
            out.append(
                {
                    "role": "assistant",
                    "content": m.get("text") or None,
                    "tool_calls": m["tool_calls"],
                }
            )
            continue
        imgs = m.get("images") or []
        if imgs:
            parts = []
            notes = []
            for u in imgs[:2]:
                try:
                    if _is_video(u) or _is_gif(u):
                        frame = video_contact_sheet(u)
                        if frame:
                            parts.append({"type": "image_url", "image_url": {"url": frame}})
                            notes.append("这是一张动图/视频的多帧拼图（按顺序从左到右、从上到下），不是单张静图")
                        continue
                    durl, note = _prepare_image(u)
                    if durl:
                        parts.append({"type": "image_url", "image_url": {"url": durl}})
                    if note:
                        notes.append(note)
                except Exception as e:
                    print(f"[{time.strftime('%H:%M:%S')}] [llm] image fail: {e}")
            parts.append({"type": "text", "text": m.get("text") or "[图片]"})
            if notes:
                parts.append({"type": "text", "text": "（" + "；".join(notes) + "）"})
            out.append({"role": "user", "content": parts})
        else:
            _txt = m.get("text")
            if not _txt:
                _txt = m.get("content")
            out.append({"role": role or "user", "content": _txt or ""})
    return out


def _post(body):
    return requests.post(
        API_URL,
        headers={"Authorization": f"Bearer {API_KEY}", "Content-Type": "application/json"},
        json=body,
        timeout=180,
    )


def chat(system, messages, max_tokens=MAX_TOKENS, thinking=THINKING):
    """普通对话（无工具）。"""
    if not API_KEY:
        return None, "DEEPSEEK_API_KEY 未配置"
    body = {
        "model": MODEL,
        "messages": build_messages(system, messages),
        "max_tokens": max_tokens,
        "stream": False,
        "thinking": {"type": "enabled" if thinking else "disabled"},
    }
    try:
        r = _post(body)
        j = r.json()
        if r.status_code != 200:
            return None, (j.get("error") or {}).get("message", f"HTTP {r.status_code}")
        text = (((j.get("choices") or [{}])[0].get("message") or {}).get("content") or "").strip()
        try:
            from cost import record as _cost

            _cost(j.get("usage"))
        except Exception:
            pass
        return (text or None), (None if text else "空回复")
    except Exception as e:
        return None, str(e)


def chat_result(system, messages, max_tokens=MAX_TOKENS, thinking=THINKING):
    """Result 版 chat（2026-11-21 用 rezult 试点）。

    返回 Ok(text) / Err(错误信息)，调用方用 .unwrap_or() 或 .is_err() 处理。
    """
    from rezult import Err, Ok

    text, err = chat(system, messages, max_tokens, thinking)
    if err or not text:
        return Err(err or "空回复")
    return Ok(text)


def chat_with_tools(system, messages, tools, max_tokens=MAX_TOKENS, thinking=THINKING):
    """带 function calling 的调用。

    返回 {"content": str, "tool_calls": [ {id, type, function:{name, arguments}} ]}
    或 {"error": "..."}。
    """
    if not API_KEY:
        return {"error": "DEEPSEEK_API_KEY 未配置"}
    body = {
        "model": MODEL,
        "messages": build_messages(system, messages),
        "max_tokens": max_tokens,
        "stream": False,
        "thinking": {"type": "enabled" if thinking else "disabled"},
        "tools": tools,
        "tool_choice": "auto",
    }
    try:
        r = _post(body)
        j = r.json()
        if r.status_code != 200:
            return {"error": (j.get("error") or {}).get("message", f"HTTP {r.status_code}")}
        try:
            from cost import record as _cost

            _cost(j.get("usage"))
        except Exception:
            pass
        msg = ((j.get("choices") or [{}])[0].get("message") or {})
        return {
            "content": (msg.get("content") or "").strip(),
            "tool_calls": msg.get("tool_calls") or [],
        }
    except Exception as e:
        return {"error": str(e)}


def compress(system, prompt, max_tokens=200):
    """压缩记忆用的单独调用（2026-12-14 主人：用另一个 key，不走主对话）。"""
    from config import COMPRESS_API_KEY, COMPRESS_MODEL

    if not COMPRESS_API_KEY:
        return None, "MOLLY_COMPRESS_API_KEY 未配置"
    body = {
        "model": COMPRESS_MODEL or MODEL,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": prompt},
        ],
        "max_tokens": max_tokens,
        "stream": False,
        "thinking": {"type": "disabled"},
    }
    try:
        r = requests.post(
            API_URL,
            headers={
                "Authorization": f"Bearer {COMPRESS_API_KEY}",
                "Content-Type": "application/json",
            },
            json=body,
            timeout=120,
        )
        j = r.json()
        if r.status_code != 200:
            return None, (j.get("error") or {}).get("message", f"HTTP {r.status_code}")
        text = (((j.get("choices") or [{}])[0].get("message") or {}).get("content") or "").strip()
        try:
            from cost import record as _cost

            _cost(j.get("usage"))
        except Exception:
            pass
        return (text or None), (None if text else "空回复")
    except Exception as e:
        return None, str(e)


def check_action(reply, tools_done=""):
    """语义检测：她这段话里有没有「说了要做/说做了」但还没真调用工具的动作。

    返回 True/False；调用失败返回 None（调用方可以退回关键词兜底）。
    用压缩 key（便宜），不占主对话。
    """
    try:
        from tips import Tips

        out, err = compress(
            Tips.hints.action_check_system,
            Tips.hints.action_check_prompt(reply, tools_done),
            max_tokens=16,
        )
        if err or not out:
            return None
        s = str(out).strip().upper()
        if s.startswith("YES") or s.startswith("是"):
            return True
        if s.startswith("NO") or s.startswith("否"):
            return False
        if "YES" in s[:12]:
            return True
        if "NO" in s[:12]:
            return False
        return None
    except Exception:
        return None
