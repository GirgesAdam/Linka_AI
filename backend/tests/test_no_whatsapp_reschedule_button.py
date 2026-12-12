from pathlib import Path


def test_no_whatsapp_booking_buttons_are_produced_at_dispatch() -> None:
    backend = Path(__file__).resolve().parent.parent
    interactions = (backend / "app/services/whatsapp_interactions.py").read_text(encoding="utf-8")
    channels = (backend / "app/services/channels.py").read_text(encoding="utf-8")

    # The V2 proposal-button producer was removed with the legacy agent shutdown.
    assert "def whatsapp_booking_dispatch_metadata" not in interactions
    assert "whatsapp_booking_dispatch_metadata" not in channels
    assert '"title": "تغيير الميعاد"' not in interactions


def test_legacy_reschedule_button_reply_remains_parseable() -> None:
    backend = Path(__file__).resolve().parent.parent
    source = (backend / "app/services/whatsapp_interactions.py").read_text(encoding="utf-8")
    parser = source.split("def parse_whatsapp_booking_action", 1)[1].split("def _uuid", 1)[0]

    assert 'RESCHEDULE_PREFIX, "reschedule"' in parser
