"""Audio DSP utilities for PCM16 frames, WAV wrapping, RMS energy, and ZCR."""

from __future__ import annotations

import io
import math
import struct
import wave

import numpy as np


def pcm16_to_float32(pcm16: bytes) -> np.ndarray:
    if not pcm16:
        return np.zeros(0, dtype=np.float32)
    usable = len(pcm16) - (len(pcm16) % 2)
    if usable <= 0:
        return np.zeros(0, dtype=np.float32)
    samples = np.frombuffer(pcm16[:usable], dtype="<i2")
    return samples.astype(np.float32) / 32768.0


def rms_dbfs(pcm16: bytes) -> float:
    arr = pcm16_to_float32(pcm16)
    if arr.size == 0:
        return -96.0
    rms = float(np.sqrt(np.mean(arr * arr)))
    if rms <= 1e-6:
        return -96.0
    return max(-96.0, 20.0 * math.log10(rms))


def zero_crossing_rate(pcm16: bytes) -> float:
    arr = pcm16_to_float32(pcm16)
    if arr.size < 2:
        return 0.0
    signs = np.signbit(arr)
    crossings = int(np.sum(signs[1:] != signs[:-1]))
    return crossings / float(arr.size - 1)


def wrap_pcm16_as_wav(pcm16: bytes, sample_rate: int = 16000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm16)
    return buf.getvalue()


def synthesize_soft_chime_wav(text: str, sample_rate: int = 16000) -> bytes:
    """Offline fallback WAV audio (gentle speech-paced harmonic pulse envelope)."""
    duration_s = min(1.8, max(0.35, len(text) * 0.012))
    n_samples = int(sample_rate * duration_s)
    t = np.linspace(0.0, duration_s, n_samples, endpoint=False)
    # Soft dual-tone enterprise confirmation cadence
    freq = 440.0 if "?" not in text else 523.25
    env = np.minimum(1.0, t / 0.04) * np.minimum(1.0, (duration_s - t) / 0.12)
    wave_sig = (0.12 * np.sin(2.0 * math.pi * freq * t) + 0.06 * np.sin(2.0 * math.pi * (freq * 1.25) * t)) * env
    pcm = np.clip(wave_sig * 32767.0, -32768, 32767).astype("<i2").tobytes()
    return wrap_pcm16_as_wav(pcm, sample_rate=sample_rate)


def pack_demo_sine_pcm16(duration_s: float = 0.6, freq: float = 300.0, sample_rate: int = 16000) -> bytes:
    """Generate test PCM16 voice-band signal for unit tests and benchmarks."""
    n = int(sample_rate * duration_s)
    buf = bytearray(n * 2)
    for i in range(n):
        sample = int(12000 * math.sin(2.0 * math.pi * freq * (i / sample_rate)))
        struct.pack_into("<h", buf, i * 2, sample)
    return bytes(buf)
