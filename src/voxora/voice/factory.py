"""Provider factory supporting hot runtime switching and circuit-breaker fallback."""

from __future__ import annotations

from voxora.config import Settings
from voxora.distributed.circuit_breaker import CircuitBreaker
from voxora.voice.contracts import LLMEngine, STTEngine, TTSEngine
from voxora.voice.providers.llm_gemini import GeminiLLMAdapter
from voxora.voice.providers.llm_local_agent import DeterministicHelpdeskAgent
from voxora.voice.providers.llm_openai_compat import OpenAICompatibleAdapter
from voxora.voice.providers.stt_whisper import FasterWhisperAdapter, MockSTTAdapter
from voxora.voice.providers.tts_edge import EdgeTTSAdapter, SynthesizedToneTTSAdapter


class ProviderSuite:
    """Holds primary & fallback adapters plus per-stage circuit breakers."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.stt_primary_name = settings.stt_provider
        self.llm_primary_name = settings.llm_provider
        self.tts_primary_name = settings.tts_provider

        self.breakers: dict[str, CircuitBreaker] = {
            "stt": CircuitBreaker("stt", failure_threshold=settings.cb_failure_threshold, recovery_timeout_s=settings.cb_recovery_timeout_s),
            "llm": CircuitBreaker("llm", failure_threshold=settings.cb_failure_threshold, recovery_timeout_s=settings.cb_recovery_timeout_s),
            "tts": CircuitBreaker("tts", failure_threshold=settings.cb_failure_threshold, recovery_timeout_s=settings.cb_recovery_timeout_s),
        }

        self._stt_fallback: STTEngine = MockSTTAdapter()
        self._llm_fallback: LLMEngine = DeterministicHelpdeskAgent()
        self._tts_fallback: TTSEngine = SynthesizedToneTTSAdapter()

    def get_stt(self) -> tuple[STTEngine, STTEngine]:
        if self.stt_primary_name == "whisper":
            return FasterWhisperAdapter(self.settings.whisper_model), self._stt_fallback
        return MockSTTAdapter(), self._stt_fallback

    def get_llm(self) -> tuple[LLMEngine, LLMEngine]:
        if self.llm_primary_name == "gemini" and self.settings.gemini_api_key:
            return GeminiLLMAdapter(self.settings.gemini_api_key, self.settings.gemini_model), self._llm_fallback
        if self.llm_primary_name == "openai_compat" and self.settings.openai_compat_base_url:
            return (
                OpenAICompatibleAdapter(
                    self.settings.openai_compat_base_url,
                    self.settings.openai_compat_api_key,
                    self.settings.openai_compat_model,
                ),
                self._llm_fallback,
            )
        return self._llm_fallback, self._llm_fallback

    def get_tts(self) -> tuple[TTSEngine, TTSEngine]:
        if self.tts_primary_name == "edge":
            return EdgeTTSAdapter(self.settings.tts_voice), self._tts_fallback
        return self._tts_fallback, self._tts_fallback

    def configure(self, *, stt: str | None = None, llm: str | None = None, tts: str | None = None) -> None:
        if stt in {"whisper", "mock"}:
            self.stt_primary_name = stt
        if llm in {"local", "gemini", "openai_compat"}:
            self.llm_primary_name = llm
        if tts in {"edge", "synth"}:
            self.tts_primary_name = tts

    def status(self) -> dict:
        stt_p, stt_f = self.get_stt()
        llm_p, llm_f = self.get_llm()
        tts_p, tts_f = self.get_tts()
        return {
            "configured": {
                "stt": self.stt_primary_name,
                "llm": self.llm_primary_name,
                "tts": self.tts_primary_name,
                "gemini_key_present": bool(self.settings.gemini_api_key),
                "openai_compat_configured": bool(self.settings.openai_compat_base_url and self.settings.openai_compat_model),
            },
            "active_adapters": {
                "stt": {"primary": stt_p.name, "fallback": stt_f.name},
                "llm": {"primary": llm_p.name, "fallback": llm_f.name},
                "tts": {"primary": tts_p.name, "fallback": tts_f.name},
            },
            "breakers": {k: b.snapshot() for k, b in self.breakers.items()},
        }
