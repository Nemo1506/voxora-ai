"""Adaptive energy + Zero-Crossing-Rate Voice Activity Detector (VAD)."""

from __future__ import annotations

from dataclasses import dataclass

from voxora.voice.audio_utils import rms_dbfs, zero_crossing_rate


@dataclass(slots=True)
class VADEvent:
    event: str | None  # "speech_start" | "speech_end" | None
    speaking: bool
    rms_dbfs: float
    utterance_pcm: bytes = b""
    duration_ms: float = 0.0


class AdaptiveVAD:
    """Lightweight server-side VAD with dynamic noise floor and hangover endpointing."""

    def __init__(
        self,
        *,
        sample_rate: int = 16000,
        start_threshold_db: float = -39.0,
        hangover_frames: int = 12,
        min_speech_frames: int = 3,
        max_utterance_bytes: int = 16000 * 2 * 18,  # 18s safety cap
    ) -> None:
        self.sample_rate = sample_rate
        self.base_threshold_db = start_threshold_db
        self.hangover_frames = hangover_frames
        self.min_speech_frames = min_speech_frames
        self.max_utterance_bytes = max_utterance_bytes
        self._noise_floor_db: float = -58.0
        self._speaking: bool = False
        self._speech_frames: int = 0
        self._silence_frames: int = 0
        self._buffer = bytearray()

    @property
    def speaking(self) -> bool:
        return self._speaking

    def reset(self) -> None:
        self._speaking = False
        self._speech_frames = 0
        self._silence_frames = 0
        self._buffer.clear()

    def flush(self) -> VADEvent:
        """Manually finalize utterance (Push-to-Talk release)."""
        if not self._buffer:
            self.reset()
            return VADEvent(event=None, speaking=False, rms_dbfs=-96.0)
        pcm = bytes(self._buffer)
        dur_ms = (len(pcm) / 2.0) / self.sample_rate * 1000.0
        self.reset()
        return VADEvent(event="speech_end", speaking=False, rms_dbfs=-96.0, utterance_pcm=pcm, duration_ms=round(dur_ms, 1))

    def process(self, pcm16: bytes) -> VADEvent:
        if not pcm16:
            return VADEvent(event=None, speaking=self._speaking, rms_dbfs=-96.0)

        energy_db = rms_dbfs(pcm16)
        zcr = zero_crossing_rate(pcm16)
        adaptive_thresh = max(self.base_threshold_db, self._noise_floor_db + 11.0)
        is_voiced = energy_db >= adaptive_thresh and zcr < 0.45

        if not self._speaking:
            if not is_voiced:
                self._noise_floor_db = (0.95 * self._noise_floor_db) + (0.05 * energy_db)
                self._speech_frames = 0
                return VADEvent(event=None, speaking=False, rms_dbfs=round(energy_db, 1))
            self._speech_frames += 1
            self._buffer.extend(pcm16)
            if self._speech_frames >= self.min_speech_frames:
                self._speaking = True
                self._silence_frames = 0
                return VADEvent(event="speech_start", speaking=True, rms_dbfs=round(energy_db, 1))
            return VADEvent(event=None, speaking=False, rms_dbfs=round(energy_db, 1))

        # Currently in active speech
        self._buffer.extend(pcm16)
        if is_voiced:
            self._silence_frames = 0
        else:
            self._silence_frames += 1

        if self._silence_frames >= self.hangover_frames or len(self._buffer) >= self.max_utterance_bytes:
            pcm = bytes(self._buffer)
            dur_ms = (len(pcm) / 2.0) / self.sample_rate * 1000.0
            self.reset()
            return VADEvent(
                event="speech_end",
                speaking=False,
                rms_dbfs=round(energy_db, 1),
                utterance_pcm=pcm,
                duration_ms=round(dur_ms, 1),
            )
        return VADEvent(event=None, speaking=True, rms_dbfs=round(energy_db, 1))
