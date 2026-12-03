"""Карточка по образцу не переносит его числа или чужую эффективность."""

import unittest

from pharmradar.blocks.evidence.publications import reviewed_outcome_rows
from pharmradar.blocks.workbench.product_card import product_card


class ProductCardTests(unittest.TestCase):
    def test_structure_and_target_result(self):
        data = {
            "card": {"name": "ARV-766"},
            "indication": {"name": "Prostate Cancer"},
            "clinical_results": reviewed_outcome_rows(
                "NCT05067140", "2024-05-30"
            ),
        }
        card = product_card(data)
        text = str(card)
        self.assertIn("14", text)
        self.assertIn("28 Participants", text)
        self.assertIn("17. Итоговое заключение", text)
        self.assertIn("Не подтверждено прямым сравнением", text)
        for sample in ("350 000", "468", "2029", "Ралинепаг"):
            self.assertNotIn(sample, text)
        data["card"]["name"] = "Другой препарат"
        self.assertFalse(
            any(
                "Наблюдавшийся результат:" in r[1]
                for r in product_card(data)["rows"]
            )
        )
