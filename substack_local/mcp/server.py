#!/usr/bin/env python3
"""Assemble the local Substack analytics and backup MCP tools."""

from .analytics_tools import (
    compare_notes, list_posts, note_performance, post_likers, post_performance,
    post_portfolio, post_subscribers, publication_sources, publication_summary,
    publication_timeline, saved_analytics, service,
)
from .backup_tools import (
    backup_status, find_note_copies, find_post_copies,
    find_post_replies, find_published_notes, note_schedule_runway,
    post_conversation_status, public_pull_status, published_notes_status, pull_post_conversation,
    pull_notes, pull_own_posts, pull_public_posts, pull_published_notes,
    read_note_conversation, read_note_copy, read_post_copy, read_post_reply, read_post_thread,
    read_published_note, workspace_info,
)
from .note_writes import (
    create_note_draft, create_note_drafts, preview_note_draft, preview_note_drafts,
    preview_note_schedule, preview_note_schedules, schedule_note, schedule_notes,
)
from .profile_tools import list_public_profile_items, pull_public_profile, read_public_profile_item
from .registry import LOCAL_BUILD, LOCAL_READ, LOCAL_WRITE, READ_ONLY, REMOTE_WRITE, mcp


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
