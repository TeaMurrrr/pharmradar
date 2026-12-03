"""Безопасность сохраняет отдельные знаменатели и неизвестные значения."""

import io
import unittest
from xml.etree import ElementTree
from zipfile import ZipFile

from pharmradar.blocks.evidence.safety import safety_rows
from pharmradar.blocks.workbench.dossier import build_dossier
from pharmradar.blocks.workbench.excel_dossier import excel_dossier
from pharmradar.blocks.workbench.safety_display import safety_table
from pharmradar.blocks.workbench.word_dossier import word_dossier


class SafetyTests(unittest.TestCase):
    def study(self):
        return {
            "protocolSection": {
                "identificationModule": {"nctId": "NCT00000001"},
                "statusModule": {
                    "lastUpdatePostDateStruct": {"date": "2025-03-01"},
                    "resultsFirstPostDateStruct": {"date": "2025-01-15"},
                },
            },
            "resultsSection": {
                "adverseEventsModule": {
                    "timeFrame": "30 days",
                    "frequencyThreshold": "5",
                    "description": "Safety population",
                    "eventGroups": [
                        {
                            "id": "EG0",
                            "title": "Treatment",
                            "seriousNumAffected": 0,
                            "seriousNumAtRisk": 10,
                            "deathsNumAffected": 1,
                            "deathsNumAtRisk": 12,
                            "otherNumAffected": 3,
                        },
                        {
                            "id": "EG1",
                            "title": "Control",
                            "seriousNumAffected": 2,
                            "seriousNumAtRisk": 9,
                        },
                    ],
                    "seriousEvents": [{"stats": [{"numAffected": 100}]}],
                }
            },
        }

    def test_group_counts_not_event_sums(self):
        rows = safety_rows(self.study())
        self.assertEqual(len(rows), 4)
        self.assertEqual((rows[0]["count"], rows[0]["denominator"]), (0, 10))
        death = next(r for r in rows if r["metric"] == "deaths")
        self.assertEqual(death["denominator"], 12)
        self.assertIn("deathsNumAtRisk", death["denominator_path"])
        other = next(r for r in rows if r["metric"] == "other")
        self.assertIsNone(other["denominator"])
        displayed = safety_table(rows)
        self.assertIn("0 / 10", displayed[0][1])
        self.assertIn("3 / Не указано", str(displayed))
        self.assertIn("Порог публикации", str(displayed))
        self.assertIn("все причины", str(displayed))
        self.assertEqual(safety_rows({}), [])

    def test_dossier_deduplicates_and_exports_in_clinical_case(self):
        inputs = {
            "card": {"name": "Target"},
            "events": [],
            "since": "2024-01-01",
            "through": "2024-05-30",
            "records": [
                {"proof": {"id": i}, "locator": {"study_id": "NCT00000001"}}
                for i in (1, 2)
            ],
        }
        result = build_dossier(
            inputs,
            lambda record: {
                "studies": [self.study()],
                "sections": [],
                "links": [],
            },
        )
        self.assertEqual(len(result["safety_results"]), 4)
        clinical = result["report"]["cases"][2]
        self.assertFalse(
            any(row[0] == "Безопасность" for row in clinical["rows"])
        )
        self.assertIn("0 / 10", str(clinical))
        self.assertIn("2025-03-01", str(clinical))
        self.assertIn("eventGroups[0].seriousNumAffected", str(clinical))
        card = result["report"]["product_card"]
        self.assertEqual(sum(r[0] == "Безопасность" for r in card["rows"]), 4)

        for export in (word_dossier, excel_dossier):
            with ZipFile(io.BytesIO(export(result["report"]))) as archive:
                text = " ".join(
                    " ".join(
                        ElementTree.fromstring(archive.read(name)).itertext()
                    )
                    for name in archive.namelist()
                    if name.endswith(".xml")
                )
            self.assertIn("0 / 10", text)
            self.assertIn("eventGroups[0].seriousNumAffected", text)
            self.assertIn("все причины", text)
