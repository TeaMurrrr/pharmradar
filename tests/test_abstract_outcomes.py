"""Дроби кандидатов не заимствуют знаменатели из соседних предложений."""

import unittest

from pharmradar.blocks.evidence.abstract_outcomes import abstract_outcomes


class AbstractOutcomeTests(unittest.TestCase):
    def extract(self, text, label="RESULTS"):
        return abstract_outcomes(
            {
                "pmid": "123",
                "abstract": [
                    {"text": text, "label": label, "path": "AbstractText[0]"},
                ],
            }
        )

    def test_explicit_fraction_and_zero(self):
        text = "PSA50 was achieved by 14 of 28 evaluable patients."
        row = self.extract(text)[0]
        self.assertEqual((row["numerator"], row["denominator"]), (14, 28))
        self.assertEqual(text[row["start"] : row["end"]], row["quote"])
        self.assertFalse(row["summary_eligible"])
        self.assertEqual(
            self.extract("ORR in 0 of 28 patients.")[0]["numerator"], 0
        )

    def test_ambiguous_missing_and_invalid_are_not_extracted(self):
        for text in (
            "PSA50 was 50%. 28 patients were evaluable.",
            "PSA50 in 14 of 28 patients; ORR in 2 of 10 patients.",
            "PSA50 in 30 of 28 patients.",
            "PSA50 in 0 of 0 patients.",
            "PSA50 in 14/28 patients.",
        ):
            self.assertEqual(self.extract(text), [])
        self.assertEqual(
            self.extract("PSA50 in 14 of 28 patients.", "METHODS"), []
        )
