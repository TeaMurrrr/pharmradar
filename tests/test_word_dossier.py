"""Word-образец задаёт пять кейсов для экрана и скачиваемого документа."""

import hashlib
import io
import unittest
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from pharmradar.blocks.workbench.dossier_template import (
    CASE_TITLES,
    TEMPLATE_NAME,
    dossier_template,
)
from pharmradar.blocks.workbench.word_dossier import word_dossier
from pharmradar.database import ROOT


class WordDossierTests(unittest.TestCase):
    def report(self):
        return dossier_template(
            {
                "card": {"name": "Проверка <&>"},
                "since": "2025-01-01",
                "through": "2025-01-31",
                "note": "Период событий",
                "sections": [],
                "materials": [],
                "summary": {
                    "message": "Черновик",
                    "scheme": {
                        "text": "Учебная схема",
                        "population": "Группа",
                    },
                    "russian_cohort": {
                        "source": "Qwen",
                        "count": 0,
                        "year": 2024,
                        "measure": "eligible_patients",
                        "population_match": "target",
                    },
                },
            }
        )

    def test_native_template_and_no_example_numbers(self):
        path = ROOT / "examples" / TEMPLATE_NAME
        before = hashlib.sha256(path.read_bytes()).hexdigest()
        report = self.report()
        self.assertEqual(
            [c["title"] for c in report["cases"]], list(CASE_TITLES)
        )
        self.assertEqual(report["cases"][0]["rows"][2][1], "0")
        body = word_dossier(report)
        with ZipFile(io.BytesIO(body)) as output, ZipFile(path) as source:
            xml = output.read("word/document.xml")
            namespaces = dict(
                entry
                for _, entry in ET.iterparse(
                    io.BytesIO(xml), events=("start-ns",)
                )
            )
            doc = ET.fromstring(xml)
            ignored = doc.get(
                "{http://schemas.openxmlformats.org/markup-compatibility/2006}Ignorable",
                "",
            ).split()
            self.assertTrue(set(ignored) <= namespaces.keys())
            self.assertIn(
                b"<Relationships ", output.read("word/_rels/document.xml.rels")
            )
            text = "".join(doc.itertext())
            for title in CASE_TITLES:
                self.assertIn(title, text)
            self.assertIn("Проверка <&>", text)
            self.assertNotIn("59 405", text)
            self.assertEqual(len(doc.findall(".//{*}tbl")), 5)
            self.assertEqual(
                output.read("word/styles.xml"), source.read("word/styles.xml")
            )
            self.assertEqual(
                ET.tostring(doc.find(".//{*}sectPr")),
                ET.tostring(
                    ET.fromstring(source.read("word/document.xml")).find(
                        ".//{*}sectPr"
                    )
                ),
            )
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), before)

    def test_export_checks_links_and_handles_unknown_data(self):
        report = self.report()
        report["sources"] = [
            {
                "id": "NCT",
                "name": "Документ",
                "published": None,
                "status": "available",
                "links": [
                    {"title": "Источник", "url": "https://example.org/study"}
                ],
            }
        ]
        with ZipFile(io.BytesIO(word_dossier(report))) as output:
            rels = ET.fromstring(output.read("word/_rels/document.xml.rels"))
            self.assertTrue(
                any(
                    r.get("Target") == "https://example.org/study"
                    for r in rels
                )
            )
        report["sources"][0]["links"][0]["url"] = "javascript:alert(1)"
        with self.assertRaises(ValueError):
            word_dossier(report)

    def test_local_export_route_uses_ready_report(self):
        import json
        from email.message import Message
        from unittest.mock import Mock, patch

        from pharmradar.blocks.workbench.web import Handler

        payload = json.dumps(self.report(), ensure_ascii=False).encode()
        headers = Message()
        headers["Host"] = "127.0.0.1:8765"
        headers["Origin"] = "http://127.0.0.1:8765"
        headers["Content-Type"] = "application/json"
        headers["Content-Length"] = str(len(payload))
        request = Mock(path="/api/dossier/export", headers=headers)
        request.rfile = io.BytesIO(payload)
        request.server.server_port = 8765
        with patch("pharmradar.blocks.workbench.web.load_report") as loader:
            Handler.do_POST(request)
            loader.assert_not_called()
        body, mime = request.send_body.call_args.args
        self.assertIn("wordprocessingml", mime)
        self.assertEqual(
            request.send_body.call_args.kwargs["attachment"],
            "pharmradar-dossier.docx",
        )
        with ZipFile(io.BytesIO(body)) as document:
            self.assertIn("word/document.xml", document.namelist())
