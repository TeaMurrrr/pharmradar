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

    def test_abstracts_preserve_missing_and_exact_nct(self):
        from pharmradar.blocks.evidence.publications import abstract_evidence
        from pharmradar.blocks.monitoring.pubmed import load_abstracts

        xml = """<PubmedArticleSet><PubmedArticle><MedlineCitation>
        <PMID>123</PMID><Article><ArticleTitle>Trial</ArticleTitle>
        <Abstract><AbstractText Label="RESULTS">NCT05067140 result
        <i>14</i> patients</AbstractText></Abstract></Article>
        </MedlineCitation></PubmedArticle></PubmedArticleSet>"""
        calls = []

        def download(url):
            calls.append(url)
            return xml, {}

        rows = load_abstracts(["123", "456", "123"], download)
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1]["status"], "missing")
        evidence = abstract_evidence("NCT05067140", rows)
        self.assertIn("Точный NCT упомянут", evidence[0][1])
        self.assertIn("14 patients", evidence[0][1])
        self.assertIn("не найдено", evidence[1][1])
        rows[0]["abstract"][0]["text"] = "NCT050671400"
        self.assertIn(
            "не найдено", abstract_evidence("NCT05067140", rows)[0][1]
        )

    def test_bad_xml_and_empty_batch(self):
        from pharmradar.blocks.monitoring.pubmed import load_abstracts

        self.assertEqual(load_abstracts([], None), [])
        rows = load_abstracts(["123"], lambda _: ("broken", {}))
        self.assertEqual(rows[0]["status"], "unavailable")
