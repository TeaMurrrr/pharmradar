"""Проверки переноса сверенного анализа публикаций в измерения."""

import unittest

from pharmradar.blocks.evidence.outcomes import outcome_rows
from pharmradar.blocks.evidence.publications import reviewed_outcome_rows


class ReviewedOutcomeTests(unittest.TestCase):
    def test_date_scope_and_distinct_counts(self):
        self.assertEqual(
            reviewed_outcome_rows("NCT05067140", "2024-05-29"), []
        )
        self.assertEqual(
            reviewed_outcome_rows("NCT00000000", "2026-01-01"), []
        )
        rows = reviewed_outcome_rows("NCT05067140", "2024-05-30")
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(
            (row["numerator"], row["denominators"][0]["value"]), (14, 28)
        )
        self.assertEqual(
            (row["treated_count"], row["biomarker_count"]), (103, 30)
        )
        self.assertEqual(len(row["publication_urls"]), 2)
        self.assertFalse(row["summary_eligible"])

    def test_empty_registry_still_has_publication(self):
        rows = outcome_rows(
            {
                "protocolSection": {
                    "identificationModule": {"nctId": "NCT05067140"}
                }
            }
        )
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["drug"], "ARV-766")
