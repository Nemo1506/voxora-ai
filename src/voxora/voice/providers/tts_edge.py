"""TTS adapters: Edge-TTS neural streaming and offline synthesized WAV fallback."""

from __future__ import annotations

import asyncio

from voxora.voice.audio_utils import synthesize_soft_chime_wav
from voxora.voice.contracts import TTSChunk


class SynthesizedToneTTSAdapter:
    name = "synth-wav"

    async def synthesize(self, text: str) -> TTSChunk:
        await asyncio.sleep(0.005)
        wav_bytes = synthesize_soft_chime_wav(text)
        return TTSChunk(data=wav_bytes, mime_type="audio/wav", provider=self.name)


class EdgeTTSAdapter:
    """Neural TTS using edge-tts (zero API key required)."""

    name = "edge-tts"

    def __init__(self, voice: str = "en-US-AriaNeural") -> None:
        self.voice = voice

    async def synthesize(self, text: str) -> TTSChunk:
        import edge_tts  # type: ignore[import-not-found]

        cleaned = text.strip()
        if not cleaned:
            return TTSChunk(data=b"", mime_type="audio/mpeg", provider=self.name)

        communicate = edge_tts.Communicate(cleaned, self.voice)
        buf = bytearray()
        async for chunk in communicate.stream():
            if chunk.get("type") == "audio":
                buf.extend(chunk["data"])
        if not buf:
            raise RuntimeError("Edge-TTS returned empty audio stream.")
        return TTSChunk(data=bytes(buf), mime_type="audio/mpeg", provider=f"{self.name}:{self.voice}")
