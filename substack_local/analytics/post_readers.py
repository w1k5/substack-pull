"""Reader lists backing the published post and its Growth dashboard."""

from .client import ApiClient, PullError


def _reader_page(post_id: str, readers: object, limit: int, offset: int) -> dict:
    if not isinstance(readers, list) or any(not isinstance(row, dict) for row in readers):
        raise PullError("Substack returned an unexpected post reader list.")
    page = readers[offset:offset + limit]
    end = offset + len(page)
    return {
        "post_id": post_id,
        "available_count": len(readers),
        "next_offset": end if end < len(readers) else None,
        "readers": [
            {key: row[key] for key in ("id", "name", "handle") if row.get(key) is not None}
            for row in page
        ],
    }


def fetch_post_likers(api: ApiClient, post_id: str, limit: int, offset: int) -> dict:
    readers = api.get_json(f"/api/v1/post/{post_id}/reactors")
    return _reader_page(post_id, readers, limit, offset)


def fetch_post_subscribers(
    api: ApiClient, post_id: str, subscription: str, limit: int, offset: int,
) -> dict:
    growth = api.get_json(f"/api/v1/post_management/detail/{post_id}/growth")
    section_key = "signups" if subscription == "free" else "subscribes"
    section = growth.get(section_key) if isinstance(growth, dict) else None
    if not isinstance(section, dict):
        raise PullError("Substack returned unexpected post subscriber attribution.")
    if subscription == "free":
        total = section.get("total")
    else:
        totals = section.get("totals")
        total = totals.get("subscribes") if isinstance(totals, dict) else None
    readers = section.get("users")
    if readers is None and total == 0:
        readers = []
    return {
        **_reader_page(post_id, readers, limit, offset),
        "subscription": subscription,
        "attributed_count": total,
    }
