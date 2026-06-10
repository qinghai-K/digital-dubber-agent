from __future__ import annotations

import asyncio
import base64
import json
import os
from pathlib import Path
from urllib.parse import urlparse

from .ffmpeg_tool import audio_duration, convert_to_wav


async def _edge_tts(text: str, output_mp3: Path, voice: str) -> None:
    import edge_tts

    communicate = edge_tts.Communicate(text, voice=voice, rate="+0%")
    await communicate.save(str(output_mp3))


def _openai_tts(text: str, output_mp3: Path) -> None:
    from openai import OpenAI

    client = OpenAI()
    with client.audio.speech.with_streaming_response.create(
        model=os.getenv("OPENAI_TTS_MODEL", "gpt-4o-mini-tts"),
        voice=os.getenv("OPENAI_TTS_VOICE", "alloy"),
        input=text,
        response_format="mp3",
    ) as response:
        response.stream_to_file(output_mp3)


def _mimo_director_prompt() -> str:
    configured = os.getenv("MIMO_TTS_STYLE_PROMPT", "").strip()
    if configured:
        return configured

    role = os.getenv("MIMO_TTS_DIRECTOR_ROLE", "").strip()
    scene = os.getenv("MIMO_TTS_DIRECTOR_SCENE", "").strip()
    guidance = os.getenv("MIMO_TTS_DIRECTOR_GUIDANCE", "").strip()
    parts = []
    if role:
        parts.append(f"【角色】{role}")
    if scene:
        parts.append(f"【场景】{scene}")
    if guidance:
        parts.append(f"【指导】{guidance}")
    return "\n".join(parts)


def _normalize_mimo_style_tags(style_tags: str) -> str:
    style_tags = style_tags.strip()
    if not style_tags:
        return ""
    if style_tags[0] in "([（【[":
        return style_tags
    return f"（{style_tags}）"


def _mimo_tts(text: str, output_wav: Path) -> None:
    from openai import OpenAI

    api_key = os.getenv("MIMO_API_KEY", "").strip()
    if not api_key:
        raise ValueError("MIMO_API_KEY is not configured")

    client = OpenAI(
        api_key=api_key,
        base_url=os.getenv("MIMO_BASE_URL", "https://api.xiaomimimo.com/v1"),
    )

    style_tags = _normalize_mimo_style_tags(os.getenv("MIMO_TTS_STYLE_TAGS", ""))
    assistant_content = f"{style_tags}{text}" if style_tags else text
    messages = []
    style_prompt = _mimo_director_prompt()
    if style_prompt:
        messages.append({"role": "user", "content": style_prompt})
    messages.append({"role": "assistant", "content": assistant_content})

    audio = {
        "format": os.getenv("MIMO_TTS_FORMAT", "wav"),
        "voice": os.getenv("MIMO_TTS_VOICE", "冰糖"),
    }
    preview_path = output_wav.parent / "mimo_request_preview.json"
    preview_path.write_text(
        json.dumps(
            {
                "provider": "mimo",
                "base_url": os.getenv("MIMO_BASE_URL", "https://api.xiaomimimo.com/v1"),
                "model": os.getenv("MIMO_TTS_MODEL", "mimo-v2.5-tts"),
                "audio": audio,
                "director_prompt_enabled": bool(style_prompt),
                "director_prompt": style_prompt,
                "control_tags": style_tags,
                "spoken_text": text,
                "raw_messages_sent_to_mimo": messages,
                "api_key_included": False,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    completion = client.chat.completions.create(
        model=os.getenv("MIMO_TTS_MODEL", "mimo-v2.5-tts"),
        messages=messages,
        modalities=["audio"],
        audio=audio,
    )
    message = completion.choices[0].message
    message_dict = message.model_dump() if hasattr(message, "model_dump") else {}
    audio_obj = getattr(message, "audio", None) or message_dict.get("audio") or {}
    audio_data = getattr(audio_obj, "data", None) if not isinstance(audio_obj, dict) else audio_obj.get("data")
    if not audio_data:
        raise ValueError("MiMo TTS response did not contain audio data")
    if "," in audio_data and audio_data.strip().startswith("data:"):
        audio_data = audio_data.split(",", 1)[1]
    output_wav.write_bytes(base64.b64decode(audio_data))


def _custom_tts(text: str, output_audio: Path) -> None:
    import requests

    url = os.getenv("CUSTOM_TTS_URL", "").strip()
    if not url:
        raise ValueError("CUSTOM_TTS_URL is not configured")

    headers = {"Accept": "audio/*, application/json"}
    api_key = os.getenv("CUSTOM_TTS_API_KEY", "").strip()
    if api_key:
        auth_header = os.getenv("CUSTOM_TTS_AUTH_HEADER", "Authorization")
        auth_value = os.getenv("CUSTOM_TTS_AUTH_VALUE", f"Bearer {api_key}")
        headers[auth_header] = auth_value
    extra_headers = os.getenv("CUSTOM_TTS_HEADERS", "").strip()
    if extra_headers:
        headers.update(json.loads(extra_headers))

    payload = {}
    extra_json = os.getenv("CUSTOM_TTS_EXTRA_JSON", "").strip()
    if extra_json:
        payload.update(json.loads(extra_json))
    payload[os.getenv("CUSTOM_TTS_TEXT_FIELD", "text")] = text
    voice = os.getenv("CUSTOM_TTS_VOICE", "").strip()
    if voice:
        payload[os.getenv("CUSTOM_TTS_VOICE_FIELD", "voice")] = voice

    timeout = int(os.getenv("CUSTOM_TTS_TIMEOUT", "120"))
    response = requests.post(url, json=payload, headers=headers, timeout=timeout)
    response.raise_for_status()

    content_type = response.headers.get("content-type", "").lower()
    if "application/json" not in content_type:
        output_audio.write_bytes(response.content)
        return

    data = response.json()
    audio_url = data.get("audio_url") or data.get("url")
    if audio_url:
        if not urlparse(audio_url).scheme:
            raise ValueError("Custom TTS returned a relative audio URL; please return an absolute URL.")
        audio_response = requests.get(audio_url, timeout=timeout)
        audio_response.raise_for_status()
        output_audio.write_bytes(audio_response.content)
        return

    audio_base64 = data.get("audio_base64") or data.get("base64") or data.get("audio")
    if audio_base64:
        if "," in audio_base64 and audio_base64.strip().startswith("data:"):
            audio_base64 = audio_base64.split(",", 1)[1]
        output_audio.write_bytes(base64.b64decode(audio_base64))
        return

    raise ValueError("Custom TTS JSON response must contain audio_url, url, audio_base64, base64, or audio.")


def synthesize_speech(text: str, output_dir: str | Path) -> dict:
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    forced_provider = os.getenv("TTS_PROVIDER", "").strip().lower()
    if forced_provider:
        provider = forced_provider
    else:
        provider = (
            "mimo"
            if os.getenv("MIMO_API_KEY")
            else ("custom" if os.getenv("CUSTOM_TTS_URL") else ("openai" if os.getenv("OPENAI_API_KEY") else "edge-tts"))
        )
    mp3_path = output_dir / "voice.mp3"
    wav_path = output_dir / "voice.wav"

    if provider == "mimo":
        _mimo_tts(text, wav_path)
    elif provider == "custom":
        try:
            _custom_tts(text, mp3_path)
        except Exception:
            provider = "openai" if os.getenv("OPENAI_API_KEY") else "edge-tts"
            if provider == "openai":
                _openai_tts(text, mp3_path)
            else:
                voice = os.getenv("EDGE_TTS_VOICE", "zh-CN-XiaoxiaoNeural")
                asyncio.run(_edge_tts(text, mp3_path, voice))
        convert_to_wav(mp3_path, wav_path)
    elif provider == "openai":
        try:
            _openai_tts(text, mp3_path)
        except Exception:
            provider = "edge-tts"
            voice = os.getenv("EDGE_TTS_VOICE", "zh-CN-XiaoxiaoNeural")
            asyncio.run(_edge_tts(text, mp3_path, voice))
        convert_to_wav(mp3_path, wav_path)
    else:
        voice = os.getenv("EDGE_TTS_VOICE", "zh-CN-XiaoxiaoNeural")
        asyncio.run(_edge_tts(text, mp3_path, voice))
        convert_to_wav(mp3_path, wav_path)
    return {
        "provider": provider,
        "audio_mp3": str(mp3_path),
        "audio_wav": str(wav_path),
        "duration": audio_duration(wav_path),
    }
