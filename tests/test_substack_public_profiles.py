import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from substack_local.workflows import public_profiles as profiles


class PublicProfileTests(unittest.TestCase):
    def setUp(self):
        workspace = self.enterContext(tempfile.TemporaryDirectory())
        self.directory = Path(workspace)
        self.enterContext(patch.object(profiles.backups, "ROOT", self.directory))
        self.api = self.enterContext(patch.object(profiles, "ApiClient")).return_value
        self.author = {"id": 504687967, "handle": "jakobschuetz", "name": "Jakob Schütz"}
        self.api.get_text.return_value = (
            '<script id="preloads-json">' + json.dumps({"profile": self.author}) + '</script>'
        )
        self.publication = "https://nightlynote5.substack.com"
        self.posts = [
            {"id": str(index), "canonical_url": f"{self.publication}/p/{index}",
             "post_date": "2026-05-12T23:09:07Z", "publishedBylines": [{"id": author}]}
            for index, author in [(197420817, 504687967), (2, 504687967),
                                  (3, 504687967), (4, 504687967), (5, 123)]
        ]
        notes = self.enterContext(patch.object(profiles.backups, "_published_note_backup"))
        public = Mock(PullError=profiles.PullError)
        public.collect_local_notes.return_value = [
            {"id": str(index), "date": "2026-06-12T13:09:45Z",
             "permalink": f"https://substack.com/@jakobschuetz/note/c-{index}", "preview": "Note"}
            for index in range(10, 13)
        ]
        notes.return_value = public, {}, self.directory
        self.pull_posts = self.enterContext(patch.object(profiles.backups, "pull_public_posts"))
        self.pull_posts.return_value = {"errors": []}
        post_backup = self.enterContext(patch.object(profiles.backups, "_post_backup"))
        puller = Mock()
        post_backup.return_value = puller, {}, self.directory
        rows = []
        for post in self.posts:
            path = self.directory / f"{post['id']}.json"
            path.write_text(json.dumps({"source": post}), encoding="utf-8")
            rows.append({"file": str(path), "id": post["id"], "title": "Essay", "subtitle": "Preview"})
        puller.collect_local_posts.return_value = rows

    def test_handle_discovers_publication_and_filters_shared_archive(self):
        self.api.get_json.return_value = {"items": [{"post": self.posts[0]}]}
        result = profiles.pull_public_profile("@jakobschuetz", progress=Mock())
        self.pull_posts.assert_called_once_with(self.publication, False)
        self.assertEqual((result["notes_found"], result["posts_found"]), (3, 4))
        self.assertFalse(result["incomplete"])
        page = profiles.list_public_profile_items("https://substack.com/@jakobschuetz", "post", 2)
        self.assertEqual((page["total"], page["next_offset"]), (4, 2))
        with patch.object(profiles.backups, "read_post_copy", return_value={"markdown": "Essay"}) as read:
            item = profiles.read_public_profile_item("@jakobschuetz", "post", "197420817")
            self.assertEqual(item["markdown"], "Essay")
            read.assert_called_once_with("197420817", self.publication, 16000)
        with self.assertRaises(LookupError):
            profiles.read_public_profile_item("@jakobschuetz", "post", "5")

    def test_empty_discovery_reports_unknown_until_seed_resolves_publication(self):
        self.api.get_json.return_value = {"items": []}
        result = profiles.pull_public_profile("@jakobschuetz", progress=Mock())
        self.assertEqual(result["notes_found"], 3)
        self.assertIsNone(result["posts_found"])
        self.assertTrue(result["incomplete"])
        self.pull_posts.assert_not_called()

        self.api.get_json.side_effect = [
            {"items": []},
            {"post": self.posts[0], "publication": {"id": 9030450, "name": "Nightly Notes"}},
        ]
        result = profiles.pull_public_profile(
            "@jakobschuetz", "https://substack.com/home/post/p-197420817", progress=Mock()
        )
        self.assertEqual((result["notes_found"], result["posts_found"]), (3, 4))
        self.assertEqual(result["publications"][0]["discovered_from"], "seed_post")
