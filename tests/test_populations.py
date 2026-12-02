"""Досье получает популяцию и схему из протокола связанной публикации."""

import json
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock

from pharmradar.blocks.evidence.populations import population_sections
from pharmradar.blocks.identity.cards import list_cards
from pharmradar.blocks.monitoring.repository import initialize
from pharmradar.blocks.workbench.dossier import build_dossier, dossier_inputs
from pharmradar.blocks.workbench.reports import load_report, load_trial_context
from pharmradar.database import connect


class PopulationTests(unittest.TestCase):
    def test_population_preserves_zero_false_and_unknown(self):
        sections = population_sections(
            {
                "eligibilityModule": {
                    "minimumAge": "18 Years",
                    "sex": "MALE",
                    "healthyVolunteers": False,
                },
                "designModule": {
                    "enrollmentInfo": {"count": 0, "type": "ESTIMATED"}
                },
            }
        )
        text = sections[0][1]
        self.assertIn("18 Years", text)
        self.assertIn("healthyVolunteers): нет", text)
        self.assertIn("(count): 0", text)
        self.assertIn("ESTIMATED", text)
        self.assertIn("eligibilityCriteria): не указано", text)
        self.assertIn(
            "healthyVolunteers): не указано", population_sections({})[0][1]
        )

    def test_publication_dossier_loads_trial_once_for_drug_and_disease(self):
        study = {
            "protocolSection": {
                "identificationModule": {"nctId": "NCT04898634"},
                "statusModule": {
                    "lastUpdatePostDateStruct": {"date": "2026-12-01"}
                },
                "eligibilityModule": {
                    "eligibilityCriteria": "COHORT_ONLY_RAM"
                },
                "armsInterventionsModule": {
                    "interventions": [
                        {
                            "name": "Treatment",
                            "description": "REGIMEN_ONLY_RAM",
                        }
                    ]
                },
            }
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "db"
            initialize(path, demo=True)
            with closing(connect(path)) as db:
                for kind, query in (
                    ("drug", "Пасритамиг"),
                    ("disease", "рак предстательной железы"),
                ):
                    card = list_cards(db, kind, query)[0]["id"]
                    inputs = dossier_inputs(
                        db, card, "01/06/2025", "01/06/2025"
                    )
                    # Два сообщения одного протокола запрашивают его один раз.
                    inputs["records"].append(inputs["records"][0])
                    download = Mock(
                        return_value=(json.dumps(study).encode(), 200)
                    )
                    draft = build_dossier(
                        inputs,
                        load_report,
                        trial_loader=lambda record: load_trial_context(
                            record, download
                        ),
                    )
                    self.assertEqual(
                        sum(
                            "clinicaltrials.gov" in call.args[0]
                            for call in download.call_args_list
                        ),
                        1,
                    )
                    self.assertIn("COHORT_ONLY_RAM", str(draft["sections"][0]))
                    self.assertIn(
                        "REGIMEN_ONLY_RAM", str(draft["sections"][1])
                    )
                    self.assertEqual(
                        len(
                            [
                                m
                                for m in draft["materials"]
                                if m["proof"]["id"] == "NCT04898634"
                            ]
                        ),
                        1,
                    )
                    self.assertNotIn("ONLY_RAM", "\n".join(db.iterdump()))
                    self.assertIn("Версия реестра", str(draft))
                    # Ошибка протокола оставляет материалы публикации.
                    draft = build_dossier(
                        inputs,
                        load_report,
                        trial_loader=Mock(side_effect=OSError("offline")),
                    )
                    self.assertEqual(
                        draft["materials"][-1]["status"], "unavailable"
                    )
                    self.assertEqual(
                        draft["materials"][0]["status"], "available"
                    )
