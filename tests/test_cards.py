"""Карточки, двуязычный поиск и отдельное подтверждение алиасов."""

import io
import json
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock, patch

from pharmradar.blocks.identity.aliases import (
    MODEL,
    card_suggestions,
    propose_aliases,
)
from pharmradar.blocks.identity.cards import (
    add_aliases,
    ensure_card,
    get_card,
    list_cards,
)
from pharmradar.blocks.monitoring.catalog import search
from pharmradar.blocks.monitoring.repository import import_bundle, initialize
from pharmradar.blocks.workbench.web import Handler
from pharmradar.database import connect


class CardsTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "cards.sqlite3"
        initialize(self.path)

    def load_trial(
        self,
        db,
        *,
        nct="NCT04736199",
        disease="Prostate cancer",
        published="2025-06-03",
    ):
        """Опубликовать протокол с указанным названием заболевания."""
        bundle = {
            "scope": "Тестовый период",
            "streams": [
                {
                    "country": "US",
                    "kind": "trial",
                    "coverage": "complete",
                    "note": "Тестовый срез",
                    "records": [
                        {
                            "key": nct,
                            "source": "ClinicalTrials.gov",
                            "molecule": "Darolutamide / Placebo",
                            "study_id": nct,
                            "published": published,
                            "type_label": "КИ",
                            "entities": [
                                dict(
                                    kind="drug",
                                    name="Darolutamide",
                                    role="intervention",
                                ),
                                dict(
                                    kind="drug",
                                    name="Placebo",
                                    role="intervention",
                                ),
                                dict(
                                    kind="disease",
                                    name=disease,
                                    role="condition",
                                ),
                            ],
                            "links": [
                                {
                                    "url": "https://clinicaltrials.gov/",
                                    "title": "Протокол",
                                }
                            ],
                        }
                    ],
                }
            ],
        }
        with db:
            import_bundle(db, json.dumps(bundle).encode(), "trial.json")

    def test_russian_alias_finds_english_protocol_without_network(self):
        with closing(connect(self.path)) as db:
            self.load_trial(db)
            self.assertEqual(search(db, q="даролутамид")["total"], 0)
            drug = list_cards(db, "drug")[0]
            with db:
                add_aliases(db, drug["id"], ["Даролутамид"])
            self.load_trial(db)
        with (
            closing(connect(self.path, reader=True)) as db,
            patch("socket.socket.connect", side_effect=AssertionError),
        ):
            result = search(
                db, q="ДАРОЛУТАМИД", through="2025-06-03", kind="trial"
            )
            self.assertEqual(result["total"], 1)
            item = result["items"][0]
            self.assertEqual(item["study_id"], "NCT04736199")
            self.assertEqual(
                {card["name"] for card in item["cards"]},
                {"Darolutamide", "Prostate cancer"},
            )
            self.assertEqual(search(db, card=drug["id"])["total"], 1)
            self.assertEqual(
                search(db, q="03/06/2025 даролутамид")["total"], 1
            )
            self.assertEqual(
                list_cards(db, "drug", "даролу")[0]["id"], drug["id"]
            )

    def test_cancer_search_keeps_distinct_diagnoses(self):
        with closing(connect(self.path)) as db:
            self.load_trial(db)
            self.load_trial(
                db,
                nct="NCT04736200",
                disease="Рак лёгкого",
                published="2025-06-04",
            )
            self.load_trial(db, nct="NCT04736201", disease="Asthma")
        with (
            closing(connect(self.path, reader=True)) as db,
            patch("socket.socket.connect", side_effect=AssertionError),
        ):
            for query in ("РАК", "cancer"):
                with self.subTest(query=query):
                    result = search(db, q=query)
                    self.assertEqual(result["total"], 2)
                    self.assertEqual(
                        [r["study_id"] for r in result["items"]],
                        ["NCT04736200", "NCT04736199"],
                    )
                    cards = list_cards(db, "disease", query)
                    self.assertEqual(
                        {c["name"] for c in cards},
                        {"Prostate cancer", "Рак лёгкого"},
                    )
                    self.assertEqual(
                        search(db, q=query, card=cards[0]["id"])["total"], 1
                    )
                    self.assertEqual(
                        search(db, q=f"{query} 03/06/2025")["total"], 1
                    )
            self.assertEqual(search(db, q="рак лёгкого")["total"], 1)
            self.assertEqual(search(db, q="prostate cancer")["total"], 1)

    def test_local_codes_and_explicit_model_gates(self):
        with closing(connect(self.path)) as db:
            self.load_trial(db)
            drug = list_cards(db, "drug")[0]
            with db:
                add_aliases(db, drug["id"], ["BCD-261"])
            card = get_card(db, drug["id"])
            with patch(
                "pharmradar.blocks.identity.aliases.propose_aliases"
            ) as model:
                self.assertIn("BCD261", card_suggestions(card))
                self.assertEqual(search(db, q="BCD261")["total"], 1)
                self.assertEqual(
                    list_cards(db, "drug", "bcd261")[0]["id"], drug["id"]
                )
                with self.assertRaises(ValueError):
                    card_suggestions(card, "qwen")
                model.assert_not_called()
                disease = list_cards(db, "disease")[0]
                card_suggestions(disease, "qwen")
                model.assert_called_once_with(disease)

    def test_search_uses_all_model_aliases_with_existing_hits(self):
        with closing(connect(self.path)) as db:
            names = ["Test syndrome", "First alternate", "Second alternate"]
            for index, name in enumerate(names):
                self.load_trial(db, nct=f"NCT0473620{index}", disease=name)
            self.load_trial(
                db,
                nct="NCT04736203",
                disease=names[-1],
                published="2025-06-04",
            )
            query = "Test syndrome 03/06/2025"
            self.assertEqual(search(db, q=query)["total"], 1)

            params = {"q": query, "country": "US", "aliases": names}
            result = search(db, **params, limit=2)
            self.assertEqual(result["total"], 3)
            last = search(db, **params, limit=2, offset=2)["items"]
            self.assertEqual(
                {row["study_id"] for row in [*result["items"], *last]},
                {"NCT04736200", "NCT04736201", "NCT04736202"},
            )
            self.assertEqual(
                search(db, **{**params, "country": "RU"})["total"], 0
            )
            card = list_cards(db, "disease", names[1])[0]
            self.assertEqual(search(db, **params, card=card["id"])["total"], 1)
            self.assertEqual(card["aliases"], [])

    def test_alias_request_only_sends_name_and_reports_provider_failure(self):
        handler = object.__new__(Handler)
        handler.json = Mock()
        with patch(
            "pharmradar.blocks.workbench.web.propose_aliases",
            return_value=["Nubeqa", "Даролутамид"],
        ) as model:
            handler.search_aliases({"q": "NCT04736200 03/06/2025"})
            handler.json.assert_called_with({"aliases": [], "queried": False})
            handler.search_aliases({"q": "03/06/2025"})
            model.assert_not_called()
            handler.search_aliases({"q": "Darolutamide 03/06/2025"})
            model.assert_called_once_with(
                {
                    "kind": "поисковое название",
                    "name": "Darolutamide",
                    "aliases": [],
                }
            )
            handler.json.assert_called_with(
                {"aliases": ["Nubeqa", "Даролутамид"], "queried": True}
            )
            model.side_effect = ValueError("Groq сейчас недоступен")
            handler.search_aliases({"q": "Darolutamide"})
            handler.json.assert_called_with(
                {"error": "Groq сейчас недоступен"}, 502
            )

    def test_suggestions_need_confirmation_and_cannot_transfer_alias(self):
        def model(request, *, timeout):
            data = json.loads(request.data)
            self.assertEqual(data["model"], MODEL)
            self.assertEqual(
                request.get_header("User-agent"), "Pharmradar/1.0"
            )
            self.assertEqual(
                request.get_header("Authorization"), "Bearer test"
            )
            self.assertNotIn("test", request.data.decode())
            message = {"aliases": ["Даролутамид", "DAROLUTAMIDE", "Нубека"]}
            return io.BytesIO(
                json.dumps(
                    {
                        "choices": [
                            {"message": {"content": json.dumps(message)}}
                        ]
                    }
                ).encode()
            )

        with closing(connect(self.path)) as db:
            self.load_trial(db)
            card = list_cards(db, "drug")[0]
            with patch.dict("os.environ", {"GROQ_API_KEY": "test"}):
                aliases = propose_aliases(
                    {**card, "kind": "поисковое название"}, opener=model
                )
            self.assertEqual(aliases, ["Даролутамид", "Нубека"])
            self.assertEqual(get_card(db, card["id"])["aliases"], [])
            with db:
                other = ensure_card(db, "drug", "Нубека")
            with self.assertRaises(ValueError), db:
                add_aliases(db, card["id"], aliases)
            self.assertEqual(get_card(db, card["id"])["aliases"], [])
            self.assertEqual(get_card(db, other)["name"], "Нубека")

    def test_migration_preserves_event_id_and_link(self):
        with closing(connect(self.path)) as db:
            self.load_trial(db)
            first = search(db)["items"][0]
            with db:
                for table in ("event_cards", "card_names", "cards"):
                    db.execute(f"DROP TABLE {table}")
                db.execute("PRAGMA user_version=2")
            self.assertEqual(search(db)["items"][0]["id"], first["id"])
        initialize(self.path)
        initialize(self.path)
        with closing(connect(self.path, reader=True)) as db:
            item = search(db)["items"][0]
            self.assertEqual(first, item)
            self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())
