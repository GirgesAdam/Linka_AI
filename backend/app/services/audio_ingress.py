"""Fake-only channel-level audio ingress seam for S0.

The adapters in this module are deterministic test fixtures. They make no network
requests and do not select or activate a production audio-processing path.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass(frozen=True)
class AudioIngressRequest:
    audio_id: str
    raw_audio: bytes = field(repr=False, compare=False)
    reliable_text: str | None = None
    unsupported_media_types: tuple[str, ...] = ()


@dataclass(frozen=True)
class FakeAudioOutcome:
    transcript: str | None
    critical_ambiguity: bool = False
    failed: bool = False
    failure_code: str | None = None


class AudioIngressAdapter(Protocol):
    name: str

    def transcribe(self, request: AudioIngressRequest) -> FakeAudioOutcome: ...


class FakeAudioIngressAdapter:
    """Base for offline fixtures; deliberately contains no provider client."""

    name = "fake_audio"

    def __init__(self, outcomes: Mapping[str, FakeAudioOutcome]) -> None:
        self._outcomes = dict(outcomes)

    def transcribe(self, request: AudioIngressRequest) -> FakeAudioOutcome:
        if not request.audio_id.strip() or not request.raw_audio:
            return FakeAudioOutcome(
                transcript=None,
                failed=True,
                failure_code="audio_unavailable",
            )
        return self._outcomes.get(
            request.audio_id,
            FakeAudioOutcome(
                transcript=None,
                failed=True,
                failure_code="fixture_missing",
            ),
        )


class FakeDirectAudioAdapter(FakeAudioIngressAdapter):
    """Synthetic stand-in for a future direct-audio model path."""

    name = "fake_direct_audio"


class FakeTranscriptionAdapter(FakeAudioIngressAdapter):
    """Synthetic stand-in for a future transcription-then-text path."""

    name = "fake_transcription"


@dataclass(frozen=True)
class AudioIngressResult:
    text: str | None
    handoff_required: bool
    handoff_reason: str | None
    unsupported_media_types: tuple[str, ...]
    audit_metadata: dict[str, Any]


def _clean_text(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    return text or None


def _safe_code(value: object) -> str | None:
    raw = str(value or "").strip().lower()
    safe = "".join(char for char in raw if char.isalnum() or char in "_-")[:64]
    return safe or None


def process_audio_ingress(
    request: AudioIngressRequest,
    adapter: AudioIngressAdapter,
) -> AudioIngressResult:
    """Convert fake audio output to auditable text or a fail-closed handoff.

    The transcript remains untrusted customer text. This function grants no
    approval, consent, identity, ownership or tool authority.
    """
    try:
        outcome = adapter.transcribe(request)
    except Exception:
        # Never include provider/adapter exception text: it could contain payload data.
        outcome = FakeAudioOutcome(
            transcript=None,
            failed=True,
            failure_code="adapter_error",
        )

    if not isinstance(outcome, FakeAudioOutcome):
        outcome = FakeAudioOutcome(
            transcript=None,
            failed=True,
            failure_code="invalid_adapter_result",
        )

    transcript = _clean_text(outcome.transcript)
    reliable_text = _clean_text(request.reliable_text)
    text = transcript or reliable_text

    unsupported = tuple(
        sorted(
            {
                str(item).strip().lower()
                for item in request.unsupported_media_types
                if str(item).strip() and str(item).strip().lower() != "audio"
            }
        )
    )

    if outcome.failed:
        reason = "transcription_failed"
    elif outcome.critical_ambiguity:
        reason = "critical_ambiguity"
    elif transcript is None:
        reason = "transcription_unavailable"
    elif unsupported:
        reason = "unsupported_attachment"
    else:
        reason = None

    adapter_name = _safe_code(getattr(adapter, "name", None)) or "unknown"
    audit_metadata: dict[str, Any] = {
        "adapter": adapter_name,
        "status": "handoff_required" if reason else "text_ready",
        "reason": reason,
        "transcript_available": transcript is not None,
        "reliable_text_preserved": reliable_text is not None,
        "critical_ambiguity": bool(outcome.critical_ambiguity),
        "unsupported_media_types": list(unsupported),
        "failure_code": _safe_code(outcome.failure_code),
        "raw_audio_logged": False,
    }
    return AudioIngressResult(
        text=text,
        handoff_required=reason is not None,
        handoff_reason=reason,
        unsupported_media_types=unsupported,
        audit_metadata=audit_metadata,
    )
