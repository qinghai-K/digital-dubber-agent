from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any


class FFmpegError(RuntimeError):
    pass


def _imageio_exe(kind: str) -> str | None:
    try:
        import imageio_ffmpeg

        if kind == "ffmpeg":
            return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None
    return None


def ffmpeg_exe() -> str:
    configured = os.getenv("FFMPEG_BIN")
    if configured:
        return configured
    found = shutil.which("ffmpeg")
    if found:
        return found
    bundled = _imageio_exe("ffmpeg")
    if bundled:
        return bundled
    return "ffmpeg"


def ffprobe_exe() -> str:
    configured = os.getenv("FFPROBE_BIN")
    if configured:
        return configured
    found = shutil.which("ffprobe")
    if found:
        return found
    return "ffprobe"


def run_command(args: list[str], timeout: int = 180) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(
        args,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    if proc.returncode != 0:
        raise FFmpegError((proc.stderr or proc.stdout or "command failed").strip())
    return proc


def ensure_parent(path: str | Path) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)


def has_ffmpeg() -> bool:
    try:
        run_command([ffmpeg_exe(), "-version"], timeout=20)
        return True
    except Exception:
        return False


def has_ffprobe() -> bool:
    try:
        run_command([ffprobe_exe(), "-version"], timeout=20)
        return True
    except Exception:
        return False


def _probe_json(path: str | Path) -> dict[str, Any]:
    try:
        proc = run_command(
            [
                ffprobe_exe(),
                "-v",
                "error",
                "-print_format",
                "json",
                "-show_format",
                "-show_streams",
                str(path),
            ],
            timeout=60,
        )
    except Exception:
        # imageio-ffmpeg ships ffmpeg only. Fall back to ffmpeg stderr parsing for duration.
        proc = subprocess.run(
            [ffmpeg_exe(), "-i", str(path), "-f", "null", "-"],
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )
        return {"_ffmpeg_stderr": proc.stderr or ""}
    return json.loads(proc.stdout)


def probe_media(path: str | Path) -> dict[str, Any]:
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(path)

    data = _probe_json(path)
    if "_ffmpeg_stderr" in data:
        import re

        stderr = data["_ffmpeg_stderr"]
        duration = 0.0
        match = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", stderr)
        if match:
            h, m, s = match.groups()
            duration = int(h) * 3600 + int(m) * 60 + float(s)
        width = height = fps = None
        video_match = re.search(r"Video:.*?,\s*(\d{2,5})x(\d{2,5})[,\s]", stderr)
        if video_match:
            width, height = int(video_match.group(1)), int(video_match.group(2))
        fps_match = re.search(r"(\d+(?:\.\d+)?)\s*fps", stderr)
        if fps_match:
            fps = float(fps_match.group(1))
        return {
            "path": str(path),
            "duration": duration,
            "width": width,
            "height": height,
            "fps": fps,
            "has_audio": "Audio:" in stderr,
        }

    streams = data.get("streams", [])
    video_stream = next((s for s in streams if s.get("codec_type") == "video"), {})
    audio_stream = next((s for s in streams if s.get("codec_type") == "audio"), {})
    duration = float(data.get("format", {}).get("duration") or video_stream.get("duration") or 0)
    fps = None
    rate = video_stream.get("avg_frame_rate") or video_stream.get("r_frame_rate")
    if rate and rate != "0/0":
        num, den = rate.split("/")
        if float(den) != 0:
            fps = round(float(num) / float(den), 3)
    return {
        "path": str(path),
        "duration": duration,
        "width": video_stream.get("width"),
        "height": video_stream.get("height"),
        "fps": fps,
        "has_audio": bool(audio_stream),
    }


def audio_duration(path: str | Path) -> float:
    return float(probe_media(path).get("duration") or 0)


def convert_to_wav(input_audio: str | Path, output_wav: str | Path) -> None:
    ensure_parent(output_wav)
    run_command(
        [
            ffmpeg_exe(),
            "-y",
            "-i",
            str(input_audio),
            "-ac",
            "1",
            "-ar",
            "16000",
            str(output_wav),
        ],
        timeout=120,
    )


def mux_video_audio(video_path: str | Path, audio_path: str | Path, output_path: str | Path) -> None:
    ensure_parent(output_path)
    run_command(
        [
            ffmpeg_exe(),
            "-y",
            "-i",
            str(video_path),
            "-i",
            str(audio_path),
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-shortest",
            str(output_path),
        ],
        timeout=180,
    )


def burn_subtitles(video_path: str | Path, subtitle_path: str | Path, output_path: str | Path) -> None:
    ensure_parent(output_path)
    subtitle = Path(subtitle_path).resolve().as_posix().replace(":", "\\:")
    vf = f"subtitles='{subtitle}':force_style='FontName=Microsoft YaHei,FontSize=18,Outline=1,Shadow=0,Alignment=2'"
    run_command(
        [
            ffmpeg_exe(),
            "-y",
            "-i",
            str(video_path),
            "-vf",
            vf,
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "20",
            "-c:a",
            "copy",
            str(output_path),
        ],
        timeout=240,
    )


def compose_fallback(video_path: str | Path, audio_path: str | Path, subtitle_path: str | Path, output_path: str | Path) -> None:
    temp = Path(output_path).with_name("_temp_mux.mp4")
    mux_video_audio(video_path, audio_path, temp)
    try:
        burn_subtitles(temp, subtitle_path, output_path)
    finally:
        temp.unlink(missing_ok=True)
