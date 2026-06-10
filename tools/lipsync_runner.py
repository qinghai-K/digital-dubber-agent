from __future__ import annotations

import os
import shlex
import shutil
import subprocess
from pathlib import Path


def _format_command(template: str, video: Path, audio: Path, output: Path) -> list[str]:
    command = template.format(video=str(video), audio=str(audio), output=str(output))
    return shlex.split(command)


def run_lipsync(video_path: str | Path, audio_path: str | Path, output_path: str | Path) -> dict:
    video_path = Path(video_path)
    audio_path = Path(audio_path)
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    command_template = os.getenv("LIPSYNC_COMMAND", "").strip()
    engine = os.getenv("LIPSYNC_ENGINE", "none").strip() or "none"
    if not command_template:
        return {
            "available": False,
            "engine": engine,
            "used": False,
            "output": None,
            "message": "未配置 LIPSYNC_COMMAND，跳过口型模型，进入降级合成。",
        }

    try:
        args = _format_command(command_template, video_path, audio_path, output_path)
        proc = subprocess.run(
            args,
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=int(os.getenv("LIPSYNC_TIMEOUT", "900")),
        )
        if proc.returncode != 0:
            return {
                "available": True,
                "engine": engine,
                "used": False,
                "output": None,
                "message": f"口型同步命令失败：{(proc.stderr or proc.stdout).strip()[:600]}",
            }
        if not output_path.exists():
            return {
                "available": True,
                "engine": engine,
                "used": False,
                "output": None,
                "message": "口型同步命令完成，但没有生成目标视频。",
            }
        return {
            "available": True,
            "engine": engine,
            "used": True,
            "output": str(output_path),
            "message": f"已调用 {engine} 生成口型同步视频。",
        }
    except Exception as exc:
        return {
            "available": bool(shutil.which(command_template.split()[0] if command_template else "")),
            "engine": engine,
            "used": False,
            "output": None,
            "message": f"口型同步异常：{exc}",
        }
