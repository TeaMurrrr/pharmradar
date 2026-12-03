"""Происхождение предварительных полей и изоляция сбоев модели."""

import unittest
from unittest.mock import patch

from pharmradar.blocks.workbench.card_drafts import (
    draft_card,
    enrich_card,
    summarize_dossier,
)


class CardDraftTests(unittest.TestCase):
    def data(self):
        return {
            "card": {"name": "Drug"},
            "since": "2024-01-01",
            "through": "2024-12-31",
            "sections": [
                {
                    "items": [
                        {
                            "title": "Схема",
                            "text": "Материал",
                            "source_id": 1,
                        }
                    ]
                }
            ],
            "materials": [
                {
                    "proof": {
                        "id": 1,
                        "published": "2024-03-01",
                        "links": [{"url": "https://example.org/study"}],
                    }
                }
            ],
        }

    def test_unknown_sources_and_fabricated_links_are_not_shown(self):
        rows = [
            {
                "key": key,
                "kind": "material",
                "value": value,
                "source_ids": ids,
                "limitations": "Не проверено",
            }
            for key, value, ids in (
                ("mechanism", "Описание механизма", ["1"]),
                ("patent", "Свободен", ["invented"]),
                ("price", "https://invented.org", ["1"]),
                ("vital", "Включён", []),
            )
        ]
        with patch(
            "pharmradar.blocks.workbench.card_drafts.request_json",
            return_value={"fields": rows},
        ):
            fields = draft_card(self.data())
        self.assertEqual(list(fields), ["mechanism"])
        data = self.data()
        data["summary"] = {"card_fields": fields}
        card = enrich_card(
            {
                "rows": [
                    [
                        "Механизм",
                        "1. Преимущество механизма",
                        "Пусто",
                        "",
                    ]
                ]
            },
            data,
        )
        self.assertIn("https://example.org/study", card["rows"][0][3])
        self.assertIn("2024-03-01", card["rows"][0][3])
        self.assertIn("не проверен", card["rows"][0][3])

    def test_failure_does_not_discard_profile(self):
        with (
            patch(
                "pharmradar.blocks.workbench.card_drafts.summarize_cohorts",
                return_value={"scheme": {"text": "Схема"}},
            ),
            patch(
                "pharmradar.blocks.workbench.card_drafts.request_json",
                side_effect=OSError("offline"),
            ),
        ):
            result = summarize_dossier(self.data())
        self.assertEqual(result["scheme"]["text"], "Схема")
        self.assertEqual(result["card_fields"], {})
        self.assertIn("не получены", result["card_fields_message"])
