from pathlib import Path


def test_inbox_conversation_is_height_bounded_and_scrolls_inside_messages() -> None:
    backend = Path(__file__).resolve().parent.parent
    repo = backend.parent
    page = (
        repo / "frontend/src/app/(dashboard)/inbox/[conversationId]/page.tsx"
    ).read_text(encoding="utf-8")
    scroll = (
        repo
        / "frontend/src/app/(dashboard)/inbox/[conversationId]/conversation-scroll.tsx"
    ).read_text(encoding="utf-8")

    assert "h-[calc(100dvh-9rem)]" in page
    assert "min-h-0 flex-1 flex-col" in page
    assert "ConversationScroll messageCount={conversation.messages.length}" in page
    assert "shrink-0 border-t" in page

    assert "min-h-0 flex-1" in scroll
    assert "overflow-y-auto" in scroll
    assert "overscroll-contain" in scroll
    assert "container.scrollTop = container.scrollHeight" in scroll
    assert "distanceFromBottom < 96" in scroll
