"""Публикации привязаны к протоколу, историческая сверка — к одному исходу."""

import json
import unittest
from unittest.mock import Mock

from pharmradar.blocks.monitoring.adapters import US_TRIALS
from pharmradar.blocks.workbench.reports import load_report


class PublicationTests(unittest.TestCase):
    def report(self, nct, refs):

        study = {
            "protocolSection": {
                "identificationModule": {"nctId": nct},
                "referencesModule": {"references": refs},
            }
        }
        record = {
            "study_id": nct,
            "adapter": US_TRIALS,
            "published": None,
            "links": [],
        }
        download = Mock(return_value=(json.dumps(study).encode(), 200))
        report = load_report(record, download)
        self.assertEqual(
            sum(
                "clinicaltrials.gov" in call.args[0]
                for call in download.call_args_list
            ),
            1,
        )
        return report

    def test_reference_roles_and_repeated_pmid(self):
        report = self.report(
            "NCT00000001",
            [
                {"type": "RESULT", "pmid": "42", "citation": "First"},
                {"type": "BACKGROUND", "pmid": "42", "citation": "Second"},
                {"type": "DERIVED", "pmid": "12/3"},
            ],
        )
        links = [link["url"] for link in report["links"]]
        self.assertEqual(links.count("https://pubmed.ncbi.nlm.nih.gov/42/"), 1)
        self.assertNotIn("12/3", str(links))
        self.assertIn("Справочная литература", str(report["sections"]))
        self.assertNotIn("Историческая сверка", str(report["sections"]))

    def test_arv_abstract_has_one_review_with_two_sources(self):
        report = self.report("NCT05067140", [])
        reviews = [
            s
            for s in report["sections"]
            if s["title"].startswith("Историческая сверка")
        ]
        self.assertEqual(len(reviews), 1)
        for part in ("15/12/2023", "28", "14", "PSA50"):
            self.assertIn(part, reviews[0]["text"])
        self.assertIn("234518", str(report["links"]))
        self.assertIn("16_suppl.5011", str(report["links"]))
