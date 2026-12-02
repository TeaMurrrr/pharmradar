"""Совпадения аннотации остаются неподтверждёнными признаками."""

import unittest

from pharmradar.blocks.evidence.abstract_context import abstract_context


class AbstractContextTests(unittest.TestCase):
    def test_alias_boundaries_and_criteria(self):
        protocol = {
            "armsInterventionsModule": {
                "interventions": [
                    {"type": "DRUG", "name": "ARV-766", "otherNames": ["Lux"]},
                ]
            },
            "conditionsModule": {"conditions": ["Prostate Cancer"]},
        }
        article = {
            "pmid": "123",
            "title": "ARV-7660",
            "abstract": [
                {
                    "text": (
                        "Lux in metastatic Prostate Cancer; no BRCA2 mutation."
                    ),
                    "path": "AbstractText[0]",
                },
            ],
        }
        result = abstract_context(article, protocol)
        self.assertEqual(len(result["mentions"]), 2)
        self.assertEqual(result["mentions"][0]["name"], "ARV-766")
        self.assertEqual(result["mentions"][0]["path"], "AbstractText[0]")
        self.assertTrue(result["criteria"]["stage"])
        self.assertEqual(result["status"], "requires_review")
        self.assertTrue(
            result["criteria"]["biomarker"][0]["negation_detected"]
        )

    def test_absence_remains_unknown(self):
        result = abstract_context({"pmid": "123"}, {})
        self.assertEqual(result["mentions"], [])
        self.assertIsNone(result["criteria"]["stage"])
        self.assertEqual(result["status"], "requires_review")
