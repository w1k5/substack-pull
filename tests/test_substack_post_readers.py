"""Contract checks for the two post reader response shapes."""

import unittest
from unittest.mock import Mock

from substack_local.analytics.service import AnalyticsService
from substack_local.analytics.client import PullError


class PostReaderTests(unittest.TestCase):
    def setUp(self):
        self.api = Mock()
        self.service = AnalyticsService(self.api, Mock())

    def test_likers_are_paged_from_the_reactors_array(self):
        self.api.get_json.return_value = [
            {"id": 1, "name": "First", "photo_url": "https://example.com/avatar"},
            {"id": 2, "name": "Second", "primary_publication": {"name": "Newsletter"}},
        ]
        page = self.service.post_likers("123", limit=1)
        self.api.get_json.assert_called_once_with("/api/v1/post/123/reactors")
        self.assertEqual(page, {
            "post_id": "123", "available_count": 2, "next_offset": 1,
            "readers": [{"id": 1, "name": "First"}],
        })
        last = self.service.post_likers("123", limit=1, offset=page["next_offset"])
        self.assertEqual(last["readers"], [{"id": 2, "name": "Second"}])
        self.assertIsNone(last["next_offset"])

    def test_growth_totals_can_exceed_the_available_names(self):
        self.api.get_json.return_value = {
            "signups": {"total": 9, "users": [
                {"id": 1, "name": "Free reader", "handle": "freereader", "email": "private@example.com"},
            ]},
            "subscribes": {"totals": {"subscribes": 1}, "users": [
                {"id": 2, "name": "Paid reader"},
            ]},
        }
        free = self.service.post_subscribers("123")
        self.api.get_json.assert_called_once_with("/api/v1/post_management/detail/123/growth")
        self.assertEqual(free["readers"], [{"id": 1, "name": "Free reader", "handle": "freereader"}])
        self.assertEqual((free["attributed_count"], free["available_count"]), (9, 1))
        paid = self.service.post_subscribers("123", subscription="paid")
        self.assertEqual(paid["readers"], [{"id": 2, "name": "Paid reader"}])

    def test_invalid_params_and_upstream_payloads_are_reported(self):
        with self.assertRaises(ValueError):
            self.service.post_likers("../123")
        with self.assertRaises(ValueError):
            self.service.post_subscribers("123", subscription="trial")
        with self.assertRaises(ValueError):
            self.service.post_likers("123", offset=-1)
        self.api.get_json.assert_not_called()
        self.api.get_json.return_value = {"signups": {"total": 0}}
        self.assertEqual(self.service.post_subscribers("123")["readers"], [])
        with self.assertRaises(PullError):
            self.service.post_likers("123")
