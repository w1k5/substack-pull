from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from substack_pull import (
    ApiClient,
    PullError,
    SyncEngine,
    build_parser,
    collect_local_posts,
    find_readable,
    load_config,
    normalize_publication,
    paginate_public_posts,
    require_substack_host,
    save_config,
)


class RateLimitTests(unittest.TestCase):
    def test_read_requests_respect_retry_after_and_stop_for_long_wait(self):
        response = urllib.error.HTTPError(
            "https://example.substack.com/api/v1/posts", 429, "Too Many Requests",
            {"Retry-After": "45"}, None,
        )
        self.assertEqual(ApiClient._rate_limit_delay(response, 0), 45)
        response.headers["Retry-After"] = "3600"
        with self.assertRaisesRegex(PullError, "long pause"):
            ApiClient._rate_limit_delay(response, 0)


class MockState:
    def __init__(self):
        self.drafts = [
            {
                "id": 10,
                "draft_title": "Draft one",
                "draft_updated_at": "2026-08-01T00:00:00Z",
                "comment_count": 99,
            }
        ]
        self.scheduled = [
            {
                "id": 20,
                "draft_title": "Tomorrow",
                "draft_updated_at": "2026-08-02T00:00:00Z",
                "trigger_at": "2026-09-01T12:00:00Z",
            }
        ]
        self.published = [
            {"id": 30, "title": "Old", "slug": "old", "post_date": "2026-01-01"},
            {"id": 31, "title": "New", "slug": "new", "post_date": "2026-02-01"},
            {"id": 32, "title": "Newest", "slug": "newest", "post_date": "2026-03-01"},
        ]
        self.requests: list[str] = []
        self.cookies: list[str | None] = []


class MockHandler(BaseHTTPRequestHandler):
    server: "MockServer"

    def log_message(self, format, *args):
        return

    def send_json(self, value, status=200):
        payload = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        self.server.state.requests.append(self.path)
        self.server.state.cookies.append(self.headers.get("Cookie"))
        query = urllib.parse.parse_qs(parsed.query)

        lists = {
            "/api/v1/post_management/drafts": self.server.state.drafts,
            "/api/v1/post_management/scheduled": self.server.state.scheduled,
            "/api/v1/post_management/published": self.server.state.published,
        }
        if path == "/api/v1/archive":
            items = self.server.state.published
            offset = int(query.get("cursor", ["start:0"])[0].split(":")[1])
            limit = int(query["limit"][0])
            if "offset" in query or limit > 25:
                self.send_json({"error": "Invalid archive pagination"}, status=400)
                return
            next_offset = offset + limit
            self.send_json({"posts": items[offset:next_offset],
                            "nextCursor": f"start:{next_offset}" if next_offset < len(items) else None})
            return
        if path in lists:
            items = lists[path]
            offset = int(query.get("offset", [0])[0])
            limit = int(query.get("limit", [50])[0])
            self.send_json(
                {
                    "posts": items[offset : offset + limit],
                    "offset": offset,
                    "limit": limit,
                    "total": len(items),
                }
            )
            return

        if path.startswith("/api/v1/drafts/") and path.endswith("/scheduled_release"):
            post_id = path.split("/")[-2]
            self.send_json([{"draft_id": int(post_id), "trigger_at": "2026-09-01T12:00:00Z"}])
            return
        if path.startswith("/api/v1/drafts/"):
            post_id = path.rsplit("/", 1)[-1]
            self.send_json(
                {
                    "id": int(post_id),
                    "draft_title": f"Draft {post_id}",
                    "draft_body": f"<p>Body {post_id}</p>",
                }
            )
            return
        if path.startswith("/api/v1/posts/by-id/"):
            post_id = path.rsplit("/", 1)[-1]
            self.send_json(
                {
                    "post": {
                        "id": int(post_id),
                        "title": f"Post {post_id}",
                        "body_html": f"<p>Published {post_id}</p>",
                    }
                }
            )
            return
        self.send_json({"error": "not found"}, status=404)


class MockServer(ThreadingHTTPServer):
    def __init__(self, state):
        super().__init__(("127.0.0.1", 0), MockHandler)
        self.state = state


class ServerFixture:
    def __enter__(self):
        self.state = MockState()
        self.server = MockServer(self.state)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        host, port = self.server.server_address
        self.url = f"http://{host}:{port}"
        return self

    def __exit__(self, exc_type, exc, tb):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)


class NormalizeTests(unittest.TestCase):
    def test_adds_https_and_removes_paths(self):
        self.assertEqual(
            normalize_publication("writer.substack.com/archive"),
            "https://writer.substack.com",
        )

    def test_rejects_insecure_remote_url(self):
        with self.assertRaises(PullError):
            normalize_publication("http://writer.substack.com")

    def test_refuses_to_send_auth_to_custom_domain(self):
        with self.assertRaises(PullError):
            require_substack_host("https://newsletter.example.com")

    def test_accepts_substack_subdomain(self):
        require_substack_host("https://writer.substack.com")

    def test_directory_flag_and_legacy_output_alias(self):
        parser = build_parser()
        preferred = parser.parse_args(["pull", "--directory", "/preferred"])
        current = parser.parse_args(["sync", "--directory", "/new/place"])
        legacy = parser.parse_args(["sync", "--output", "/old/name"])
        short = parser.parse_args(["sync", "-d", "/short"])
        self.assertEqual(preferred.directory, "/preferred")
        self.assertEqual(current.directory, "/new/place")
        self.assertEqual(legacy.directory, "/old/name")
        self.assertEqual(short.directory, "/short")

    def test_pull_accepts_public_mode(self):
        args = build_parser().parse_args(
            ["pull", "--public", "--publication", "writer.substack.com"]
        )
        self.assertTrue(args.public)
        self.assertEqual(args.publication, "writer.substack.com")

    def test_list_command_accepts_search_and_category(self):
        args = build_parser().parse_args(
            ["list", "--query", "roses", "--category", "drafts", "--limit", "3"]
        )
        self.assertEqual(args.query, "roses")
        self.assertEqual(args.category, "drafts")
        self.assertEqual(args.limit, 3)

    def test_old_output_config_migrates_to_directory(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "config.json"
            path.write_text(
                json.dumps(
                    {
                        "publication": "https://writer.substack.com",
                        "output": "old-backup",
                    }
                )
            )
            config = load_config(path, None)
            self.assertEqual(config["directory"], "old-backup")
            save_config(path, config)
            saved = json.loads(path.read_text())
            self.assertEqual(saved["directory"], "old-backup")
            self.assertNotIn("output", saved)


class ApiClientTests(unittest.TestCase):
    def test_post_json_sends_a_json_query_with_the_saved_session(self):
        requests = []

        def opener(request, timeout):
            requests.append(request)
            return BytesIO(b'{"timeseries":[]}')

        api = ApiClient("https://writer.substack.com", "test-session",
                        request_delay=0, opener=opener)
        result = api.post_json("/api/v1/publication/stats/growth/partial-timeseries",
                               {"sources": ["substack"]})
        self.assertEqual(result, {"timeseries": []})
        self.assertEqual(requests[0].get_method(), "POST")
        self.assertEqual(json.loads(requests[0].data), {"sources": ["substack"]})
        self.assertEqual(requests[0].get_header("Content-type"), "application/json")
        self.assertIn("connect.sid=test-session", requests[0].get_header("Cookie"))


class SyncTests(unittest.TestCase):
    def make_engine(self, fixture, output):
        api = ApiClient(fixture.url, "test-session", request_delay=0)
        return SyncEngine(
            api,
            Path(output),
            page_limit=2,
            now=lambda: "2026-08-29T12:00:00Z",
        )

    def test_session_value_is_sent_under_safari_and_chromium_cookie_names(self):
        with ServerFixture() as fixture:
            api = ApiClient(fixture.url, "browser-session", request_delay=0)

            api.get_json("/api/v1/post_management/drafts?offset=0&limit=1")

            self.assertEqual(
                fixture.state.cookies[-1],
                "connect.sid=browser-session; substack.sid=browser-session",
            )

    def test_public_client_never_sends_a_cookie(self):
        with ServerFixture() as fixture:
            api = ApiClient(fixture.url, request_delay=0)

            paginate_public_posts(api, limit=2)

            self.assertTrue(fixture.state.cookies)
            self.assertEqual(set(fixture.state.cookies), {None})

    def test_public_sync_fetches_only_public_published_posts(self):
        with ServerFixture() as fixture, tempfile.TemporaryDirectory() as temp:
            api = ApiClient(fixture.url, request_delay=0)
            engine = SyncEngine(
                api,
                Path(temp),
                page_limit=2,
                public_only=True,
                now=lambda: "2026-08-29T12:00:00Z",
            )

            summary = engine.sync()

            self.assertEqual(summary["mode"], "public")
            self.assertEqual(set(summary["categories"]), {"published"})
            self.assertEqual(summary["categories"]["published"]["fetched"], 3)
            self.assertTrue((Path(temp) / "published" / "32.json").is_file())
            self.assertTrue((Path(temp) / "published" / "32.md").is_file())
            self.assertTrue(
                all(cookie is None for cookie in fixture.state.cookies)
            )
            self.assertFalse(
                any("post_management" in request for request in fixture.state.requests)
            )
            self.assertFalse(
                any("/drafts/" in request for request in fixture.state.requests)
            )

            fixture.state.requests.clear()
            second = engine.sync()
            self.assertEqual(second["categories"]["published"]["fetched"], 0)
            self.assertFalse(
                any("/posts/by-id/" in request for request in fixture.state.requests)
            )

    def test_public_archive_page_cap_checkpoints_then_resumes(self):
        with ServerFixture() as fixture, tempfile.TemporaryDirectory() as temp:
            engine = SyncEngine(
                ApiClient(fixture.url, request_delay=0), Path(temp),
                page_limit=2, public_only=True,
                now=lambda: "2026-08-29T12:00:00Z",
            )
            first = engine.sync(max_pages=1)

            self.assertTrue(first["incomplete"])
            self.assertEqual(first["public_archive"]["pages"], 1)
            self.assertEqual(first["public_archive"]["stop_reason"], "max_pages")
            self.assertEqual(first["resume_cursor"], "start:2")

            fixture.state.requests.clear()
            resumed = engine.sync()

            self.assertFalse(resumed.get("incomplete", False))
            self.assertEqual(resumed["categories"]["published"]["fetched"], 1)
            self.assertTrue(any("cursor=start%3A2" in request for request in fixture.state.requests))

    def test_public_archive_item_cap_sets_page_limit_and_resumes(self):
        with ServerFixture() as fixture, tempfile.TemporaryDirectory() as temp:
            engine = SyncEngine(
                ApiClient(fixture.url, request_delay=0), Path(temp),
                page_limit=2, public_only=True,
                now=lambda: "2026-08-29T12:00:00Z",
            )
            first = engine.sync(max_items=1)

            self.assertTrue(first["incomplete"])
            self.assertEqual(first["public_archive"]["items"], 1)
            self.assertEqual(first["resume_cursor"], "start:1")

            resumed = engine.sync()

            self.assertTrue(resumed["complete"])
            self.assertEqual(resumed["categories"]["published"]["fetched"], 2)

    def test_first_sync_paginates_and_writes_all_categories(self):
        with ServerFixture() as fixture, tempfile.TemporaryDirectory() as temp:
            summary = self.make_engine(fixture, temp).sync()

            self.assertEqual(summary["categories"]["drafts"]["fetched"], 1)
            self.assertEqual(summary["categories"]["scheduled"]["fetched"], 1)
            self.assertEqual(summary["categories"]["published"]["fetched"], 3)
            self.assertTrue((Path(temp) / "drafts" / "10.json").is_file())
            self.assertTrue((Path(temp) / "drafts" / "10.html").is_file())
            self.assertTrue((Path(temp) / "drafts" / "10.md").is_file())
            self.assertTrue((Path(temp) / "scheduled" / "20.json").is_file())
            self.assertTrue((Path(temp) / "published" / "32.json").is_file())
            self.assertTrue((Path(temp) / ".sync" / "state.json").is_file())
            self.assertEqual(summary["directory"], str(Path(temp).resolve()))
            self.assertEqual(
                summary["categories"]["drafts"]["fetched_items"][0]["title"],
                "Draft one",
            )
            readable = summary["categories"]["drafts"]["fetched_items"][0]["readable_file"]
            self.assertEqual(Path(readable).parts[-2:], ("drafts", "10.md"))

            published_list_requests = [
                request
                for request in fixture.state.requests
                if request.startswith("/api/v1/post_management/published")
            ]
            self.assertEqual(len(published_list_requests), 2)

    def test_unchanged_second_sync_skips_body_requests(self):
        with ServerFixture() as fixture, tempfile.TemporaryDirectory() as temp:
            engine = self.make_engine(fixture, temp)
            engine.sync()
            fixture.state.requests.clear()

            summary = engine.sync()

            self.assertEqual(summary["categories"]["published"]["fetched"], 0)
            self.assertEqual(summary["categories"]["published"]["unchanged"], 3)
            body_requests = [
                request
                for request in fixture.state.requests
                if "/drafts/" in request or "/posts/by-id/" in request
            ]
            self.assertEqual(body_requests, [])

    def test_unchanged_sync_backfills_readable_file_without_body_request(self):
        with ServerFixture() as fixture, tempfile.TemporaryDirectory() as temp:
            engine = self.make_engine(fixture, temp)
            engine.sync()
            readable = Path(temp) / "drafts" / "10.md"
            readable.unlink()
            fixture.state.requests.clear()

            summary = engine.sync()

            self.assertTrue(readable.is_file())
            self.assertEqual(
                summary["categories"]["drafts"]["readable_backfilled"], 1
            )
            body_requests = [
                request
                for request in fixture.state.requests
                if request.startswith("/api/v1/drafts/")
            ]
            self.assertEqual(body_requests, [])

    def test_only_new_or_edited_items_are_refetched(self):
        with ServerFixture() as fixture, tempfile.TemporaryDirectory() as temp:
            engine = self.make_engine(fixture, temp)
            engine.sync()
            fixture.state.requests.clear()
            fixture.state.drafts[0]["draft_updated_at"] = "2026-08-30T00:00:00Z"
            fixture.state.scheduled[0]["draft_updated_at"] = "2026-08-31T00:00:00Z"
            fixture.state.scheduled[0]["trigger_at"] = "2026-09-02T12:00:00Z"
            fixture.state.published.append(
                {"id": 33, "title": "Latest", "slug": "latest", "post_date": "2026-04-01"}
            )

            summary = engine.sync()

            self.assertEqual(summary["categories"]["drafts"]["fetched"], 1)
            self.assertEqual(summary["categories"]["scheduled"]["fetched"], 1)
            self.assertEqual(summary["categories"]["published"]["fetched"], 1)
            body_requests = [
                request
                for request in fixture.state.requests
                if "/drafts/" in request or "/posts/by-id/" in request
            ]
            self.assertEqual(
                sorted(body_requests),
                sorted(
                    [
                        "/api/v1/drafts/10",
                        "/api/v1/drafts/20",
                        "/api/v1/drafts/20/scheduled_release",
                        "/api/v1/posts/by-id/33",
                    ]
                ),
            )

    def test_missing_remote_item_is_archived_locally(self):
        with ServerFixture() as fixture, tempfile.TemporaryDirectory() as temp:
            engine = self.make_engine(fixture, temp)
            engine.sync()
            existing = Path(temp) / "published" / "30.json"
            self.assertTrue(existing.is_file())
            fixture.state.published = fixture.state.published[1:]

            summary = engine.sync()

            self.assertEqual(
                summary["categories"]["published"]["archived"], 1
            )
            self.assertFalse(existing.exists())
            archived = Path(temp) / "archive" / "published" / "30.json"
            self.assertTrue(archived.is_file())
            with (Path(temp) / ".sync" / "state.json").open() as handle:
                state = json.load(handle)
            self.assertEqual(
                state["archive"]["published"]["30"]["remote_status"], "archived"
            )

    def test_refresh_published_forces_only_published_bodies(self):
        with ServerFixture() as fixture, tempfile.TemporaryDirectory() as temp:
            engine = self.make_engine(fixture, temp)
            engine.sync()
            fixture.state.requests.clear()

            summary = engine.sync(refresh_published=True)

            self.assertEqual(summary["categories"]["drafts"]["fetched"], 0)
            self.assertEqual(summary["categories"]["scheduled"]["fetched"], 0)
            self.assertEqual(summary["categories"]["published"]["fetched"], 3)

    def test_local_post_listing_returns_recent_readable_files(self):
        with ServerFixture() as fixture, tempfile.TemporaryDirectory() as temp:
            self.make_engine(fixture, temp).sync()

            posts = collect_local_posts(Path(temp), category="drafts")

            self.assertEqual(len(posts), 1)
            self.assertEqual(posts[0]["title"], "Draft one")
            self.assertEqual(Path(posts[0]["readable_file"]).parts[-2:], ("drafts", "10.md"))


class ReadableBodyTests(unittest.TestCase):
    def test_prosemirror_json_string_becomes_markdown(self):
        document = {
            "type": "doc",
            "content": [
                {
                    "type": "paragraph",
                    "content": [
                        {"type": "text", "text": "He brought "},
                        {
                            "type": "text",
                            "marks": [{"type": "em"}],
                            "text": "roses",
                        },
                        {"type": "text", "text": "."},
                    ],
                },
                {"type": "horizontal_rule"},
                {
                    "type": "paragraph",
                    "content": [{"type": "text", "text": "I went home."}],
                },
            ],
        }

        title, markdown = find_readable(
            {"draft_title": "Whole Foods Roses", "draft_body": json.dumps(document)}
        )

        self.assertEqual(title, "Whole Foods Roses")
        self.assertIn("He brought *roses*.", markdown)
        self.assertIn("---", markdown)
        self.assertIn("I went home.", markdown)


if __name__ == "__main__":
    unittest.main()
