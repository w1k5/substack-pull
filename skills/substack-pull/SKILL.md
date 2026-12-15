---
name: substack-pull
description: Pull, back up, find, and inspect any Substack publication's public posts without authentication, or an authorized publication's drafts, scheduled posts, and published posts through a read-only incremental local sync on macOS. Use for requests about public Substack posts or the newest local version of Substack writing. Do not use for Notes, publishing, editing, deleting, paywall bypass, or subscriber management.
---

# Substack Pull

Use the local `substack-analytics-local` MCP tools for all supported post work.
Call the MCP tools directly when they are available and point at the requested
workspace; use the bundled CLI only for the fallback cases below. Both paths
maintain the same local copy. The API is undocumented; keep every remote
operation read-only and report endpoint failures plainly. Choose between these
modes:

The CLI fallback requires the full repository checkout: its script forwards to
the shared implementation in `substack_local/pullers/`.

- For another publication's anonymously visible posts, use public mode. It never
  reads or sends a session cookie and syncs only the public archive.
- For a publication the user owns or edits, use authenticated mode to include
  drafts and scheduled posts as well as published posts.

Route public, draft, and scheduled **Notes** to `substack-notes-pull`; this skill
is for publication posts.

## MCP workflow

Call `workspace_info` once to verify the MCP's workspace. For an own-publication
pull, also verify its publication and backup directory match the requested
copy. For a public pull, the publication can differ; use the MCP only when its
managed per-publication directory is acceptable. This MCP is bound to one
local repository. If it is unavailable or points elsewhere, use the CLI
workflow below. Do not run both paths for the same pull.

- Own publication: call `pull_own_posts` first. Use
  `find_post_copies` to locate titles or IDs, then `read_post_copy` only when
  the post body is needed. Follow `next_offset` to page through a large backup;
  pass `include_missing=true` only to inspect a preserved copy absent remotely.
  `backup_status` shows the last local sync.
- Other public publication: call `pull_public_posts(publication_url=...)` and poll
  `public_pull_status(job_id=...)` about every 10 seconds while it reports
  `running`. Check the final result for errors or incomplete coverage. Pass
  the same URL to `find_post_copies` or `read_post_copy`. This MCP path
  accepts `*.substack.com` URLs and keeps each publication in a separate
  ignored directory. Use the CLI for a custom public domain or a caller-chosen
  directory. For large archives, pass since (inclusive ISO-8601 date/time), max_pages, or max_items; capped pulls checkpoint and resume later. Inspect page/item counts, stop_reason, and resume_cursor. Never send the saved session in public mode.
- Current performance comparison: call `post_performance(post_id=...)` for the
  relevant posts. It uses the shared analytics cache. Refresh the entire local
  published backup with `pull_own_posts(refresh_published=true)` only when the
  task needs current bodies or source stats for every published post. Check any
  `errors` or `incomplete` result before relying on a pull.

If an MCP pull reports a missing session despite a recent successful local
pull, follow the Keychain-access recovery below before asking for new auth.

These MCP tools use the shared puller; they do not implement a second sync
algorithm. `list_posts` is an analytics ranking tool, not the local backup
index. No MCP tool in this skill publishes, edits, or deletes posts.

## CLI fallback: authenticated posts

Resolve `scripts/substack_pull.py` relative to this file. Run it with Python 3
from the user's workspace and pass the workspace's absolute config path. When a
configured `.substack-pull.json` is present, pull immediately; do not run
`doctor` or ask setup questions on every use.

If a pull inside an agent sandbox says no Keychain session is stored, but the
user has recently run the wrapper successfully, retry the same read-only pull
with the available elevated execution permission before asking the user to
authenticate again. Restricted execution can make an existing Keychain item
appear absent. Do not print or inspect the session value.

```bash
python3 /absolute/path/to/scripts/substack_pull.py \
  --config /absolute/path/to/.substack-pull.json pull
```

`pull` downloads only new or changed bodies and reports:

- the absolute backup directory;
- counts for every category; and
- each fetched post's title, timestamp, JSON path, and readable Markdown path.

Authenticated pulls reconcile category changes by post ID. After the post is
successfully saved in its current category, the manifest entry and generated
`.json`, `.md`, and `.html` files are removed from its former category. This
applies to every move among `drafts`, `scheduled`, and `published`; a failed
fetch leaves the former copy intact for recovery. Public mode does not infer
private category transitions.

When a post is absent from every category returned by the applicable remote
indexes, `pull` moves its local files from the active category into
`archive/<former-category>/`. Archived posts no longer appear as active drafts,
scheduled posts, or published posts, but their last synchronized copy remains
recoverable.

`sync` remains an alias for `pull`. With the repository wrapper, running
`./substack-pull` with no subcommand also pulls.

## CLI fallback: public posts

For a public publication that the user does not own, pass `--public`, the
publication URL, and a separate backup directory. Do this immediately; public
mode needs neither `doctor` nor `auth` and must not access Keychain.

```bash
python3 /absolute/path/to/scripts/substack_pull.py \
  --config /absolute/path/to/.substack-pull.json \
  pull --public \
  --publication https://name.substack.com \
  --directory /absolute/path/to/name-substack
```

Public mode downloads only items listed in Substack's anonymous public archive
and stores only the body returned to an anonymous request. Never use credentials
to expand public-mode access or work around a subscription, paywall, invitation,
geoblock, or other restriction. It is lossless for the response Substack exposes,
but it may contain only a preview when that is all the public endpoint returns.

Use `--refresh-published` when the user requests a full reconciliation or a body
edit is not detected from archive metadata. Normal public pulls are incremental.

## Current performance analysis

When the user asks for current views, reactions, comments, shares, restacks, or
signups, use the MCP's `post_performance(post_id=...)` for the relevant posts.
For a comparison across many posts, `post_portfolio` and `list_posts` can give
cached aggregate metrics without refreshing every body. If the analysis needs
the current source JSON or full text of every published post, call
`pull_own_posts(refresh_published=true)` first.

For the CLI fallback, run an authenticated pull with `--refresh-published` when
those current source files are required:

```bash
python3 /absolute/path/to/scripts/substack_pull.py \
  --config /absolute/path/to/.substack-pull.json \
  pull --refresh-published
```

Normal incremental pulls deliberately exclude engagement and delivery stats
from their change fingerprints, so the `source.stats` values in unchanged local
JSON files can be stale even after a successful pull. A refresh remains
read-only; it re-fetches every published post body and its current dashboard
metadata. Use the refreshed published JSON plus the current draft's readable
Markdown for the comparison, and distinguish observed historical performance
from any forecast.

## Finding writing

When the user asks for a post, its newest version, or analysis of current
writing, call `pull_own_posts` or `pull_public_posts` in the matching mode.
For a public pull, check its job outcome before searching.
Then call `find_post_copies` by title or ID, and `read_post_copy` for the
selected body. For the CLI fallback, search the local index with:

```bash
python3 /absolute/path/to/scripts/substack_pull.py \
  --config /absolute/path/to/.substack-pull.json \
  list --query "words from the title" --limit 10
```

Use `--category drafts`, `scheduled`, or `published` when the user specifies
one. Results are newest first. Prefer the returned `readable_file`; it is a
Markdown rendering of either Substack HTML or its ProseMirror document format.
Open the lossless JSON only when exact structure or metadata matters. If the
title is unknown, list recent posts without `--query`, then choose the newest
plausible match or compare candidates.

Downloaded drafts and scheduled posts are private. Read, quote, or summarize
their contents only when the user asks about them.

## CLI fallback: first-time setup

This setup applies only to authenticated mode. If no usable config exists, run
`doctor` once. Determine the canonical public `*.substack.com` publication URL
and the intended backup directory. A custom reader domain is not accepted
because credentials are sent only to Substack hosts.

Authentication requires macOS Keychain. Give the user an `auth` command to run
in their own terminal; never execute the interactive secret-entry step for
them. They must copy only the cookie value and paste it at the hidden Keychain
prompt:

`substack-notes-pull` reuses this same Keychain entry for the account's draft
and scheduled Notes. Do not create or request a second session for Notes.

- Safari: `connect.sid` under Web Inspector → Storage → Cookies.
- Chrome, Chromium, Brave, or Edge: `substack.sid` under DevTools → Application
  → Storage → Cookies.

```bash
python3 /absolute/path/to/scripts/substack_pull.py \
  --config /absolute/path/to/.substack-pull.json \
  auth --publication https://name.substack.com \
  --directory /absolute/path/to/substack-backup
```

Never ask the user to paste the cookie into chat, a prompt, a file, an
environment variable, or an agent-controlled command. Never print or inspect a
value retrieved from Keychain.

If the backup is inside a Git worktree, verify its exact directory is ignored.
Prefer `.git/info/exclude` for a new local exclusion; ask before changing a
tracked `.gitignore`.

## Safety and recovery

- Use the MCP's read-only post tools above. For the CLI fallback, use only
  `auth`, `pull`, `sync`, `list`, `status`, `configure`, and `doctor`. Public mode
  is `pull --public` or `sync --public`.
- In public mode, never retrieve a Keychain session or send a `Cookie` header.
- Never add publishing, scheduling, editing, deletion, subscriber, or settings
  requests.
- When an item truly disappears remotely, move its generated files to
  `archive/<former-category>/` and remove it from the active category manifest.
  A post found under a different authenticated category is a move, not a
  disappearance: keep the successfully refreshed copy in its current directory
  and remove stale copies from former category directories.
- On `401` or `403`, explain that the browser session expired and provide the
  `auth` command again. Preserve the old Keychain item and local files.
- On a publication/directory mismatch, choose a separate directory instead of
  overwriting another publication's manifest.
- Use `pull_own_posts(refresh_published=true)` or CLI `pull --refresh-published`
  only when the user requests full reconciliation, current source stats for all
  published posts, or a published edit appears absent. Normal pulls already
  detect new drafts, scheduling changes, and exposed editorial changes, but
  not changing engagement or delivery stats.
