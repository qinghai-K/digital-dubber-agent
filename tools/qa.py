from __future__ import annotations

import json
from pathlib import Path


def build_report(
    video_info: dict,
    script_info: dict,
    audio_info: dict,
    lipsync_info: dict,
    final_video: str | Path,
    warnings: list[str],
) -> dict:
    final_video = Path(final_video)
    checks = {
        "input_video_readable": bool(video_info.get("duration")),
        "script_non_empty": bool(script_info.get("script")),
        "audio_generated": Path(audio_info.get("audio_wav", "")).exists(),
        "lipsync_used": bool(lipsync_info.get("used")),
        "final_video_exists": final_video.exists(),
    }
    report = {
        "status": "ok" if checks["final_video_exists"] else "failed",
        "mode": "lipsync" if checks["lipsync_used"] else "fallback",
        "checks": checks,
        "video": video_info,
        "script": script_info,
        "audio": audio_info,
        "lipsync": lipsync_info,
        "final_video": str(final_video),
        "warnings": warnings,
    }
    return report


def write_report(report: dict, output_path: str | Path) -> str:
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return str(output_path)
