# Digital Dubber Agent

数字人配音导演智能体，一个本地运行的 Streamlit Demo。

它做的事情很直接：给一段单人短视频，输入展示主题或直接写好台词，系统会生成中文配音、字幕、口型同步视频，并把最终 MP4 放到 `outputs/`。页面上会展示每一步的智能体日志，方便演示“它在规划和调用工具”，而不是只跑了一个 TTS。

## 当前范围

- 单人短视频，建议 5-15 秒
- 中文配音
- 正脸或轻微侧脸，嘴部无遮挡效果最好
- 离线生成，不做实时对话
- 不做声音克隆
- 口型同步优先接本地 MuseTalk，接不上时自动降级为“原视频 + 配音 + 字幕”

## 架构

项目现在是一个轻量多智能体结构：

- `OrchestratorAgent`：总控智能体，维护统一 `context`、执行日志和决策记录
- `VideoAgent`：视频检测，读取时长、分辨率、帧率和基础可用性
- `ScriptVoiceAgent`：台词与配音，生成或压缩台词，然后调用 TTS
- `ProductionAgent`：生产合成，生成字幕、调用口型同步、失败时降级合成
- `QAAgent`：质量检查，确认最终视频、音频、字幕和报告是否存在

底层工具都放在 `tools/`：

- `video_probe.py`
- `script_writer.py`
- `tts.py`
- `subtitle.py`
- `lipsync_runner.py`
- `musetalk_adapter.py`
- `ffmpeg_tool.py`
- `qa.py`

## 安装

建议使用 Python 3.10 或 3.11。

```powershell
cd "D:\agent demo\digital-dubber-agent"
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
```

项目依赖 `ffmpeg/ffprobe`。如果系统没有安装，代码会优先尝试使用 `imageio-ffmpeg` 提供的 ffmpeg；如果视频检测或合成失败，再单独安装 ffmpeg。

## 运行

```powershell
streamlit run app.py
```

打开页面后，可以上传视频，也可以把视频放到：

```text
work/input_video.mp4
```

生成结果会放在：

```text
outputs/
```

常见输出包括：

- `voice.wav`：TTS 配音
- `subtitle.srt`：字幕
- `lipsynced.mp4`：口型同步结果
- `final.mp4`：最终成片
- `qa_report.json`：质量检查报告

## TTS 配置

页面里可以选择 TTS 来源。当前支持：

- MiMo `mimo-v2.5-tts`
- OpenAI TTS
- edge-tts
- 自定义 TTS HTTP 接口

### MiMo

MiMo 支持导演模式和音频标签控制。可以在页面里填 API Key，也可以用环境变量：

```powershell
$env:MIMO_API_KEY="your-mimo-api-key"
$env:MIMO_BASE_URL="https://api.xiaomimimo.com/v1"
$env:MIMO_TTS_MODEL="mimo-v2.5-tts"
streamlit run app.py
```

导演模式里的“角色、场景、指导”和“音频标签控制”会真实传给 TTS 调用。项目会在 `outputs/mimo_request_preview.json` 里保存一次脱敏后的请求预览，方便展示和排查；API Key 不会写进去。

### OpenAI

```powershell
$env:OPENAI_API_KEY="your-openai-api-key"
streamlit run app.py
```

### edge-tts

没有配置 MiMo 或 OpenAI 时，可以用 edge-tts 跑通完整流程。它不支持 MiMo 那种导演模式，但适合兜底演示。

## 口型同步

默认优先使用 MuseTalk。如果本机没有配置 MuseTalk，系统会自动走降级合成，至少可以得到一版可展示的最终视频。

本机已有 MuseTalk 时，可以通过环境变量接入：

```powershell
$env:LIPSYNC_ENGINE="MuseTalk"
$env:LIPSYNC_COMMAND='python tools/musetalk_adapter.py --musetalk-root "D:\agent demo\MuseTalk" --bbox-shift 8 --video "{video}" --audio "{audio}" --output "{output}"'
$env:LIPSYNC_TIMEOUT="1800"
streamlit run app.py
```

这里的 `{video}`、`{audio}`、`{output}` 会由系统自动替换。`bbox_shift` 默认建议从 8 开始调，视频不同，最佳值也会不同。

如果要换成 Wav2Lip，也可以把 `LIPSYNC_COMMAND` 改成自己的命令，只要保留这三个占位符即可。

## 给老师演示时

可以这样介绍：

> 这个 Demo 是一个数字人离线配音智能体。它不是只调用一个 TTS，而是由 1 个总控智能体调度 4 个专业子智能体：先检测视频，再规划台词和配音，然后做口型同步、字幕和视频合成，最后检查输出质量。底层工具可以替换，比如 TTS 可以接 MiMo，口型同步可以接 MuseTalk；智能体的价值在于把这些工具编排成一个稳定的视频交付流程。

## 注意

- `outputs/` 和 `work/` 默认不会提交到 GitHub，避免把视频素材和成品传上去
- 不要把真实 API Key 写进代码或 README
- 口型效果主要受视频角度、清晰度、嘴部遮挡、音频节奏和 MuseTalk 参数影响
- 没有 GPU 时，页面、TTS、字幕、ffmpeg 合成和日志仍然可以演示
