"""Различие пустого поиска, сбоя и ограниченной выдачи PubMed."""

import json
import unittest

from pharmradar.blocks.monitoring.pubmed import search_publications


class PubmedTests(unittest.TestCase):
    def test_success_and_limit(self):
        def download(url):
            self.assertIn("retmax=10", url)
            return json.dumps(
                {"esearchresult": {"count": "12", "idlist": ["123", "456"]}}
            ), {}

        result = search_publications("NCT05067140", download)
        self.assertEqual(result["status"], "available")
        self.assertTrue(result["truncated"])
        self.assertEqual(result["ids"], ["123", "456"])

    def test_empty_is_not_failure(self):
        empty = search_publications(
            "NCT05067140",
            lambda _: ('{"esearchresult":{"count":"0","idlist":[]}}', {}),
        )
        failed = search_publications("NCT05067140", lambda _: ("{}", {}))
        self.assertEqual(empty["status"], "empty")
        self.assertEqual(failed["status"], "unavailable")
        self.assertIsNone(failed["count"])
