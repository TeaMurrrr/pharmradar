"""Проверка точного сопоставления вмешательств с группами исследования."""

import json
import unittest
from unittest.mock import Mock

from pharmradar.blocks.evidence.regimens import regimen_sections
from pharmradar.blocks.monitoring.adapters import US_TRIALS
from pharmradar.blocks.workbench.dossier import build_dossier
from pharmradar.blocks.workbench.reports import load_report


class RegimenTests(unittest.TestCase):
    def test_regimens_reach_dossier_without_mixing_control_and_treatment(self):
        protocol = {
            "identificationModule": {"nctId": "NCT00000001"},
            "armsInterventionsModule": {
                "armGroups": [
                    {"label": "Arm A", "type": "EXPERIMENTAL"},
                    {"label": "Arm AB", "type": "PLACEBO_COMPARATOR"},
                ],
                "interventions": [
                    {
                        "type": "DRUG",
                        "name": "Treatment",
                        "description": "10 mg twice daily for 4 weeks",
                        "armGroupLabels": ["Arm A"],
                    },
                    {
                        "type": "DRUG",
                        "name": "Placebo",
                        "description": "Placebo daily",
                        "armGroupLabels": ["Arm AB"],
                    },
                ],
            },
        }
        download = Mock(
            return_value=(
                json.dumps({"protocolSection": protocol}).encode(),
                200,
            )
        )
        locator = {
            "study_id": "NCT00000001",
            "adapter": US_TRIALS,
            "published": None,
            "links": [],
        }
        inputs = {
            "card": {"id": 1, "name": "Treatment"},
            "since": "2025-01-01",
            "through": "2025-01-31",
            "events": [],
            "records": [{"proof": {"id": 1}, "locator": locator}],
        }
        draft = build_dossier(
            inputs, lambda record: load_report(record, download)
        )
        items = [
            i
            for i in draft["sections"][1]["items"]
            if i["title"] == "Препарат и схема лечения"
        ]
        self.assertEqual(len(items), 2)
        self.assertIn("10 mg twice daily", items[0]["text"])
        self.assertNotIn("Placebo daily", items[0]["text"])
        self.assertNotIn("10 mg", items[1]["text"])
        self.assertIn("interventions[1]", items[1]["text"])
        self.assertFalse(
            any(
                i["title"] == "Препарат и схема лечения"
                for i in draft["sections"][2]["items"]
            )
        )

    def test_unlinked_intervention_keeps_unknown_group_and_dose(self):
        protocol = {
            "armsInterventionsModule": {
                "interventions": [
                    {"name": "Treatment", "armGroupLabels": ["A"]}
                ]
            }
        }
        sections = regimen_sections(protocol)
        self.assertEqual(len(sections), 1)
        self.assertIn("требует проверки: A", sections[0][1])
        self.assertIn("description отсутствует", sections[0][1])

    def test_absent_regimen_is_explicit(self):
        self.assertIn("нет описаний", regimen_sections({})[0][1])


class InterventionRoleTests(unittest.TestCase):
    def test_role_uses_exact_groups_and_keeps_background_ambiguous(self):
        from pharmradar.blocks.evidence.regimens import intervention_roles

        roles = intervention_roles(
            {
                "armsInterventionsModule": {
                    "armGroups": [
                        {"label": "Treatment", "type": "EXPERIMENTAL"},
                        {"label": "Control", "type": "ACTIVE_COMPARATOR"},
                    ],
                    "interventions": [
                        {"name": "New", "armGroupLabels": ["Treatment"]},
                        {"name": "Known", "armGroupLabels": ["Control"]},
                        {
                            "name": "Shared",
                            "armGroupLabels": ["Treatment", "Control"],
                        },
                        {"name": "Unknown", "armGroupLabels": ["Other"]},
                    ],
                }
            }
        )
        self.assertIn("экспериментальной", roles[0]["role"])
        self.assertEqual(roles[1]["role"], "Активный контроль")
        self.assertIn("нескольких типов", roles[2]["role"])
        self.assertIn("требует проверки", roles[3]["role"])
        self.assertIn("interventions[1]", roles[1]["path"])
