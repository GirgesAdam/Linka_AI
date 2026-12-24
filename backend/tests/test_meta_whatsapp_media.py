from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

from app.models.channel_inbound_event import ChannelInboundEvent
from app.models.message import Message
from app.services import meta_whatsapp_media as media_service

UNHEARD_VOICE_NOTE = "العميل بعت رسالة صوتية ما اتفهمتش آليًا، ومحتاج رد من الريسبشن."


class _FakeSession:
    def __init__(self, scalar_results: list[object] | None = None) -> None:
        self.scalar_results = list(scalar_results or [])
        self.added: list[object] = []
        self.commits = 0
        self.rollbacks = 0

    def scalar(self, _statement):
        return self.scalar_results.pop(0) if self.scalar_results else None

    def add(self, value: object) -> None:
        self.added.append(value)

    def flush(self) -> None:
        for value in self.added:
            if isinstance(value, (Message, ChannelInboundEvent)) and value.id is None:
                value.id = uuid4()

    def commit(self) -> None:
        self.commits += 1

    def rollback(self) -> None:
        self.rollbacks += 1


def _image_value() -> dict:
    return {
        "metadata": {"phone_number_id": "phone-123"},
        "contacts": [{"wa_id": "201000000000", "profile": {"name": "Mona"}}],
        "messages": [
            {
                "id": "wamid.image-1",
                "from": "201000000000",
                "timestamp": "1789500000",
                "type": "image",
                "image": {
                    "id": "media-123",
                    "mime_type": "image/jpeg",
                    "sha256": "safe-digest",
                    "caption": "صورة قبل الجلسة",
                    "access_token": "must-not-be-copied",
                },
            },
            {
                "id": "wamid.text-1",
                "from": "201000000000",
                "type": "text",
                "text": {"body": "hello"},
            },
        ],
    }


def test_normalize_meta_media_keeps_safe_metadata_and_ignores_text() -> None:
    items = media_service.normalize_meta_media(_image_value())

    assert len(items) == 1
    item = items[0]
    assert item.message_type == "image"
    assert item.content == "صورة قبل الجلسة"
    assert item.display_name == "Mona"
    assert item.metadata["media"] == {
        "id": "media-123",
        "mime_type": "image/jpeg",
        "sha256": "safe-digest",
        "caption": "صورة قبل الجلسة",
    }
    assert "access_token" not in item.metadata["media"]


def test_normalize_meta_media_rejects_media_without_provider_id() -> None:
    value = _image_value()
    value["messages"][0]["image"].pop("id")

    assert media_service.normalize_meta_media(value) == []


def test_persist_media_is_atomic_with_handoff_and_never_creates_agent_text(monkeypatch) -> None:
    workspace_id = uuid4()
    connection_id = uuid4()
    patient_id = uuid4()
    conversation_id = uuid4()
    fixed_now = datetime(2026, 9, 16, 1, 30, tzinfo=UTC)
    db = _FakeSession([None, None])
    connection = SimpleNamespace(
        id=connection_id,
        workspace_id=workspace_id,
        provider="meta_cloud",
    )
    patient = SimpleNamespace(
        id=patient_id,
        workspace_id=workspace_id,
        whatsapp_opt_in=False,
        whatsapp_opt_in_at=None,
        whatsapp_opt_in_source=None,
        last_contact_at=None,
    )
    conversation = SimpleNamespace(
        id=conversation_id,
        workspace_id=workspace_id,
        patient_id=patient_id,
        unread_count=0,
        last_message_at=fixed_now,
        ownership_changed_at=fixed_now,
        owner_type="ai",
        status="open",
    )
    handoff_calls: list[dict] = []

    monkeypatch.setattr(
        media_service,
        "_resolve_identity",
        lambda *_args, **_kwargs: (object(), patient),
    )
    monkeypatch.setattr(
        media_service,
        "_resolve_conversation",
        lambda *_args, **_kwargs: conversation,
    )
    monkeypatch.setattr(
        media_service,
        "_next_conversation_activity_at",
        lambda _conversation: fixed_now,
    )

    def fake_create_handoff(*_args, **kwargs):
        handoff_calls.append(kwargs)
        conversation.owner_type = "human"
        conversation.status = "pending"
        return object()

    monkeypatch.setattr(media_service, "create_handoff", fake_create_handoff)

    inbound = media_service.normalize_meta_media(_image_value())[0]
    inserted = media_service._persist_media_inbound(
        db,
        connection=connection,
        inbound=inbound,
    )

    assert inserted is True
    assert db.commits == 0
    messages = [item for item in db.added if isinstance(item, Message)]
    events = [item for item in db.added if isinstance(item, ChannelInboundEvent)]
    assert len(messages) == 1
    assert len(events) == 1
    assert messages[0].message_type == "image"
    assert messages[0].content == "صورة قبل الجلسة"
    assert messages[0].metadata_json["media"]["id"] == "media-123"
    assert events[0].status == "processed"
    assert events[0].attempts == 1
    assert events[0].outbound_message_id is None
    assert patient.whatsapp_opt_in is True
    assert conversation.owner_type == "human"
    assert handoff_calls[0]["source"] == "system"
    assert handoff_calls[0]["commit"] is False
    assert handoff_calls[0]["handoff_context"]["media_type"] == "image"
    assert handoff_calls[0]["reason"] == "العميل بعت صورة على واتساب، ومحتاج رد من الريسبشن."



def _persist_fake_audio(
    monkeypatch,
    *,
    outcome,
    adapter_type,
    unsupported_media_types: tuple[str, ...] = (),
):
    from app.models.channel_inbound_event import ChannelInboundEvent
    from app.models.message import Message
    from app.services.meta_whatsapp_media import MetaMediaInbound

    workspace_id = uuid4()
    connection_id = uuid4()
    patient_id = uuid4()
    conversation_id = uuid4()
    fixed_now = datetime(2026, 9, 16, 1, 30, tzinfo=UTC)
    db = _FakeSession([None, None])
    connection = SimpleNamespace(
        id=connection_id,
        workspace_id=workspace_id,
        provider="meta_cloud",
    )
    patient = SimpleNamespace(
        id=patient_id,
        workspace_id=workspace_id,
        whatsapp_opt_in=True,
        whatsapp_opt_in_at=fixed_now,
        whatsapp_opt_in_source="customer_inbound",
        last_contact_at=None,
    )
    conversation = SimpleNamespace(
        id=conversation_id,
        workspace_id=workspace_id,
        patient_id=patient_id,
        unread_count=0,
        last_message_at=fixed_now,
        ownership_changed_at=fixed_now,
        owner_type="ai",
        status="open",
    )
    handoff_calls: list[dict] = []

    monkeypatch.setattr(
        media_service,
        "_resolve_identity",
        lambda *_args, **_kwargs: (object(), patient),
    )
    monkeypatch.setattr(
        media_service,
        "_resolve_conversation",
        lambda *_args, **_kwargs: conversation,
    )
    monkeypatch.setattr(
        media_service,
        "_next_conversation_activity_at",
        lambda _conversation: fixed_now,
    )

    def fake_create_handoff(*_args, **kwargs):
        handoff_calls.append(kwargs)
        conversation.owner_type = "human"
        conversation.status = "pending"
        return object()

    monkeypatch.setattr(media_service, "create_handoff", fake_create_handoff)

    inbound = MetaMediaInbound(
        external_event_id="message:wamid.audio-1",
        external_message_id="wamid.audio-1",
        external_user_id="201000000000",
        external_conversation_id="201000000000",
        display_name="Mona",
        phone="201000000000",
        message_type="audio",
        content=None,
        metadata={
            "provider": "meta_cloud",
            "whatsapp_type": "audio",
            "media": {"id": "audio-media-1", "mime_type": "audio/ogg"},
        },
        audio_payload=b"RAW_AUDIO_MUST_NOT_BE_LOGGED",
        unsupported_media_types=unsupported_media_types,
    )
    adapter = adapter_type({"audio-media-1": outcome})
    inserted = media_service._persist_media_inbound(
        db,
        connection=connection,
        inbound=inbound,
        audio_adapter=adapter,
    )
    messages = [item for item in db.added if isinstance(item, Message)]
    events = [item for item in db.added if isinstance(item, ChannelInboundEvent)]
    return {
        "inserted": inserted,
        "db": db,
        "message": messages[0] if messages else None,
        "event": events[0] if events else None,
        "patient": patient,
        "conversation": conversation,
        "handoff_calls": handoff_calls,
        "fixed_now": fixed_now,
        "inbound": inbound,
    }


def test_successful_fake_direct_audio_reuses_original_message_and_normal_text_path(
    monkeypatch,
) -> None:
    from app.services.audio_ingress import FakeAudioOutcome, FakeDirectAudioAdapter

    transcript = "عايزة أحجز بكرة الساعة ستة"
    case = _persist_fake_audio(
        monkeypatch,
        outcome=FakeAudioOutcome(transcript=transcript),
        adapter_type=FakeDirectAudioAdapter,
    )
    message = case["message"]
    event = case["event"]

    assert case["inserted"] is True
    assert message is not None and event is not None
    assert message.message_type == "text"
    assert message.content == transcript
    assert message.sender_type == "patient"
    assert message.direction == "inbound"
    assert message.workspace_id == case["patient"].workspace_id
    assert message.conversation_id == case["conversation"].id
    assert message.external_message_id == "wamid.audio-1"
    assert event.message_id == message.id
    assert event.status == "received"
    assert event.attempts == 0
    assert case["handoff_calls"] == []
    assert case["conversation"].owner_type == "ai"
    assert case["conversation"].ownership_changed_at == case["fixed_now"]
    assert message.metadata_json["audio_ingress"]["adapter"] == "fake_direct_audio"
    assert message.metadata_json["audio_ingress"]["raw_audio_logged"] is False
    assert "agent_run_id" not in message.metadata_json
    assert not any("approval" in key or "consent" in key for key in message.metadata_json)
    assert b"RAW_AUDIO_MUST_NOT_BE_LOGGED" not in repr(message.metadata_json).encode()
    assert "RAW_AUDIO_MUST_NOT_BE_LOGGED" not in repr(case["inbound"])


def test_fake_transcription_adapter_produces_text_on_the_same_inbound_record(
    monkeypatch,
) -> None:
    from app.services.audio_ingress import FakeAudioOutcome, FakeTranscriptionAdapter

    transcript = "I need to change the service device"
    case = _persist_fake_audio(
        monkeypatch,
        outcome=FakeAudioOutcome(transcript=transcript),
        adapter_type=FakeTranscriptionAdapter,
    )
    assert case["message"].content == transcript
    assert case["message"].message_type == "text"
    assert case["event"].message_id == case["message"].id
    assert case["event"].status == "received"
    assert case["message"].external_message_id == case["inbound"].external_message_id


def test_critically_ambiguous_transcription_hands_off_with_reliable_text_preserved(
    monkeypatch,
) -> None:
    from app.services.audio_ingress import FakeAudioOutcome, FakeTranscriptionAdapter

    transcript = "ممكن الساعة خمسة أو ستة"
    case = _persist_fake_audio(
        monkeypatch,
        outcome=FakeAudioOutcome(transcript=transcript, critical_ambiguity=True),
        adapter_type=FakeTranscriptionAdapter,
    )
    assert case["message"].content == transcript
    assert case["message"].message_type == "text"
    assert case["event"].status == "processed"
    assert len(case["handoff_calls"]) == 1
    call = case["handoff_calls"][0]
    assert call["reason"] == UNHEARD_VOICE_NOTE
    # The code behind it stays with the message, not in the text that reception reads.
    assert call["handoff_context"]["audio_ingress"]["reason"] == "critical_ambiguity"
    assert case["handoff_calls"][0]["handoff_context"]["inbound_message_id"] == str(
        case["message"].id
    )


def test_failed_transcription_hands_off_without_business_write(monkeypatch) -> None:
    from app.services.audio_ingress import FakeAudioOutcome, FakeTranscriptionAdapter

    case = _persist_fake_audio(
        monkeypatch,
        outcome=FakeAudioOutcome(
            transcript=None,
            failed=True,
            failure_code="transcription_timeout",
        ),
        adapter_type=FakeTranscriptionAdapter,
    )
    assert case["message"].content is None
    assert case["message"].message_type == "audio"
    assert case["event"].status == "processed"
    assert len(case["handoff_calls"]) == 1
    call = case["handoff_calls"][0]
    assert call["reason"] == UNHEARD_VOICE_NOTE
    assert call["handoff_context"]["audio_ingress"]["reason"] == "transcription_failed"
    assert case["db"].commits == 0


def test_audio_plus_image_preserves_transcript_and_hands_attachment_to_reception(
    monkeypatch,
) -> None:
    from app.services.audio_ingress import FakeAudioOutcome, FakeDirectAudioAdapter

    transcript = "I sent the photo with my voice note"
    case = _persist_fake_audio(
        monkeypatch,
        outcome=FakeAudioOutcome(transcript=transcript),
        adapter_type=FakeDirectAudioAdapter,
        unsupported_media_types=("image",),
    )
    assert case["message"].content == transcript
    assert case["message"].message_type == "text"
    assert case["event"].status == "processed"
    assert len(case["handoff_calls"]) == 1
    context = case["handoff_calls"][0]["handoff_context"]
    assert context["unsupported_media_types"] == ["image"]
    assert context["audio_ingress"]["transcript_available"] is True
    assert case["handoff_calls"][0]["reason"] == UNHEARD_VOICE_NOTE


def test_duplicate_audio_webhook_does_not_persist_twice(monkeypatch) -> None:
    from app.services.audio_ingress import FakeAudioOutcome, FakeDirectAudioAdapter
    from app.services.meta_whatsapp_media import MetaMediaInbound

    existing_event = SimpleNamespace(id=uuid4())
    db = _FakeSession([existing_event])
    inbound = MetaMediaInbound(
        external_event_id="message:wamid.duplicate-audio",
        external_message_id="wamid.duplicate-audio",
        external_user_id="201000000000",
        external_conversation_id="201000000000",
        display_name=None,
        phone="201000000000",
        message_type="audio",
        content=None,
        metadata={"media": {"id": "duplicate-audio"}},
        audio_payload=b"RAW_AUDIO_MUST_NOT_BE_LOGGED",
    )
    connection = SimpleNamespace(id=uuid4(), workspace_id=uuid4(), provider="meta_cloud")
    adapter = FakeDirectAudioAdapter(
        {"duplicate-audio": FakeAudioOutcome(transcript="should not be processed")}
    )

    assert (
        media_service._persist_media_inbound(
            db,
            connection=connection,
            inbound=inbound,
            audio_adapter=adapter,
        )
        is False
    )
    assert db.added == []
    assert db.commits == 0
