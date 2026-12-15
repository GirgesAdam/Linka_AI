from __future__ import annotations

from app.services.audio_ingress import (
    AudioIngressRequest,
    FakeAudioOutcome,
    FakeDirectAudioAdapter,
    FakeTranscriptionAdapter,
    process_audio_ingress,
)


def test_fake_direct_audio_adapter_produces_auditable_text_without_raw_audio() -> None:
    raw_audio = b"PRIVATE_RAW_AUDIO_BYTES"
    request = AudioIngressRequest(
        audio_id="direct-1",
        raw_audio=raw_audio,
    )
    adapter = FakeDirectAudioAdapter(
        {"direct-1": FakeAudioOutcome(transcript="عايزة أعرف سعر الخدمة")}
    )

    result = process_audio_ingress(request, adapter)

    assert result.text == "عايزة أعرف سعر الخدمة"
    assert result.handoff_required is False
    assert result.audit_metadata["adapter"] == "fake_direct_audio"
    assert result.audit_metadata["raw_audio_logged"] is False
    assert "PRIVATE_RAW_AUDIO_BYTES" not in repr(request)
    assert "PRIVATE_RAW_AUDIO_BYTES" not in repr(result)
    assert "PRIVATE_RAW_AUDIO_BYTES" not in repr(result.audit_metadata)


def test_fake_transcription_adapter_uses_same_text_contract() -> None:
    request = AudioIngressRequest(audio_id="transcribe-1", raw_audio=b"fake-audio")
    adapter = FakeTranscriptionAdapter(
        {"transcribe-1": FakeAudioOutcome(transcript="Please book an appointment")}
    )

    result = process_audio_ingress(request, adapter)

    assert result.text == "Please book an appointment"
    assert result.handoff_required is False
    assert result.audit_metadata["adapter"] == "fake_transcription"


def test_failed_transcription_fails_closed_and_preserves_only_reliable_text() -> None:
    request = AudioIngressRequest(
        audio_id="failed-1",
        raw_audio=b"fake-audio",
        reliable_text="موعدي بكرة",
    )
    adapter = FakeTranscriptionAdapter(
        {
            "failed-1": FakeAudioOutcome(
                transcript=None,
                failed=True,
                failure_code="provider_timeout",
            )
        }
    )

    result = process_audio_ingress(request, adapter)

    assert result.text == "موعدي بكرة"
    assert result.handoff_required is True
    assert result.handoff_reason == "transcription_failed"
    assert result.audit_metadata["failure_code"] == "provider_timeout"


def test_critical_ambiguity_preserves_transcript_but_requires_handoff() -> None:
    request = AudioIngressRequest(audio_id="ambiguous-1", raw_audio=b"fake-audio")
    adapter = FakeTranscriptionAdapter(
        {
            "ambiguous-1": FakeAudioOutcome(
                transcript="الساعة خمسة أو ستة",
                critical_ambiguity=True,
            )
        }
    )

    result = process_audio_ingress(request, adapter)

    assert result.text == "الساعة خمسة أو ستة"
    assert result.handoff_required is True
    assert result.handoff_reason == "critical_ambiguity"


def test_audio_plus_unsupported_image_keeps_text_and_hands_off_attachment() -> None:
    request = AudioIngressRequest(
        audio_id="audio-image-1",
        raw_audio=b"fake-audio",
        unsupported_media_types=("image",),
    )
    adapter = FakeDirectAudioAdapter(
        {"audio-image-1": FakeAudioOutcome(transcript="الصورة مرفقة مع الرسالة")}
    )

    result = process_audio_ingress(request, adapter)

    assert result.text == "الصورة مرفقة مع الرسالة"
    assert result.handoff_required is True
    assert result.handoff_reason == "unsupported_attachment"
    assert result.unsupported_media_types == ("image",)


def test_adapter_exception_is_redacted_and_fails_closed() -> None:
    class RaisingAdapter:
        name = "fake_raising"

        def transcribe(self, _request):
            raise RuntimeError("PRIVATE_RAW_AUDIO_BYTES")

    request = AudioIngressRequest(audio_id="raising-1", raw_audio=b"PRIVATE_RAW_AUDIO_BYTES")
    result = process_audio_ingress(request, RaisingAdapter())

    assert result.handoff_required is True
    assert result.handoff_reason == "transcription_failed"
    assert result.audit_metadata["failure_code"] == "adapter_error"
    assert "PRIVATE_RAW_AUDIO_BYTES" not in repr(result)
    assert "PRIVATE_RAW_AUDIO_BYTES" not in repr(result.audit_metadata)
