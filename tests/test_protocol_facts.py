"""Факты протокола не смешивают препарат, контроль и роль спонсора."""

import unittest

from pharmradar.blocks.evidence.protocol_facts import protocol_facts
from pharmradar.blocks.workbench.dossier import build_dossier


class ProtocolFactsTests(unittest.TestCase):
    def study(self):
        return {
            "protocolSection": {
                "identificationModule": {"nctId": "NCT00000001"},
                "statusModule": {
                    "overallStatus": "RECRUITING",
                    "lastUpdatePostDateStruct": {"date": "2025-02-01"},
                },
                "designModule": {"phases": ["PHASE2"]},
                "sponsorCollaboratorsModule": {
                    "leadSponsor": {"name": "Study sponsor"},
                },
                "armsInterventionsModule": {
                    "armGroups": [
                        {
                            "label": "A",
                            "type": "EXPERIMENTAL",
                            "description": "Target regimen",
                        },
                        {
                            "label": "B",
                            "type": "ACTIVE_COMPARATOR",
                            "description": "Control regimen",
                        },
                    ],
                    "interventions": [
                        {
                            "name": "Target",
                            "type": "DRUG",
                            "otherNames": ["Alias"],
                            "description": "Target tablets 10 mg",
                            "armGroupLabels": ["A"],
                        },
                        {
                            "name": "Control",
                            "type": "DRUG",
                            "description": "Control tablets 50 mg",
                            "armGroupLabels": ["B"],
                        },
                    ],
                },
            },
        }

    def test_exact_identity_own_dose_and_explicit_control(self):
        facts = protocol_facts(self.study(), {"name": "Alias"})
        values = {f["key"]: f["value"] for f in facts}
        self.assertEqual(values["regimen"], "Target tablets 10 mg")
        self.assertEqual(values["comparator"], "Control")
        self.assertEqual(values["sponsor"], "Study sponsor")
        self.assertNotIn("Control tablets 50 mg", str(facts))
        self.assertTrue(
            all(f["path"].startswith("protocolSection.") for f in facts)
        )
        self.assertEqual(protocol_facts(self.study(), {"name": "Targ"}), [])

    def test_selected_control_is_not_its_own_competitor(self):
        facts = protocol_facts(self.study(), {"name": "Control"})
        self.assertFalse(any(f["key"] == "comparator" for f in facts))
        self.assertNotIn("Target tablets 10 mg", str(facts))

    def test_build_without_model_deduplicates_and_fills_card(self):
        inputs = {
            "card": {"name": "Target"},
            "since": "2024-01-01",
            "through": "2024-05-30",
            "events": [],
            "records": [
                {"proof": {"id": i}, "locator": {"study_id": "NCT00000001"}}
                for i in (1, 2)
            ],
        }
        result = build_dossier(
            inputs,
            lambda locator: {
                "studies": [self.study()],
                "sections": [],
                "links": [],
            },
        )
        expected = protocol_facts(self.study(), inputs["card"])
        self.assertEqual(len(result["protocol_facts"]), len(expected))
        card = {r[1]: r for r in result["report"]["product_card"]["rows"]}
        self.assertIn(
            "Target tablets 10 mg", card["5. Особенности формуляции"][2]
        )
        self.assertIn("PHASE2", card["16. Жизненный цикл"][2])
        self.assertIn("2025-02-01", card["16. Жизненный цикл"][3])
        self.assertIn(
            "Историческая применимость", card["16. Жизненный цикл"][3]
        )
        self.assertIn("Control", card["3. Конкуренты / разработчики"][2])
        self.assertIn(
            "Target regimen", str(result["report"]["cases"][1]["rows"])
        )
        self.assertNotIn("summary", result)
