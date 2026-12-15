"""MCP entry points for public profile archives."""

from ..pullers.post_conversations import post_id_from
from ..workflows import public_profiles
from ..workflows.backups import normalize_note_profile
from .backup_tools import public_pull_jobs
from .registry import LOCAL_READ, LOCAL_WRITE, mcp


@mcp.tool(annotations=LOCAL_WRITE)
def pull_public_profile(
    profile: str,
    seed_post_url: str | None = None,
    refresh: bool = False,
    since: str | None = None,
    max_pages: int | None = None,
    max_items: int | None = None,
) -> dict:
    """Pull an author's public Notes and posts. since bounds the date window; max_pages and max_items bound Notes and each discovered archive, while max_pages also bounds profile post discovery. Capped pulls checkpoint their cursors for the next pull. Optionally provide a post link or ID to discover a publication. Poll public_pull_status for the inventory."""
    target = normalize_note_profile(profile)
    seed = post_id_from(seed_post_url) if seed_post_url else None
    return public_pull_jobs.start(
        "public_profile", target, refresh,
        lambda progress: public_profiles.pull_public_profile(
            target, seed, refresh, since=since, max_pages=max_pages,
            max_items=max_items, progress=progress,
        ),
    )


@mcp.tool(annotations=LOCAL_READ)
def list_public_profile_items(profile: str, kind: str | None = None,
                              limit: int = 20, offset: int = 0) -> dict:
    """List a pulled profile's public Notes and posts with links and previews. Filter by note or post."""
    return public_profiles.list_public_profile_items(profile, kind, limit, offset)


@mcp.tool(annotations=LOCAL_READ)
def read_public_profile_item(profile: str, kind: str, item_id: str, max_chars: int = 16000) -> dict:
    """Read full Markdown for one Note or post from a pulled public profile inventory."""
    return public_profiles.read_public_profile_item(profile, kind, item_id, max_chars)
