from __future__ import annotations

import shutil
import os
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from tools.ffmpeg_tool import compose_fallback
from tools.lipsync_runner import run_lipsync
from tools.qa import build_report, write_report
from tools.script_writer import compress_script, generate_script
from tools.subtitle import write_srt
from tools.tts import synthesize_speech
from tools.video_probe import probe_video


LogFn = Callable[[str, str], None]


def _strip_tts_control_from_script(text: str) -> str:
    control = os.getenv("MIMO_TTS_STYLE_TAGS", "").strip()
    if not control:
        return text

    variants = {
        control,
        f"（{control}）",
        f"({control})",
        f"[{control}]",
    }
    cleaned = text
    for variant in sorted(variants, key=len, reverse=True):
        if not variant:
            continue
        cleaned = cleaned.replace(variant, "")

    cleaned = re.sub(r"^[，,。；;：:\s]+", "", cleaned)
    return cleaned


@dataclass
class OrchestratorResult:
    script: str
    audio_path: str
    subtitle_path: str
    final_video_path: str
    qa_report_path: str
    mode: str
    logs: list[dict[str, Any]] = field(default_factory=list)
    decisions: list[dict[str, Any]] = field(default_factory=list)
    context: dict[str, Any] = field(default_factory=dict)


class BaseSubAgent:
    name = "BaseSubAgent"
    role = "专业子智能体"

    def _log(self, context: dict[str, Any], message: str, level: str = "INFO") -> None:
        agent_label = f"{self.name} {self.role}"
        item = {
            "time": datetime.now().strftime("%H:%M:%S"),
            "agent": self.name,
            "agent_label": agent_label,
            "level": level,
            "message": message,
        }
        context["logs"].append(item)
        emit = context.get("emit")
        if emit:
            emit(level, f"{agent_label}：{message}")

    def _decision(self, context: dict[str, Any], decision: str, reason: str, **extra: Any) -> None:
        context["decisions"].append(
            {
                "time": datetime.now().strftime("%H:%M:%S"),
                "agent": self.name,
                "decision": decision,
                "reason": reason,
                **extra,
            }
        )


class VideoAgent(BaseSubAgent):
    name = "VideoAgent"
    role = "视频检测智能体"

    def run(self, context: dict[str, Any]) -> None:
        try:
            video_path = Path(context["video_path"])
            self._log(context, f"开始读取人物视频并检测基础信息：{video_path}")
            if not video_path.exists():
                raise FileNotFoundError(f"Video file not found: {video_path}")

            video_info = probe_video(video_path)
            context["video_info"] = video_info
            warnings = list(video_info.get("warnings", []))
            context["warnings"].extend(warnings)

            duration = float(video_info.get("duration") or 0)
            if duration <= 0:
                self._decision(context, "video_rejected", "Video duration is unavailable or zero.", video_info=video_info)
                raise ValueError("Video inspection failed: duration is unavailable.")

            if warnings:
                self._decision(context, "video_accepted_with_warnings", "Video is usable but has quality warnings.", warnings=warnings)
                for warning in warnings:
                    self._log(context, f"视频可用，但检测到风险：{warning}", level="WARN")
            else:
                self._decision(context, "video_accepted", "Video duration and basic metadata are readable.", video_info=video_info)

            self._log(
                context,
                f"视频检测完成：时长 {duration:.2f} 秒，分辨率 {video_info.get('width')}x{video_info.get('height')}，帧率 {video_info.get('fps')}。",
            )
        except Exception as exc:
            self._log(context, f"视频检测失败：{exc}", level="ERROR")
            self._decision(context, "video_agent_failed", str(exc))
            raise


class ScriptVoiceAgent(BaseSubAgent):
    name = "ScriptVoiceAgent"
    role = "台词与配音智能体"

    def run(self, context: dict[str, Any]) -> None:
        try:
            self._log(context, "开始根据展示主题和视频时长规划台词，并准备调用 TTS 生成中文配音。")
            video_info = context["video_info"]
            video_duration = float(video_info.get("duration") or 10)

            if context.get("script_override"):
                self._log(context, "检测到用户手动台词，正在压缩到适合当前视频时长的长度。")
                generated = generate_script(context["topic"], video_duration)
                script = compress_script(str(context["script_override"]), generated["target_max_chars"])
                if not script.endswith("。"):
                    script += "。"
                script_info = {
                    **generated,
                    "script": script,
                    "char_count": len(script.strip("，。！？；; ")),
                }
                self._decision(
                    context,
                    "manual_script_used",
                    "User supplied script text; agent compressed it to fit the video duration if needed.",
                    char_count=script_info["char_count"],
                    target_max_chars=script_info["target_max_chars"],
                )
            else:
                self._log(context, "未提供手动台词，正在自动生成适合短视频展示的中文台词。")
                script_info = generate_script(context["topic"], video_duration)
                self._decision(
                    context,
                    "script_generated",
                    "Generated a short Chinese script based on topic and video duration.",
                    char_count=script_info["char_count"],
                    target_min_chars=script_info["target_min_chars"],
                    target_max_chars=script_info["target_max_chars"],
                )

            cleaned_script = _strip_tts_control_from_script(script_info["script"])
            if cleaned_script != script_info["script"]:
                script_info["script"] = cleaned_script
                script_info["char_count"] = len(cleaned_script.strip("，。！？；; "))
                self._log(context, "检测到音频控制标签误入台词正文，已从台词和字幕内容中移除。", level="WARN")
                self._decision(
                    context,
                    "tts_control_removed_from_script",
                    "Audio style controls are reserved for TTS prompting and should not appear in spoken script/subtitles.",
                )

            audio_info = synthesize_speech(script_info["script"], context["output_dir"])
            self._log(context, f"TTS 配音完成：使用 {audio_info['provider']}，音频时长 {audio_info['duration']:.2f} 秒。")

            audio_duration = float(audio_info.get("duration") or 0)
            compressed = False
            if video_duration and audio_duration > video_duration + 1.5:
                self._log(context, "检测到配音明显长于视频，正在压缩台词并重新生成配音。", level="WARN")
                max_chars = max(12, int(script_info["char_count"] * video_duration / audio_duration * 0.9))
                script_info["script"] = compress_script(script_info["script"], max_chars)
                if not script_info["script"].endswith("。"):
                    script_info["script"] += "。"
                script_info["char_count"] = len(script_info["script"].strip("，。！？；; "))
                audio_info = synthesize_speech(script_info["script"], context["output_dir"])
                audio_duration = float(audio_info.get("duration") or 0)
                compressed = True

            if compressed:
                self._decision(
                    context,
                    "script_compressed",
                    "Audio duration exceeded the video budget, so the script was shortened and synthesized again.",
                    audio_duration=audio_duration,
                    video_duration=video_duration,
                )
            else:
                self._decision(
                    context,
                    "script_kept",
                    "Generated script fit the video duration closely enough.",
                    audio_duration=audio_duration,
                    video_duration=video_duration,
                )

            if video_duration and audio_duration > video_duration + 1.5:
                warning = "配音仍然略长于视频；为了保证 Demo 流程完整，继续进入生产合成。"
                context["warnings"].append(warning)
                self._log(context, warning, level="WARN")
                self._decision(context, "audio_length_warning", warning, audio_duration=audio_duration, video_duration=video_duration)

            context["script_info"] = script_info
            context["audio_info"] = audio_info
            self._log(context, "台词与配音阶段完成，已产出台词文本和语音文件。")
        except Exception as exc:
            message = str(exc)
            if "Invalid API Key" in message or "401" in message or "invalid_key" in message:
                message = "MiMo API Key 无效或没有权限访问当前模型，请重新填写有效的 MIMO_API_KEY 后再试。"
            self._log(context, f"台词或配音生成失败：{message}", level="ERROR")
            self._decision(context, "script_voice_agent_failed", message)
            raise


class ProductionAgent(BaseSubAgent):
    name = "ProductionAgent"
    role = "生产合成智能体"

    def run(self, context: dict[str, Any]) -> None:
        try:
            self._log(context, "开始生成字幕，调用口型同步工具，并准备合成最终 MP4。")
            output_dir = Path(context["output_dir"])
            video_path = Path(context["video_path"])
            script = context["script_info"]["script"]
            audio_info = context["audio_info"]

            subtitle_path = write_srt(script, float(audio_info["duration"]), output_dir / "subtitle.srt")
            context["subtitle_path"] = subtitle_path
            self._decision(context, "subtitle_generated", "Subtitle was generated from the final script.", subtitle_path=subtitle_path)
            self._log(context, f"字幕文件已生成：{subtitle_path}")

            self._log(context, "正在调用本地口型同步 runner，尝试生成嘴型匹配的新视频。")
            lipsync_info = run_lipsync(video_path, audio_info["audio_wav"], output_dir / "lipsynced.mp4")
            context["lipsync_info"] = lipsync_info
            if lipsync_info.get("used"):
                self._decision(
                    context,
                    "lipsync_enabled",
                    "Lipsync runner returned a valid output video.",
                    engine=lipsync_info.get("engine"),
                )
                self._log(context, f"口型同步成功：{lipsync_info['message']}")
                source_video = Path(lipsync_info["output"])
                mode = "lipsync"
            else:
                self._decision(
                    context,
                    "fallback_enabled",
                    "Lipsync runner was unavailable or failed, so production uses original video with generated voice and subtitles.",
                    engine=lipsync_info.get("engine"),
                    message=lipsync_info.get("message"),
                )
                self._log(context, f"口型同步未启用或失败，进入降级合成：{lipsync_info['message']}", level="WARN")
                source_video = video_path
                mode = "fallback"

            final_path = output_dir / "final.mp4"
            if mode == "lipsync":
                self._log(context, "正在把口型同步视频、配音和字幕合成为最终成片。")
                compose_fallback(source_video, audio_info["audio_wav"], subtitle_path, final_path)
            else:
                self._log(context, "正在把原视频、配音和字幕合成为降级成片。")
                fallback_path = output_dir / "final_fallback.mp4"
                compose_fallback(source_video, audio_info["audio_wav"], subtitle_path, fallback_path)
                shutil.copyfile(fallback_path, final_path)

            context["mode"] = mode
            context["final_video_path"] = str(final_path)
            self._decision(
                context,
                "final_video_created",
                f"Final MP4 created in {mode} mode.",
                final_video_path=str(final_path),
            )
            self._log(context, f"生产合成完成，最终视频已输出：{final_path}")
        except Exception as exc:
            self._log(context, f"生产合成失败：{exc}", level="ERROR")
            self._decision(context, "production_agent_failed", str(exc))
            raise


class QAAgent(BaseSubAgent):
    name = "QAAgent"
    role = "质量检查智能体"

    def run(self, context: dict[str, Any]) -> None:
        try:
            self._log(context, "开始检查最终视频、音频、字幕和 QA 报告文件是否完整。")
            report = build_report(
                context["video_info"],
                context["script_info"],
                context["audio_info"],
                context.get("lipsync_info", {}),
                context["final_video_path"],
                context["warnings"],
            )

            checks = report.setdefault("checks", {})
            checks["subtitle_generated"] = Path(context.get("subtitle_path", "")).exists()
            checks["audio_mp3_generated"] = Path(context["audio_info"].get("audio_mp3", "")).exists()
            checks["qa_report_writable"] = True
            report["decisions"] = context["decisions"]

            qa_path = write_report(report, Path(context["output_dir"]) / "qa_report.json")
            context["qa_report"] = report
            context["qa_report_path"] = qa_path

            qa_passed = bool(checks.get("final_video_exists") and checks.get("audio_generated") and checks.get("subtitle_generated"))
            self._decision(
                context,
                "qa_passed" if qa_passed else "qa_warning",
                "Final video, audio, and subtitle files exist." if qa_passed else "One or more expected output files are missing.",
                checks=checks,
            )
            if qa_passed:
                self._log(context, f"质量检查通过，QA 报告已生成：{qa_path}")
            else:
                self._log(context, f"质量检查发现缺失项，QA 报告已生成：{qa_path}", level="WARN")
        except Exception as exc:
            self._log(context, f"质量检查失败：{exc}", level="ERROR")
            self._decision(context, "qa_agent_failed", str(exc))
            raise


class OrchestratorAgent:
    name = "OrchestratorAgent"
    role = "总控智能体"

    def __init__(self, project_dir: str | Path):
        self.project_dir = Path(project_dir)
        self.work_dir = self.project_dir / "work"
        self.output_dir = self.project_dir / "outputs"
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.sub_agents = [
            VideoAgent(),
            ScriptVoiceAgent(),
            ProductionAgent(),
            QAAgent(),
        ]

    def _clean_outputs(self, output_dir: Path) -> None:
        output_dir.mkdir(parents=True, exist_ok=True)
        for name in [
            "voice.mp3",
            "voice.wav",
            "subtitle.srt",
            "lipsynced.mp4",
            "final.mp4",
            "final_fallback.mp4",
            "qa_report.json",
            "mimo_request_preview.json",
            "_temp_mux.mp4",
        ]:
            (output_dir / name).unlink(missing_ok=True)

    def _log(self, context: dict[str, Any], message: str, level: str = "INFO") -> None:
        agent_label = f"{self.name} {self.role}"
        item = {
            "time": datetime.now().strftime("%H:%M:%S"),
            "agent": self.name,
            "agent_label": agent_label,
            "level": level,
            "message": message,
        }
        context["logs"].append(item)
        emit = context.get("emit")
        if emit:
            emit(level, f"{agent_label}：{message}")

    def _decision(self, context: dict[str, Any], decision: str, reason: str, **extra: Any) -> None:
        context["decisions"].append(
            {
                "time": datetime.now().strftime("%H:%M:%S"),
                "agent": self.name,
                "decision": decision,
                "reason": reason,
                **extra,
            }
        )

    def run(
        self,
        topic: str,
        input_video: str | Path | None = None,
        output_dir: str | Path | None = None,
        script_override: str | None = None,
        emit: LogFn | None = None,
    ) -> OrchestratorResult:
        output_dir_path = Path(output_dir) if output_dir else self.output_dir
        video_path = Path(input_video) if input_video else self.work_dir / "input_video.mp4"
        self._clean_outputs(output_dir_path)

        context: dict[str, Any] = {
            "project_dir": self.project_dir,
            "topic": topic,
            "video_path": video_path,
            "output_dir": output_dir_path,
            "script_override": script_override.strip() if script_override else "",
            "logs": [],
            "decisions": [],
            "warnings": [],
            "emit": emit,
        }

        self._log(context, "已接收用户主题、视频路径和输出目录，正在规划执行流程：视频检测 -> 台词与配音 -> 生产合成 -> 质量检查。")
        self._decision(
            context,
            "multi_agent_plan_selected",
            "A lightweight multi-agent pipeline is enough for this deterministic demo workflow.",
            agents=[agent.name for agent in self.sub_agents],
        )

        for agent in self.sub_agents:
            self._log(context, f"正在调度 {agent.name} {agent.role} 执行当前阶段。")
            agent.run(context)
            self._log(context, f"{agent.name} {agent.role} 已完成当前阶段。")

        self._decision(
            context,
            "orchestration_completed",
            "All four specialist agents finished and produced a QA report.",
            mode=context.get("mode"),
        )
        self._log(context, "全部子智能体执行完成，已得到最终视频和 QA 报告。")

        return OrchestratorResult(
            script=context["script_info"]["script"],
            audio_path=context["audio_info"]["audio_wav"],
            subtitle_path=context["subtitle_path"],
            final_video_path=context["final_video_path"],
            qa_report_path=context["qa_report_path"],
            mode=context["mode"],
            logs=context["logs"],
            decisions=context["decisions"],
            context={key: value for key, value in context.items() if key != "emit"},
        )
