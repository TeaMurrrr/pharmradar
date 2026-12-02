"""Отбор сохраняет причины, расширяет период и не подменяет пробелы отказом."""

import copy
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock, patch

from pharmradar.blocks.evidence.selection import assess, decide, registry_gate
from pharmradar.blocks.identity.cards import list_cards
from pharmradar.blocks.monitoring.repository import initialize
from pharmradar.blocks.workbench.candidate_selection import (
    history_inputs,
    seed_candidates,
    select_candidates,
)
from pharmradar.blocks.workbench.dossier_template import dossier_template
from pharmradar.database import connect


def context(**overrides):
    values = {
        "relevance": "yes",
        "role": "candidate",
        "maturity": "mature",
        "result": "support",
        "safety": "acceptable",
        "value": "unmet_need",
    }
    values.update(overrides)
    result = {
        "assessment_complete": True,
        "regimen": "Drug + background",
        "population": "Biomarker X, line 2",
        "facts": {
            k: {
                "value": v,
                "source": "1",
                "quote": "verified evidence endpoint 28 patients at 24 weeks",
            }
            for k, v in values.items()
        },
    }

    result["facts"]["result"].update(
        endpoint="endpoint", denominator="28 patients", timeframe="24 weeks"
    )
    return result


class SelectionTests(unittest.TestCase):
    def test_gate_requires_all_conditions_and_preserves_negative_results(self):
        self.assertEqual(decide(context())["status"], "include")
        cases = [
            ({"relevance": "no"}, "exclude", "F1"),
            ({"role": "comparator"}, "exclude", "F2"),
            ({"role": "background"}, "exclude", "F2"),
            ({"safety": "blocking"}, "exclude", "F3"),
            ({"result": "negative"}, "exclude", "F4"),
            ({"maturity": "early"}, "watch", "F7"),
            ({"result": "absent"}, "watch", "F8"),
            ({"result": "incomplete"}, "review", "F9"),
            ({"safety": "unknown"}, "review", "F10"),
            ({"value": "none"}, "exclude", "F11"),
            ({"value": "unknown"}, "review", "F12"),
        ]
        for fields, status, rule in cases:
            with self.subTest(fields=fields):
                result = decide(context(**fields))
                self.assertEqual(
                    (result["status"], result["rule"]), (status, rule)
                )
        self.assertEqual(
            decide(context(), incomplete=True)["status"], "review"
        )
        self.assertEqual(decide({})["status"], "review")

    def test_invalid_citations_cannot_admit_candidate(
        self,
    ):
        valid = context()
        requester = Mock(return_value={"complete": True, "contexts": [valid]})
        materials = [
            {
                "id": "1",
                "text": "Text: verified evidence endpoint "
                "28 patients at 24 weeks.",
            }
        ]
        result = assess({}, {}, materials, requester=requester)
        self.assertEqual(decide(result[0])["status"], "include")
        for corruption in (
            {"source": "fake"},
            {"quote": "invented evidence"},
            {"value": ["support"]},
        ):
            broken = copy.deepcopy(valid)
            broken["facts"]["result"].update(corruption)
            requester.return_value = {"complete": True, "contexts": [broken]}
            parsed = assess({}, {}, materials, requester=requester)
            self.assertEqual(decide(parsed[0])["status"], "review")

    def test_extract_interventions_not_devices_or_placebo(self):
        study = {
            "protocolSection": {
                "identificationModule": {"nctId": "NCT00000001"},
                "armsInterventionsModule": {
                    "interventions": [
                        {"name": "A", "type": "DRUG"},
                        {"name": "B", "type": "BIOLOGICAL"},
                        {"name": "Placebo", "type": "DRUG"},
                        {"name": "Device", "type": "DEVICE"},
                    ]
                },
            }
        }
        reports = [{"report": {"studies": [study, study]}}]
        seeds = seed_candidates(reports, {"kind": "disease"})
        self.assertEqual([s["name"] for s in seeds], ["A", "B"])
        seeds = seed_candidates(reports, {"kind": "drug", "name": "A"})
        self.assertEqual([s["name"] for s in seeds], ["A"])

    def test_history_has_no_lower_boundary_and_does_not_write(
        self,
    ):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "db"
            initialize(path, demo=True)
            with closing(connect(path)) as db:
                before = db.iterdump()
                before = "\n".join(before)
                card = list_cards(db, "drug", "Пасритамиг")[0]
                history, _ = history_inputs(db, [card["name"]], "2025-06-30")
                self.assertTrue(history["records"])
                self.assertTrue(
                    all(
                        (r["proof"]["published"] or r["proof"]["event_date"])
                        <= "2025-06-30"
                        for r in history["records"]
                    )
                )
            inputs = {
                "card": card,
                "records": [],
                "events": [],
                "since": "2025-01-01",
                "through": "2025-01-31",
            }
            assessor = Mock(return_value=[context()])
            loader = Mock(side_effect=ValueError("offline"))
            result = select_candidates(
                inputs,
                [],
                path,
                loader,
                loader,
                assessor=assessor,
                evaluated_on="2025-06-30",
            )
            self.assertFalse(loader.called)
            self.assertEqual(result["rows"][0]["status"], "review")
            with closing(connect(path)) as db:
                self.assertEqual(before, "\n".join(db.iterdump()))

    def test_only_admitted_contexts_are_in_main_comparison(self):
        admitted = {"drug": "Drug", **decide(context())}
        rejected = {"drug": "Other", **decide(context(maturity="early"))}
        report = dossier_template(
            {
                "card": {"name": "Disease"},
                "since": "2024-01-01",
                "through": "2024-01-31",
                "note": "Note",
                "sections": [],
                "selection": {
                    "rows": [admitted, rejected],
                    "note": "History checked",
                },
            }
        )
        self.assertEqual(len(report["cases"][2]["rows"]), 1)
        self.assertIn("F13", report["cases"][2]["rows"][0][2])
        self.assertTrue(any("F7" in e["text"] for e in report["evidence"]))

    def test_expanded_protocols_without_results_skip_model(self):
        def study(nct):
            return {
                "protocolSection": {
                    "identificationModule": {"nctId": nct},
                    "designModule": {"phases": ["PHASE2"]},
                    "armsInterventionsModule": {
                        "interventions": [{"type": "DRUG", "name": "A"}]
                    },
                }
            }

        seed = {
            "record": {"proof": {"id": "seed"}, "locator": {}},
            "report": {"studies": [study("NCT00000001")]},
        }
        old = {"studies": [study("NCT00000002")], "sections": [], "links": []}
        history = {
            "records": [
                {
                    "proof": {"id": i, "source": "ClinicalTrials.gov"},
                    "locator": {
                        "study_id": "NCT00000002",
                        "adapter": "unknown",
                    },
                }
                for i in [1, 2]
            ]
        }
        loader = Mock(return_value=old)
        assessor = Mock(return_value=[context()])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "db"
            initialize(path)
            with patch(
                "pharmradar.blocks.workbench.candidate_selection.history_inputs",
                return_value=(history, []),
            ):
                result = select_candidates(
                    {"card": {"kind": "disease", "name": "Disease"}},
                    [seed],
                    path,
                    loader,
                    loader,
                    assessor=assessor,
                )
        self.assertEqual(loader.call_count, 1)
        assessor.assert_not_called()
        self.assertEqual(result["model_calls"], 0)
        self.assertIn("NCT00000002", str(result["evidence"]))
        self.assertEqual(result["rows"][0]["rule"], "F8")

    def test_missing_denominator_and_phase_one_prevent_admission(self):
        raw = context()
        raw["facts"]["result"].pop("denominator")
        materials = [{"id": "1", "text": raw["facts"]["result"]["quote"]}]
        requester = Mock(return_value={"complete": True, "contexts": [raw]})
        parsed = assess({}, {}, materials, requester=requester)
        self.assertEqual(decide(parsed[0])["status"], "review")
        requester.return_value = {"complete": True, "contexts": [context()]}
        materials[0]["phases"] = ["PHASE1"]
        parsed = assess({}, {}, materials, requester=requester)
        self.assertEqual(decide(parsed[0])["status"], "watch")

    def test_local_gate_checks_all_protocols_before_skipping_model(self):
        candidate = {"name": "A"}
        signals = {"outcomes": True, "control_only": False, "alert": False}
        early = {"registry": signals, "id": "early", "phases": ["PHASE1"]}
        mature = {**early, "id": "later", "phases": ["PHASE3"]}
        self.assertEqual(
            registry_gate(candidate, [early], False)["rule"], "F7"
        )
        for extra in (
            mature,
            {"id": "publication"},
            {**early, "registry": {**signals, "alert": True}},
        ):
            self.assertIsNone(registry_gate(candidate, [early, extra], False))
        control = {**mature, "registry": {**signals, "control_only": True}}
        self.assertEqual(
            registry_gate(candidate, [control], False)["rule"], "F2"
        )
        self.assertIsNone(registry_gate(candidate, [control, mature], False))

    def test_reviewed_result_precedes_empty_registry(self):
        registry = {"outcomes": False, "control_only": False, "alert": False}
        item = {"id": "trial", "registry": registry, "phases": ["PHASE2"]}
        candidate = {"name": "A"}
        registry["reviews"] = [{"text": "Результат подгруппы"}]
        row = registry_gate(candidate, [item], False)
        self.assertEqual((row["status"], row["rule"]), ("review", "P1"))
        self.assertIn("Результат подгруппы", row["reason"])
        registry["outcomes"] = True
        self.assertIsNone(registry_gate(candidate, [item], False))
