from __future__ import annotations

from pathlib import Path


def _fmt(seconds: float) -> str:
    seconds = max(0.0, seconds)
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = int(seconds % 60)
    ms = int(round((seconds - int(seconds)) * 1000))
    return f"{h:02}:{m:02}:{s:02},{ms:03}"


def split_subtitles(text: str, duration: float) -> list[tuple[float, float, str]]:
    text = text.strip()
    if not text:
        return []
    chunks: list[str] = []
    current = ""
    for ch in text:
        current += ch
        if ch in "，。！？；" or len(current) >= 16:
            chunks.append(current.strip("，"))
            current = ""
    if current:
        chunks.append(current.strip("，"))
    chunks = [c for c in chunks if c]
    total_chars = sum(len(c) for c in chunks) or 1
    cursor = 0.0
    segments = []
    for chunk in chunks:
        seg_duration = max(1.0, duration * len(chunk) / total_chars)
        start = cursor
        end = min(duration, start + seg_duration)
        segments.append((start, end, chunk))
        cursor = end
    if segments:
        start, _, chunk = segments[-1]
        segments[-1] = (start, max(start + 0.8, duration), chunk)
    return segments


def write_srt(text: str, duration: float, output_path: str | Path) -> str:
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    segments = split_subtitles(text, duration)
    lines: list[str] = []
    for idx, (start, end, chunk) in enumerate(segments, 1):
        lines.extend([str(idx), f"{_fmt(start)} --> {_fmt(end)}", chunk, ""])
    output_path.write_text("\n".join(lines), encoding="utf-8")
    return str(output_path)
