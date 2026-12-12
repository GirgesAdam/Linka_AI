from uuid import uuid4

from app.services.whatsapp_interactions import parse_whatsapp_booking_action


def test_plain_customer_text_is_not_treated_as_a_button_action() -> None:
    assert parse_whatsapp_booking_action({"text": "تأكيد الحجز"}) is None
    assert parse_whatsapp_booking_action({"interactive_reply": {"title": "تغيير الميعاد"}}) is None


def test_structured_button_id_selects_exact_booking_action() -> None:
    appointment_id = "BK-991"
    action = parse_whatsapp_booking_action(
        {
            "interactive_reply": {
                "type": "button_reply",
                "id": f"tia.booking.reschedule:{appointment_id}",
                "title": "تغيير الميعاد",
            }
        }
    )
    assert action is not None
    assert action.action == "reschedule"
    assert action.appointment_id == appointment_id


def test_structured_proposal_button_routes_by_proposal_id_only() -> None:
    proposal_id = str(uuid4())
    action = parse_whatsapp_booking_action(
        {
            "interactive_reply": {
                "type": "button_reply",
                "id": f"tia.booking.proposal.confirm:{proposal_id}",
                "title": "anything customer-visible",
            }
        }
    )
    assert action is not None
    assert action.action == "proposal_confirm"
    assert action.proposal_id == proposal_id
    assert action.appointment_id is None














def test_native_whatsapp_transport_supports_structured_reply_buttons() -> None:
    from app.schemas.channel import DispatchClaimItem
    from app.services.meta_whatsapp_transport import _normalize_inbound, build_meta_message_payload

    inbound = _normalize_inbound(
        {
            "metadata": {"phone_number_id": "123456789"},
            "messages": [
                {
                    "id": "wamid.button",
                    "from": "201001112223",
                    "type": "interactive",
                    "interactive": {
                        "type": "button_reply",
                        "button_reply": {
                            "id": "tia.booking.confirm:abc",
                            "title": "تأكيد الحجز",
                        },
                    },
                }
            ],
        }
    )
    assert len(inbound) == 1
    assert inbound[0].metadata["interactive_reply"] == {
        "type": "button_reply",
        "id": "tia.booking.confirm:abc",
        "title": "تأكيد الحجز",
    }

    outbound = DispatchClaimItem(
        dispatch_id=uuid4(),
        message_id=uuid4(),
        channel="whatsapp",
        provider="meta_cloud",
        external_account_id="123456789",
        external_user_id="201001112223",
        external_conversation_id="201001112223",
        message_type="text",
        content="تم الحجز",
        metadata={
            "whatsapp_interactive": {
                "type": "button",
                "buttons": [
                    {"id": "tia.booking.confirm:abc", "title": "تأكيد الحجز"}
                ],
            }
        },
        attempt=1,
    )
    payload = build_meta_message_payload(outbound)
    assert payload["type"] == "interactive"
    assert payload["interactive"]["action"]["buttons"][0]["reply"]["id"] == "tia.booking.confirm:abc"
