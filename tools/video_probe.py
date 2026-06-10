from __future__ import annotations

from pathlib import Path

from .ffmpeg_tool import probe_media


def probe_video(video_path: str | Path) -> dict:
    info = probe_media(video_path)
    duration = float(info.get("duration") or 0)
    warnings: list[str] = []
    if duration <= 0:
        warnings.append("无法读取视频时长，请检查文件是否为有效 MP4。")
    elif duration < 5:
        warnings.append("视频短于 5 秒，台词会被压缩到很短。")
    elif duration > 15:
        warnings.append("视频长于 15 秒，第一版 Demo 更适合 5-15 秒短视频。")
    if not info.get("width") or not info.get("height"):
        warnings.append("未读取到分辨率信息，仍会尝试继续处理。")
    return {**info, "warnings": warnings}
