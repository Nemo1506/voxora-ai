"""STT adapters: local Faster-Whisper (lazy INT8) and deterministic mock."""

from __future__ import annotations

import asyncio
import io
import threading

from voxora.voice.audio_utils import wrap_pcm16_as_wav
from voxora.voice.contracts import STTResult


class MockSTTAdapter:
    name = "mock-stt"

    async def transcribe(self, pcm16: bytes, sample_rate: int = 16000) -> STTResult:
        dur_s = (len(pcm16) / 2.0) / max(1, sample_rate)
        await asyncio.sleep(0.01)
        if dur_s < 0.15:
            return STTResult(text="", provider=self.name, confidence=0.0)
        return STTResult(
            text="I ordered a laptop three days ago. Where is my order? And I want to change the delivery address.",
            provider=self.name,
            confidence=0.95,
        )


class FasterWhisperAdapter:
    """Local offline STT using faster-whisper (CTranslate2 INT8 on CPU)."""

    name = "faster-whisper"

    def __init__(self, model_size: str = "tiny.en") -> None:
        self.model_size = model_size
        self._model = None
        self._lock = threading.Lock()

    def _ensure_loaded(self):
        if self._model is not None:
            return self._model
        with self._lock:
            if self._model is None:
                from faster_whisper import WhisperModel  # type: ignore[import-not-found]

                self._model = WhisperModel(self.model_size, device="cpu", compute_type="int8")
        return self._model

    def _run_sync(self, pcm16: bytes, sample_rate: int) -> STTResult:
        wav_bytes = wrap_pcm16_as_wav(pcm16, sample_rate=sample_rate)
        model = self._ensure_loaded()
        segments, info = model.transcribe(io.BytesIO(wav_bytes), beam_size=1, vad_filter=True, language="en")
        text = " ".join(seg.text.strip() for seg in segments).strip()
        prob = getattr(info, "language_probability", 0.9) or 0.9
        return STTResult(text=text, provider=f"{self.name}:{self.model_size}", language="en", confidence=round(float(prob), 3))

    async def transcribe(self, pcm16: bytes, sample_rate: int = 16000) -> STTResult:
        if len(pcm16) < int(sample_rate * 0.25) * 2:
            return STTResult(text="", provider=self.name, confidence=0.0)
        return await asyncio.to_thread(self._run_sync, pcm16, sample_rate)
