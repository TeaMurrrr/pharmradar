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
                "quote": "Материал",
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

    def test_details_and_exports_preserve_origin(self):
        import io
        from xml.etree import ElementTree
        from zipfile import ZipFile

        from pharmradar.blocks.workbench.dossier_template import (
            dossier_template,
        )
        from pharmradar.blocks.workbench.excel_dossier import excel_dossier
        from pharmradar.blocks.workbench.word_dossier import word_dossier

        data = self.data()
        data["note"] = "Период событий"
        data["materials"][0]["status"] = "available"
        data["materials"][0]["links"] = [
            {"title": "Протокол", "url": "https://example.org/actual"}
        ]
        data["summary"] = {
            "card_fields_meta": {
                "model": "test-model",
                "generated_at": "2026-12-03T10:00:00+00:00",
            },
            "card_fields": {
                "mechanism": {
                    "value": "Предварительное описание механизма",
                    "kind": "material",
                    "source_ids": ["1"],
                    "limitations": "Дозы не сопоставлены",
                },
                "recommendation": {
                    "value": "Продолжить изучение кандидата",
                    "kind": "scenario",
                    "source_ids": [],
                    "limitations": "Спрос не рассчитан",
                },
            },
        }
        report = dossier_template(data)
        details = report["cases"][1]["rows"][-1]
        self.assertIn("описание механизма", details[1])
        self.assertIn("https://example.org/actual", details[2])
        self.assertNotIn("https://example.org/study", details[2])
        self.assertIn("test-model", details[2])
        self.assertIn("2026-12-03T10:00:00+00:00", details[2])
        self.assertIn("Сценарное допущение", report["cases"][4]["rows"][-1][2])
        for export in (word_dossier, excel_dossier):
            with ZipFile(io.BytesIO(export(report))) as archive:
                xml = "\n".join(
                    " ".join(
                        ElementTree.fromstring(archive.read(name)).itertext()
                    )
                    for name in archive.namelist()
                    if name.endswith(".xml")
                )
            self.assertIn("Предварительное описание механизма", xml)
            self.assertIn("test-model", xml)
            self.assertIn("Сценарное допущение", xml)

    def test_existing_source_without_quote_is_model_knowledge(self):
        with patch(
            "pharmradar.blocks.workbench.card_drafts.request_json",
            return_value={
                "fields": [
                    {
                        "key": "mechanism",
                        "kind": "material",
                        "value": "Предполагаемый механизм",
                        "source_ids": ["1"],
                        "quote": "Несуществующая цитата",
                        "limitations": "Нужна проверка",
                    }
                ]
            },
        ):
            result = draft_card(self.data())
        self.assertEqual(result["mechanism"]["kind"], "model")
        self.assertEqual(result["mechanism"]["quote"], "")
