"""Discover and archive publicly visible writing by Substack profile."""

from pathlib import Path


from ..pullers.post_conversations import read_post_metadata
from ..pullers.public_notes.api import ApiClient, query_path, resolve_profile_page
from ..pullers.public_notes.common import PullError
from ..pullers.public_notes.files import atomic_write_json, read_json
from . import backups

MAX_FEED_PAGES = 25


def _authored(bylines, profile_id):
    return isinstance(bylines, list) and any(
        isinstance(byline, dict) and str(byline.get("id")) == profile_id
        for byline in bylines
    )


def _publication_url(value):
    if isinstance(value, str):
        try:
            return backups.normalize_publication_url(value)
        except ValueError:
            pass
    return None


def _profile_publications(preload):
    profile = preload["profile"]
    for container in (profile, preload):
        for key in ("publication", "primaryPublication"):
            if isinstance(container.get(key), dict):
                yield container[key]
        for key in ("publications", "publicationUsers"):
            values = container.get(key)
            if isinstance(values, list):
                for value in values:
                    if isinstance(value, dict):
                        publication = value.get("publication", value)
                        if isinstance(publication, dict):
                            yield publication


def _discover(api, profile, preload, publications):
    for publication in _profile_publications(preload):
        url = _publication_url(publication.get("base_url"))
        if not url and isinstance(publication.get("subdomain"), str):
            url = _publication_url(publication["subdomain"] + ".substack.com")
        if url:
            publications.setdefault(url, "profile_metadata")

    cursor = None
    seen = set()
    for _ in range(MAX_FEED_PAGES):
        path = query_path(f"/api/v1/reader/feed/profile/{profile['id']}",
                          {"types": "post", "cursor": cursor})
        page = api.get_json(path)
        if not isinstance(page, dict) or not isinstance(page.get("items"), list):
            raise PullError("Substack returned an unexpected profile post feed.")
        for item in page["items"]:
            post = item.get("post") if isinstance(item, dict) else None
            if isinstance(post, dict) and _authored(post.get("publishedBylines"), profile["id"]):
                url = _publication_url(post.get("canonical_url"))
                if url:
                    publications.setdefault(url, "authored_post")
        cursor = page.get("nextCursor")
        if cursor is None or cursor == "":
            return
        if not isinstance(cursor, str) or cursor in seen:
            raise PullError("Substack returned an invalid or repeated profile post cursor.")
        seen.add(cursor)
    raise PullError("Profile post discovery reached the page limit.")


def _manifest_path(profile):
    return backups._public_note_dir(profile) / ".sync" / "public-profile.json"


def _publication_posts(url, profile_id):
    post_puller, _, directory = backups._post_backup(url)
    posts = []
    unknown_bylines = 0
    for item in post_puller.collect_local_posts(directory, category="published"):
        source = read_json(Path(item["file"]), {}).get("source") or {}
        if not source.get("publishedBylines"):
            unknown_bylines += 1
        if _authored(source.get("publishedBylines"), profile_id):
            posts.append({
                "kind": "post", "id": item["id"], "date": source.get("post_date"),
                "title": item["title"], "url": source.get("canonical_url"),
                "preview": str(source.get("description") or item["subtitle"] or "")[:240],
                "publication_url": url,
            })
    return posts, unknown_bylines


def pull_public_profile(profile, seed_post_url=None, refresh=False, *, progress):
    api = ApiClient()
    progress(stage="resolving_profile")
    author, preload = resolve_profile_page(api, profile)
    public, _, note_directory = backups._published_note_backup(profile)
    errors = []
    notes = []
    try:
        progress(stage="pulling_notes")
        public.SyncEngine(api, note_directory, author).sync(refresh=refresh, progress=progress)
        notes = [
            {"kind": "note", "id": note["id"], "date": note["date"],
             "url": note["permalink"], "preview": note["preview"]}
            for note in public.collect_local_notes(
                note_directory, include_body=False, include_preview=True
            )
        ]
        notes_status = "checked"
    except (OSError, ValueError, public.PullError) as exc:
        notes_status = "incomplete"
        errors.append(f"Notes: {exc}")

    progress(stage="discovering_publications")
    candidates = {}
    discovery_complete = True
    try:
        _discover(api, author, preload, candidates)
    except PullError as exc:
        discovery_complete = False
        errors.append(f"Post discovery: {exc}")

    if seed_post_url:
        try:
            seed = read_post_metadata(api, seed_post_url)
            url = _publication_url(seed["canonical_url"])
            if not url:
                raise PullError("The linked post has no supported Substack publication URL.")
            if seed["bylines"] and not _authored(seed["bylines"], author["id"]):
                raise PullError("The linked post is by a different author.")
            candidates[url] = "seed_post"
        except PullError as exc:
            errors.append(f"Seed post: {exc}")

    posts = {}
    publications = []
    for url, discovered_from in candidates.items():
        progress(stage="pulling_posts", publication_url=url)
        publication = {"url": url, "discovered_from": discovered_from, "status": "incomplete"}
        publications.append(publication)
        try:
            summary = backups.pull_public_posts(url, refresh)
            items, unknown_bylines = _publication_posts(url, author["id"])
            posts.update((item["id"], item) for item in items)
            publication.update(post_count=len(items), unverified_bylines=unknown_bylines)
            if not summary.get("incomplete") and not unknown_bylines:
                publication["status"] = "checked"
            else:
                errors.append(f"{url}: archive pull or byline verification was incomplete.")
        except (OSError, ValueError, LookupError, backups.post_puller().PullError) as exc:
            errors.append(f"{url}: {exc}")

    posts_checked = bool(publications) and discovery_complete and all(
        publication["status"] == "checked" for publication in publications
    )
    items = sorted([*notes, *posts.values()], key=lambda item: item["date"] or "", reverse=True)
    result = {
        "profile": author, "publications": publications,
        "notes_status": notes_status, "notes_found": len(notes),
        "posts_status": "checked_discovered_archives" if posts_checked else "discovery_incomplete",
        "posts_found": len(posts) if publications else None, "errors": errors,
        "incomplete": not posts_checked or bool(errors),
    }
    if not publications:
        result["next_step"] = "Retry with seed_post_url set to a Substack app post link or numeric post ID."
    atomic_write_json(_manifest_path(profile), {**result, "items": items})
    return {**result, **backups._page(items, 20, 0)}


def _load(profile):
    manifest = read_json(_manifest_path(profile), None)
    if manifest is None:
        raise LookupError("No profile inventory exists. Run pull_public_profile first.")
    return manifest


def list_public_profile_items(profile, kind=None, limit=20, offset=0):
    if kind not in (None, "note", "post"):
        raise ValueError("Choose note or post, or omit kind for both.")
    manifest = _load(profile)
    items = manifest.pop("items")
    return {**manifest, **backups._page(
        [item for item in items if kind is None or item["kind"] == kind], limit, offset
    )}


def read_public_profile_item(profile, kind, item_id, max_chars=16000):
    item = next((item for item in _load(profile)["items"]
                 if item["kind"] == kind and item["id"] == item_id), None)
    if item is None:
        raise LookupError("Item is not in this profile inventory.")
    if kind == "note":
        copy = backups.read_published_note(profile, item_id, max_chars)
    else:
        copy = backups.read_post_copy(item_id, item["publication_url"], max_chars)
    return {**copy, **item}
