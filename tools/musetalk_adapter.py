from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path


def _write_config(video_path: Path, audio_path: Path, config_path: Path) -> None:
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(
        "\n".join(
            [
                "task_0:",
                f'  video_path: "{video_path.as_posix()}"',
                f'  audio_path: "{audio_path.as_posix()}"',
                '  result_name: "lipsynced.mp4"',
                f"  bbox_shift: {int(getattr(_write_config, 'bbox_shift', 0))}",
                "",
            ]
        ),
        encoding="utf-8",
    )


def _ffmpeg_bin_dir() -> str:
    try:
        import imageio_ffmpeg

        source = Path(imageio_ffmpeg.get_ffmpeg_exe())
        shim_dir = Path("D:/musetalk_runtime/ffmpeg_bin")
        shim_dir.mkdir(parents=True, exist_ok=True)
        shim = shim_dir / "ffmpeg.exe"
        if not shim.exists() or shim.stat().st_size != source.stat().st_size:
            shutil.copyfile(source, shim)
        return str(shim_dir)
    except Exception:
        return "ffmpeg"


def run(args: argparse.Namespace) -> int:
    musetalk_dir = Path(args.musetalk_dir).resolve()
    if not musetalk_dir.exists():
        raise FileNotFoundError(f"MuseTalk directory not found: {musetalk_dir}")

    runtime_dir = Path(args.runtime_dir).resolve()
    runtime_dir.mkdir(parents=True, exist_ok=True)
    input_video = runtime_dir / "input.mp4"
    input_audio = runtime_dir / "voice.wav"
    result_dir = runtime_dir / "results"
    config_path = runtime_dir / "digital_dubber_inference.yaml"

    shutil.copyfile(Path(args.video).resolve(), input_video)
    shutil.copyfile(Path(args.audio).resolve(), input_audio)
    if result_dir.exists():
        shutil.rmtree(result_dir)
    _write_config.bbox_shift = args.bbox_shift
    _write_config(input_video, input_audio, config_path)

    command = [
        sys.executable,
        "-m",
        "scripts.inference",
        "--inference_config",
        str(config_path),
        "--result_dir",
        str(result_dir),
        "--unet_model_path",
        "models/musetalkV15/unet.pth",
        "--unet_config",
        "models/musetalkV15/musetalk.json",
        "--version",
        "v15",
        "--ffmpeg_path",
        args.ffmpeg_path or _ffmpeg_bin_dir(),
        "--batch_size",
        str(args.batch_size),
        "--extra_margin",
        str(getattr(args, "extra_margin", 10)),
        "--parsing_mode",
        getattr(args, "parsing_mode", "jaw"),
        "--left_cheek_width",
        str(getattr(args, "left_cheek_width", 90)),
        "--right_cheek_width",
        str(getattr(args, "right_cheek_width", 90)),
        "--coord_mode",
        getattr(args, "coord_mode", "raw"),
        "--coord_smooth_window",
        str(getattr(args, "coord_smooth_window", 7)),
        "--use_float16",
    ]
    if args.saved_coord:
        command.append("--saved_coord")
    proc = subprocess.run(
        command,
        cwd=musetalk_dir,
        check=False,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        return proc.returncode

    generated = result_dir / "v15" / "lipsynced.mp4"
    if not generated.exists():
        raise FileNotFoundError(f"MuseTalk finished but output was not found: {generated}")
    output = Path(args.output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(generated, output)
    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="MuseTalk adapter for Digital Dubber Agent")
    parser.add_argument("--musetalk-dir", required=True)
    parser.add_argument("--video", required=True)
    parser.add_argument("--audio", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--runtime-dir", default="D:/musetalk_runtime")
    parser.add_argument("--ffmpeg-path", default="")
    parser.add_argument("--batch-size", type=int, default=8)
    parser.add_argument("--bbox-shift", type=int, default=8)
    parser.add_argument("--extra-margin", type=int, default=10)
    parser.add_argument("--parsing-mode", default="jaw", choices=["raw", "jaw"])
    parser.add_argument("--left-cheek-width", type=int, default=90)
    parser.add_argument("--right-cheek-width", type=int, default=90)
    parser.add_argument("--coord-mode", default="raw", choices=["raw", "smooth", "fixed"])
    parser.add_argument("--coord-smooth-window", type=int, default=7)
    parser.add_argument("--saved-coord", action="store_true")
    return parser.parse_args()


if __name__ == "__main__":
    raise SystemExit(run(parse_args()))
