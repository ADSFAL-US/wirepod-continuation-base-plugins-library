from __future__ import annotations

import io
import subprocess
import wave

TARGET_SAMPLE_RATE = 16000


class PostFxError(Exception):
    pass


def _atempo_filters(factor: float) -> list[str]:
    if factor <= 0:
        raise PostFxError("tempo factor must be positive")
    filters: list[str] = []
    remaining = factor
    while remaining > 2.0:
        filters.append("atempo=2.0")
        remaining /= 2.0
    while remaining < 0.5:
        filters.append("atempo=0.5")
        remaining /= 0.5
    if abs(remaining - 1.0) > 0.001:
        filters.append(f"atempo={remaining:.4f}")
    return filters


def build_filter_chain(
    source_rate: int,
    *,
    pitch: float = 1.0,
    tempo: float = 1.0,
    robot_fx: bool = True,
) -> list[str]:
    filters: list[str] = []
    if abs(pitch - 1.0) > 0.005:
        filters.append(f"asetrate={int(round(source_rate * pitch))}")
        filters.append(f"aresample={source_rate}")
        filters.extend(_atempo_filters(1.0 / pitch))
    if abs(tempo - 1.0) > 0.005:
        filters.extend(_atempo_filters(tempo))
    if robot_fx:
        filters.extend(
            [
                "highpass=f=110",
                "lowpass=f=7600",
                "equalizer=f=2600:t=q:w=1.2:g=2",
                "acrusher=bits=10:mode=log:mix=0.07",
                (
                    "acompressor=threshold=-18dB:ratio=3:attack=5:release=80"
                    ":makeup=1"
                ),
            ]
        )
    filters.append("loudnorm=I=-16:TP=-1.5:LRA=10")
    return filters


def build_ffmpeg_command(
    source_rate: int,
    filters: list[str],
    *,
    ffmpeg_bin: str = "ffmpeg",
) -> list[str]:
    return [
        ffmpeg_bin,
        "-y",
        "-loglevel",
        "error",
        "-f",
        "s16le",
        "-ar",
        str(source_rate),
        "-ac",
        "1",
        "-i",
        "pipe:0",
        "-af",
        ",".join(filters),
        "-ar",
        str(TARGET_SAMPLE_RATE),
        "-ac",
        "1",
        "-f",
        "s16le",
        "pipe:1",
    ]


def apply_post_fx(
    pcm: bytes,
    source_rate: int,
    *,
    pitch: float = 1.0,
    tempo: float = 1.0,
    robot_fx: bool = True,
    ffmpeg_bin: str = "ffmpeg",
) -> bytes:
    if not pcm:
        raise PostFxError("no audio to process")
    if source_rate <= 0:
        raise PostFxError("invalid source sample rate")
    filters = build_filter_chain(
        source_rate,
        pitch=pitch,
        tempo=tempo,
        robot_fx=robot_fx,
    )
    command = build_ffmpeg_command(source_rate, filters, ffmpeg_bin=ffmpeg_bin)
    try:
        completed = subprocess.run(  # noqa: S603 - fixed ffmpeg argument list
            command,
            input=pcm,
            capture_output=True,
            check=False,
        )
    except FileNotFoundError as exc:
        raise PostFxError("ffmpeg is not installed in the container") from exc
    if completed.returncode != 0:
        detail = completed.stderr.decode("utf-8", errors="replace").strip()
        raise PostFxError(f"ffmpeg failed: {detail or completed.returncode}")
    output = bytes(completed.stdout)
    if not output:
        raise PostFxError("ffmpeg returned empty audio")
    return output if len(output) % 2 == 0 else output[:-1]


def wrap_wav(pcm: bytes, sample_rate: int = TARGET_SAMPLE_RATE) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(sample_rate)
        wav_file.writeframes(pcm)
    return buffer.getvalue()
