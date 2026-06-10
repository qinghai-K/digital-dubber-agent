from __future__ import annotations

import shutil
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable

from tools.ffmpeg_tool import compose_fallback
from tools.lipsync_runner import run_lipsync
from tools.qa import build_report, write_report
from tools.script_writer import compress_script, generate_script
from tools.subtitle import write_srt
from tools.tts import synthesize_speech
from tools.video_probe import probe_video


LogFn = Callable[[str, str], None]


@dataclass
class AgentResult:
    script: str
    audio_path: str
    subtitle_path: str
    final_video_path: str
    qa_report_path: str
    mode: str
    logs: list[dict] = field(default_factory=list)


class DigitalDubberAgent:
    def __init__(self, project_dir: str | Path):
        self.project_dir = Path(project_dir)
        self.work_dir = self.project_dir / "work"
        self.output_dir = self.project_dir / "outputs"
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def _log(self, logs: list[dict], message: str, level: str = "INFO", emit: LogFn | None = None) -> None:
        item = {
            "time": datetime.now().strftime("%H:%M:%S"),
            "level": level,
            "message": message,
        }
        logs.append(item)
        if emit:
            emit(level, message)

    def _clean_outputs(self) -> None:
        self.output_dir.mkdir(parents=True, exist_ok=True)
        for name in [
            "voice.mp3",
            "voice.wav",
            "subtitle.srt",
            "lipsynced.mp4",
            "final.mp4",
            "final_fallback.mp4",
            "qa_report.json",
            "_temp_mux.mp4",
        ]:
            (self.output_dir / name).unlink(missing_ok=True)

    def run(self, topic: str, input_video: str | Path | None = None, emit: LogFn | None = None) -> AgentResult:
        logs: list[dict] = []
        self._clean_outputs()

        video_path = Path(input_video) if input_video else self.work_dir / "input_video.mp4"
        if not video_path.exists():
            raise FileNotFoundError(f"未找到视频文件：{video_path}")

        self._log(logs, "Agent 收到任务，开始规划：检测视频 -> 生成台词 -> TTS -> 字幕 -> 口型同步 -> 合成 -> QA。", emit=emit)
        self._log(logs, f"读取人物视频：{video_path}", emit=emit)
        video_info = probe_video(video_path)
        self._log(
            logs,
            f"视频检测完成：时长 {video_info.get('duration'):.2f}s，分辨率 {video_info.get('width')}x{video_info.get('height')}，FPS {video_info.get('fps')}。",
            emit=emit,
        )
        warnings = list(video_info.get("warnings", []))
        for warning in warnings:
            self._log(logs, warning, level="WARN", emit=emit)

        self._log(logs, "根据主题和视频时长生成中文短台词。", emit=emit)
        script_info = generate_script(topic, float(video_info.get("duration") or 10))
        self._log(
            logs,
            f"台词生成完成：{script_info['char_count']} 个中文字，目标范围 {script_info['target_min_chars']}-{script_info['target_max_chars']}。",
            emit=emit,
        )

        self._log(logs, "调用 TTS 生成中文配音。", emit=emit)
        audio_info = synthesize_speech(script_info["script"], self.output_dir)
        self._log(logs, f"TTS 完成：{audio_info['provider']}，音频时长 {audio_info['duration']:.2f}s。", emit=emit)

        video_duration = float(video_info.get("duration") or 0)
        audio_duration = float(audio_info.get("duration") or 0)
        if video_duration and audio_duration > video_duration + 1.5:
            self._log(logs, "音频明显长于视频，Agent 自动压缩台词并重新配音。", level="WARN", emit=emit)
            max_chars = max(12, int(script_info["char_count"] * video_duration / audio_duration * 0.9))
            script_info["script"] = compress_script(script_info["script"], max_chars)
            if not script_info["script"].endswith("。"):
                script_info["script"] += "。"
            script_info["char_count"] = len(script_info["script"].strip("，。！？；; "))
            audio_info = synthesize_speech(script_info["script"], self.output_dir)
            self._log(logs, f"重新 TTS 完成：音频时长 {audio_info['duration']:.2f}s。", emit=emit)
            if video_duration and float(audio_info["duration"]) > video_duration + 1.5:
                msg = "音频仍长于视频，建议换更短主题或使用 10-15 秒素材。当前继续生成可展示成片。"
                warnings.append(msg)
                self._log(logs, msg, level="WARN", emit=emit)

        self._log(logs, "生成 SRT 字幕文件。", emit=emit)
        subtitle_path = write_srt(script_info["script"], float(audio_info["duration"]), self.output_dir / "subtitle.srt")
        self._log(logs, f"字幕已输出：{subtitle_path}", emit=emit)

        self._log(logs, "尝试调用本地口型同步 runner。", emit=emit)
        lipsync_info = run_lipsync(video_path, audio_info["audio_wav"], self.output_dir / "lipsynced.mp4")
        level = "INFO" if lipsync_info.get("used") else "WARN"
        self._log(logs, lipsync_info["message"], level=level, emit=emit)

        final_path = self.output_dir / "final.mp4"
        if lipsync_info.get("used"):
            self._log(logs, "口型同步可用，合成字幕版最终视频。", emit=emit)
            compose_fallback(lipsync_info["output"], audio_info["audio_wav"], subtitle_path, final_path)
            mode = "lipsync"
        else:
            fallback_path = self.output_dir / "final_fallback.mp4"
            self._log(logs, "进入降级流程：原视频 + 新配音 + 字幕，输出可展示成片。", level="WARN", emit=emit)
            compose_fallback(video_path, audio_info["audio_wav"], subtitle_path, fallback_path)
            shutil.copyfile(fallback_path, final_path)
            mode = "fallback"

        self._log(logs, "执行质量检查并生成 qa_report.json。", emit=emit)
        report = build_report(video_info, script_info, audio_info, lipsync_info, final_path, warnings)
        qa_path = write_report(report, self.output_dir / "qa_report.json")
        self._log(logs, f"任务完成：最终视频 {final_path}", emit=emit)

        return AgentResult(
            script=script_info["script"],
            audio_path=audio_info["audio_wav"],
            subtitle_path=subtitle_path,
            final_video_path=str(final_path),
            qa_report_path=qa_path,
            mode=mode,
            logs=logs,
        )
