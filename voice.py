"""voice.py —— 语音转文字（2026-11-22，vosk 中文小模型）

收到 QQ 语音（CQ:record）时：
  1. 从消息里拿语音文件（url 或 NapCat 的 file）
  2. ffmpeg 转 16k 单声道 wav
  3. vosk 小中文模型识别
  4. 返回文字（失败返回空）

（faster-whisper 在 Python 3.14 上编译不了，改用 vosk；
  vosk 模型在 models/vosk-model-small-cn-0.22，约 42MB）
"""

import json
import os
import subprocess
import tempfile
import wave

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
MODEL_DIR = os.path.join(BASE_DIR, "models")
VOSK_MODEL = os.path.join(MODEL_DIR, "vosk-model-small-cn")

_MODEL = None


def _model():
    """懒加载 vosk 模型（常驻，约 100-150MB）。"""
    global _MODEL
    if _MODEL is None:
        from vosk import Model

        if not os.path.isdir(VOSK_MODEL):
            raise RuntimeError("vosk 模型不存在")
        _MODEL = Model(VOSK_MODEL)
    return _MODEL


def record_to_wav(file_name):
    """用 NapCat 的 get_record 把语音转成 wav（QQ 语音是 SILK，ffmpeg 转不了）。

    返回宿主机上的 wav 路径，失败返回 None。
    """
    import requests

    import config

    try:
        # NapCat 的 HTTP 固定在本机 3000（2026-11-22）
        base = "http://127.0.0.1:3000/"
        token = getattr(config, "ONEBOT_HTTP_TOKEN", "") or ""
        url = base.rstrip("/") + "/get_record"
        r = requests.post(
            url,
            json={"file": str(file_name), "out_format": "wav"},
            headers={"Authorization": f"Bearer {token}"} if token else {},
            timeout=30,
        )
        data = (r.json() or {}).get("data") or {}
        inner = str(data.get("file") or "")
        if not inner:
            return None
        # 容器内路径 → 宿主机路径
        host = inner.replace("/app/.config/QQ", "/opt/napcat/QQ")
        return host if os.path.exists(host) else None
    except Exception:
        return None


def download(url, timeout=20):
    """下载语音到临时文件，返回路径。"""
    import requests

    r = requests.get(url, timeout=timeout)
    r.raise_for_status()
    ext = ".amr"
    low = url.lower()
    for e in (".silk", ".amr", ".mp3", ".m4a", ".wav", ".ogg"):
        if e in low:
            ext = e
            break
    fd, path = tempfile.mkstemp(suffix=ext)
    with os.fdopen(fd, "wb") as f:
        f.write(r.content)
    return path


def to_wav(src):
    """转 16k 单声道 wav，返回路径或 None。"""
    dst = src + ".wav"
    try:
        r = subprocess.run(
            ["ffmpeg", "-y", "-i", src, "-ar", "16000", "-ac", "1", dst],
            capture_output=True,
            timeout=60,
        )
        if r.returncode != 0 or not os.path.exists(dst):
            return None
        return dst
    except Exception:
        return None


def transcribe(path):
    """识别一条语音，返回 (文字, 错误)。"""
    try:
        from vosk import KaldiRecognizer

        model = _model()
        # vosk 要 16k；get_record 出来常是 24k，先重采样（2026-11-22）
        try:
            import wave as _w

            with _w.open(str(path), "rb") as _wf:
                _rate = _wf.getframerate()
            if _rate != 16000:
                _dst = str(path) + ".16k.wav"
                subprocess.run(
                    ["ffmpeg", "-y", "-i", str(path), "-ar", "16000", "-ac", "1", _dst],
                    capture_output=True,
                    timeout=60,
                )
                if os.path.exists(_dst):
                    path = _dst
        except Exception:
            pass
        wf = wave.open(str(path), "rb")
        if wf.getnchannels() != 1 or wf.getsampwidth() != 2 or wf.getframerate() != 16000:
            wf.close()
            return "", "音频格式不对（需要 16k 单声道）"
        rec = KaldiRecognizer(model, wf.getframerate())
        rec.SetWords(False)
        while True:
            data = wf.readframes(4000)
            if not data:
                break
            rec.AcceptWaveform(data)
        wf.close()
        res = json.loads(rec.FinalResult() or "{}")
        text = str(res.get("text") or "").replace(" ", "").strip()
        return text, None
    except Exception as e:
        return "", f"{type(e).__name__}: {e}"


def from_cq_file(file_name, url=""):
    """从 CQ 里的 file/url 拿语音并转文字，返回 (文字, 错误)。"""
    src = None
    try:
        if file_name:
            wav = record_to_wav(file_name)
            if wav:
                return transcribe(wav)
        if url:
            src = download(url)
        elif file_name:
            candidates = [
                file_name,
                os.path.join("/opt/napcat/QQ", file_name),
                os.path.join("/opt/napcat", file_name),
            ]
            for c in candidates:
                if os.path.exists(c):
                    src = c
                    break
        if not src:
            return "", "拿不到语音文件"
        wav = to_wav(src)
        if not wav:
            return "", "ffmpeg 转码失败"
        return transcribe(wav)
    finally:
        for p in (src, (src + ".wav") if src else None):
            if p and str(p).startswith("/tmp"):
                try:
                    os.unlink(p)
                except Exception:
                    pass
