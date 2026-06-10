from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import streamlit as st

from orchestrator import OrchestratorAgent
from tools.ffmpeg_tool import has_ffmpeg, has_ffprobe


PROJECT_DIR = Path(__file__).resolve().parent
WORK_DIR = PROJECT_DIR / "work"
OUTPUT_DIR = PROJECT_DIR / "outputs"
DEFAULT_VIDEO = WORK_DIR / "input_video.mp4"
MUSETALK_DIR = Path(r"D:\agent demo\MuseTalk")
MUSETALK_PYTHON = Path(r"D:\Anaconda\envs\MuseTalk\python.exe")


def configure_musetalk_defaults() -> bool:
    if not (MUSETALK_DIR.exists() and MUSETALK_PYTHON.exists()):
        return False
    os.environ.setdefault("LIPSYNC_ENGINE", "MuseTalk")
    os.environ.setdefault("LIPSYNC_TIMEOUT", "1800")
    os.environ.setdefault(
        "LIPSYNC_COMMAND",
        (
            f'"{MUSETALK_PYTHON}" '
            f'"{PROJECT_DIR / "tools" / "musetalk_adapter.py"}" '
            f'--musetalk-dir "{MUSETALK_DIR}" '
            '--video "{video}" '
            '--audio "{audio}" '
            '--output "{output}" '
            '--batch-size 2'
        ),
    )
    return True


WORK_DIR.mkdir(exist_ok=True)
OUTPUT_DIR.mkdir(exist_ok=True)
musetalk_ready = configure_musetalk_defaults()

st.set_page_config(page_title="Digital Dubber Agent", layout="wide")
st.title("Digital Dubber Agent / 数字人配音导演智能体")
st.caption("1 个总控智能体 + 4 个专业子智能体 + 多工具调用的离线数字人配音系统")

with st.sidebar:
    st.header("环境状态")
    st.write(f"ffmpeg：{'可用' if has_ffmpeg() else '不可用'}")
    st.write(f"ffprobe：{'可用' if has_ffprobe() else '不可用或使用降级探测'}")
    st.write(f"MuseTalk：{'已接通，默认 bbox_shift=8' if musetalk_ready else '未检测到本地环境，将降级合成'}")
    st.divider()
    st.write("Agent 架构")
    st.markdown(
        "- OrchestratorAgent 总控智能体\n"
        "- VideoAgent 视频检测\n"
        "- ScriptVoiceAgent 台词与配音\n"
        "- ProductionAgent 口型、字幕与合成\n"
        "- QAAgent 质量检查"
    )

left, right = st.columns([0.95, 1.05], gap="large")

with left:
    st.subheader("1. 视频素材")
    uploaded = st.file_uploader("上传单人正脸 MP4，或直接使用 work/input_video.mp4", type=["mp4"])
    if uploaded:
        with DEFAULT_VIDEO.open("wb") as f:
            f.write(uploaded.read())
        st.success(f"已保存到 {DEFAULT_VIDEO}")

    if DEFAULT_VIDEO.exists():
        st.video(str(DEFAULT_VIDEO))
    else:
        st.warning("请上传 MP4，或把人物视频放到 work/input_video.mp4。")

with right:
    st.subheader("2. 主题与台词")
    script_mode = st.radio("台词模式", ["自动生成台词", "手动输入台词"], horizontal=True)
    topic = st.text_area(
        "展示主题",
        value="",
        placeholder="例如：讲述 AI 科技发展，突出人工智能正在提升效率、激发创新，并改变未来生活。",
        height=90,
    )
    manual_script = ""
    if script_mode == "手动输入台词":
        manual_script = st.text_area(
            "手动台词",
            value="",
            placeholder="例如：人工智能正在加速科技发展。它提升效率，激发创新，也让未来生活更加智能、便捷。",
            height=110,
        )

st.subheader("3. TTS 与导演模式")
if "director_mode_enabled" not in st.session_state:
    st.session_state.director_mode_enabled = False

tts_col, director_col = st.columns([1, 1])
with tts_col:
    tts_provider = st.selectbox("TTS 提供方", ["MiMo-V2.5-TTS", "OpenAI TTS", "edge-tts / fallback"])
with director_col:
    if st.button(
        "启动 MiMo 导演模式" if not st.session_state.director_mode_enabled else "MiMo 导演模式已启动",
        disabled=st.session_state.director_mode_enabled,
        use_container_width=True,
    ):
        st.session_state.director_mode_enabled = True

voice = "冰糖"
style_tags = ""
director_role = ""
director_scene = ""
director_guidance = ""
mimo_key = ""

if st.session_state.director_mode_enabled:
    st.info("MiMo 导演模式已启动。下面的角色、场景和指导会作为导演提示写入 MiMo-V2.5-TTS。")
    tts_provider = "MiMo-V2.5-TTS"
    tts_detail_col, voice_col, tag_col = st.columns([1, 0.9, 1.4])
    with tts_detail_col:
        mimo_key = st.text_input(
            "MiMo API Key",
            value="",
            type="password",
            placeholder="可留空，系统会读取环境变量 MIMO_API_KEY",
        )
    with voice_col:
        voice = st.selectbox("MiMo 预置音色", ["冰糖", "茉莉", "苏打", "白桦", "mimo_default", "Mia", "Chloe", "Milo", "Dean"])
    with tag_col:
        style_tags = st.text_input(
            "音频标签控制",
            value="",
            placeholder="例如：语速平缓，语气亲和，轻声讲述",
            help="会放在 assistant content 开头，例如：（磁性 严肃）",
        )

    col_role, col_scene, col_guidance = st.columns(3)
    with col_role:
        director_role = st.text_area(
            "【角色】",
            value="",
            placeholder="例如：一位亲切专业的虚拟带货主播，表达清晰自然，语气轻松不夸张。",
            height=120,
        )
    with col_scene:
        director_scene = st.text_area(
            "【场景】",
            value="",
            placeholder="例如：正在直播间向观众介绍一款实用好物，背景安静，画面干净。",
            height=120,
        )
    with col_guidance:
        director_guidance = st.text_area(
            "【指导】",
            value="",
            placeholder="例如：语速中等偏缓，停顿自然；关键词略微上扬，整体保持亲和、有信任感。",
            height=120,
        )

run = st.button("一键生成配音成片", type="primary", disabled=not DEFAULT_VIDEO.exists(), use_container_width=True)

if "logs" not in st.session_state:
    st.session_state.logs = []


def emit(level: str, message: str) -> None:
    st.session_state.logs.append({"level": level, "message": message})


if run:
    st.session_state.logs = []

    if tts_provider == "MiMo-V2.5-TTS":
        if mimo_key:
            os.environ["MIMO_API_KEY"] = mimo_key.strip()
        if not os.environ.get("MIMO_API_KEY"):
            st.error("已选择 MiMo-V2.5-TTS，但当前没有 MIMO_API_KEY。请在输入框填写 MiMo API Key，或先设置环境变量 MIMO_API_KEY。")
            st.stop()
        os.environ["TTS_PROVIDER"] = "mimo"
        os.environ["MIMO_TTS_MODEL"] = "mimo-v2.5-tts"
        os.environ["MIMO_BASE_URL"] = "https://api.xiaomimimo.com/v1"
        os.environ["MIMO_TTS_VOICE"] = voice
        os.environ["MIMO_TTS_STYLE_TAGS"] = style_tags
        os.environ["MIMO_TTS_DIRECTOR_ROLE"] = director_role
        os.environ["MIMO_TTS_DIRECTOR_SCENE"] = director_scene
        os.environ["MIMO_TTS_DIRECTOR_GUIDANCE"] = director_guidance
    elif tts_provider == "OpenAI TTS":
        os.environ["TTS_PROVIDER"] = "openai"
        os.environ.pop("MIMO_API_KEY", None)
    else:
        os.environ["TTS_PROVIDER"] = "edge-tts"
        os.environ.pop("MIMO_API_KEY", None)
        os.environ.pop("OPENAI_API_KEY", None)

    agent = OrchestratorAgent(PROJECT_DIR)
    try:
        with st.status("多智能体正在协作执行...", expanded=True) as status:
            placeholder = st.empty()

            def ui_emit(level: str, message: str) -> None:
                emit(level, message)
                lines = [f"[{item['level']}] {item['message']}" for item in st.session_state.logs]
                placeholder.code("\n".join(lines), language="text")

            result = agent.run(
                topic=topic,
                input_video=DEFAULT_VIDEO,
                output_dir=OUTPUT_DIR,
                script_override=manual_script if script_mode == "手动输入台词" else None,
                emit=ui_emit,
            )
            status.update(label="生成完成", state="complete")

        desktop_copy = Path.home() / "Desktop" / "digital_dubber_streamlit_final.mp4"
        shutil.copyfile(result.final_video_path, desktop_copy)

        if result.mode == "fallback":
            st.warning("口型模型未接通或执行失败，当前为降级成片：原视频 + 新配音 + 字幕。")
        else:
            st.success("已使用本地口型同步模型输出成片。")

        st.subheader("智能体执行日志")
        st.code(
            "\n".join([f"[{x['time']}] [{x['level']}] {x.get('agent_label', x['agent'])}：{x['message']}" for x in result.logs]),
            language="text",
        )

        st.subheader("智能体决策记录")
        st.dataframe(result.decisions, use_container_width=True)

        media_col, report_col = st.columns([1, 1], gap="large")
        with media_col:
            st.subheader("生成台词")
            st.write(result.script)
            st.subheader("配音")
            st.audio(result.audio_path)
            mimo_preview_path = OUTPUT_DIR / "mimo_request_preview.json"
            if mimo_preview_path.exists():
                with open(mimo_preview_path, "r", encoding="utf-8") as f:
                    mimo_preview = json.load(f)
                    st.subheader("MiMo 导演请求预览")
                    st.json(
                        {
                            "provider": mimo_preview.get("provider"),
                            "model": mimo_preview.get("model"),
                            "audio": mimo_preview.get("audio"),
                            "director_prompt": mimo_preview.get("director_prompt"),
                            "control_tags": mimo_preview.get("control_tags"),
                            "spoken_text": mimo_preview.get("spoken_text"),
                            "api_key_included": False,
                        }
                    )
            else:
                st.caption("本次未生成 MiMo 请求预览，说明当前没有走 MiMo-V2.5-TTS 导演请求。")
        with report_col:
            st.subheader("最终视频")
            st.video(result.final_video_path)
            with open(result.final_video_path, "rb") as f:
                st.download_button("下载最终 MP4", f, file_name="digital_dubber_final.mp4", mime="video/mp4")
            st.caption(f"桌面副本：{desktop_copy}")

        with open(result.qa_report_path, "r", encoding="utf-8") as f:
            st.subheader("QA 报告")
            st.json(json.load(f))
    except Exception as exc:
        error_message = str(exc)
        if "Invalid API Key" in error_message or "401" in error_message or "invalid_key" in error_message:
            error_message = "MiMo API Key 无效或没有权限访问当前模型。请重新填写有效的 MiMo API Key，或临时切换到 edge-tts / fallback。"
        st.error(f"执行失败：{error_message}")
