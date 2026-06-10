from __future__ import annotations

import re


def _clean(text: str) -> str:
    text = re.sub(r"\s+", "", text or "")
    text = text.replace("，。", "。").replace("。。", "。")
    return text.strip("，。；; ")


def _limit_for_duration(duration: float) -> tuple[int, int]:
    if duration <= 8:
        return 22, 34
    if duration <= 12:
        return 30, 45
    return 45, 65


def compress_script(text: str, max_chars: int) -> str:
    text = _clean(text)
    if len(text) <= max_chars:
        return text
    pieces = re.split(r"[，。；;、]", text)
    kept: list[str] = []
    total = 0
    for piece in pieces:
        piece = piece.strip()
        if not piece:
            continue
        if total + len(piece) > max_chars:
            continue
        kept.append(piece)
        total += len(piece)
    compressed = "，".join(kept) or text[:max_chars]
    return compressed[:max_chars].rstrip("，。；;、")


def generate_script(topic: str, video_duration: float) -> dict:
    min_chars, max_chars = _limit_for_duration(video_duration)
    topic = _clean(topic) or "介绍数字人离线配音智能体"
    base = (
        f"大家好，今天我展示{topic}。"
        "它能理解目标，生成台词和中文配音，调用口型同步工具，自动加字幕并导出成片。"
    )
    text = compress_script(base, max_chars)
    if len(text) < min_chars:
        extra = "整个流程离线完成，适合课堂展示。"
        text = compress_script(text + extra, max_chars)
    if not text.endswith("。"):
        text += "。"
    return {
        "script": text,
        "char_count": len(_clean(text)),
        "target_min_chars": min_chars,
        "target_max_chars": max_chars,
    }
