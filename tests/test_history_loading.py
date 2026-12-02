"""Дедупликация сохраняет публикации, а загрузка ограничивает параллелизм."""

import threading
import unittest

from pharmradar.blocks.workbench.candidate_selection import (
    focused_history,
    loaded_entries,
    prepared_entries,
    sufficiently_described,
)


class HistoryLoadingTests(unittest.TestCase):
    def entry(self, key, nct, loader, source="ClinicalTrials.gov"):
        return (
            {
                "proof": {"id": key, "source": source},
                "locator": {"study_id": nct},
            },
            loader,
        )

    def test_merge_trials_but_keep_publications(self):
        entries = [
            self.entry(1, "NCT00000001", None),
            self.entry(2, "NCT00000001", None),
            self.entry(3, "NCT00000001", None, source="Publication"),
        ]
        merged = prepared_entries(entries)
        self.assertEqual(len(merged), 2)
        self.assertEqual(
            [
                p["id"]
                for r, _ in merged
                if len(r["related_proofs"]) == 2
                for p in r["related_proofs"]
            ],
            [1, 2],
        )

    def test_four_sources_run_together_and_one_failure_keeps_others(self):
        barrier = threading.Barrier(4)
        active = 0
        maximum = 0
        lock = threading.Lock()

        def loader(locator):
            nonlocal active, maximum
            with lock:
                active += 1
                maximum = max(maximum, active)
            barrier.wait(timeout=3)
            with lock:
                active -= 1
            if locator["study_id"] == "0":
                raise ValueError("unavailable")
            return {"sections": []}

        entries = [self.entry(i, str(i), loader) for i in range(4)]
        metrics = {"requests": 0, "cache_hits": 0}
        results = list(loaded_entries(entries, {}, {}, None, "Drug", metrics))
        self.assertEqual(maximum, 4)
        self.assertEqual(sum(r[2] is not None for r in results), 1)
        self.assertEqual(metrics["requests"], 4)

    def test_cached_protocol_never_calls_loader(self):
        def loader(_):
            self.fail("Cache must prevent network call")

        entries = [self.entry(1, "NCT00000001", loader)]
        metrics = {"requests": 0, "cache_hits": 0}
        report = {"sections": []}
        results = list(
            loaded_entries(
                entries, {}, {"NCT00000001": report}, None, "Drug", metrics
            )
        )
        self.assertIs(results[0][1], report)
        self.assertEqual(metrics, {"requests": 0, "cache_hits": 1})

    def test_old_approval_filters_only_known_other_disease_trials(self):
        approval = {
            "kind": "registration",
            "type_label": "Одобрение FDA",
            "proof": {"source": "Drugs@FDA", "event_date": "2010-01-01"},
        }
        relevant = {"kind": "trial", "disease_ids": [1]}
        other = {"kind": "trial", "disease_ids": [2]}
        unknown = {"kind": "trial", "disease_ids": []}
        records = [approval, relevant, other, unknown]
        kept, count = focused_history(records, {1}, "2026-12-02")
        self.assertEqual(kept, [approval, relevant, unknown])
        self.assertEqual(count, 1)
        self.assertEqual(
            focused_history(records, set(), "2026-12-02")[0], records
        )
        approval["type_label"] = "Предварительное одобрение FDA"
        self.assertEqual(focused_history(records, {1}, "2026-12-02")[1], 0)

    def test_planned_or_incomplete_endpoints_do_not_stop_search(self):
        study = {
            "protocolSection": {
                "designModule": {
                    "phases": ["PHASE3"],
                    "designInfo": {"allocation": "RANDOMIZED"},
                }
            },
            "resultsSection": {
                "adverseEventsModule": {"timeFrame": "24 weeks"},
                "outcomeMeasuresModule": {
                    "outcomeMeasures": [
                        {
                            "type": "PRIMARY",
                            "timeFrame": "24 weeks",
                            "groups": [{"id": "A"}, {"id": "B"}],
                            "denoms": [
                                {
                                    "units": "Participants",
                                    "counts": [
                                        {"groupId": "A", "value": "100"},
                                        {"groupId": "B", "value": "100"},
                                    ],
                                }
                            ],
                            "classes": [
                                {
                                    "categories": [
                                        {
                                            "measurements": [
                                                {
                                                    "groupId": "A",
                                                    "value": "20",
                                                },
                                                {
                                                    "groupId": "B",
                                                    "value": "30",
                                                },
                                            ]
                                        }
                                    ]
                                }
                            ],
                        }
                    ]
                },
            },
        }
        self.assertTrue(sufficiently_described(study))
        study["resultsSection"]["outcomeMeasuresModule"]["outcomeMeasures"][0][
            "denoms"
        ] = []
        self.assertFalse(sufficiently_described(study))
