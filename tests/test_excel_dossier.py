"""XLSX сохраняет разделы и источники без выполнения текста как формул."""

import io
import unittest
from unittest.mock import patch

from openpyxl import load_workbook

from pharmradar.blocks.workbench.dossier_template import dossier_template
from pharmradar.blocks.workbench.excel_dossier import excel_dossier
from pharmradar.blocks.workbench.web import require_drug


def sample_report():
    report = dossier_template(
        {
            "card": {"kind": "drug", "name": "ARV-766"},
            "indication": {"name": "Prostate Cancer"},
            "since": "2024-05-01",
            "through": "2024-05-30",
            "note": "Историческая применимость требует проверки",
        }
    )
    report["evidence"] = [
        {
            "title": "PSA50",
            "text": "=1+2\n14 из 28",
            "source_id": "NCT05067140",
        }
    ]
    report["sources"] = [
        {
            "id": "NCT05067140",
            "name": "ClinicalTrials.gov",
            "published": "2024-05-30",
            "status": "available",
            "links": [
                {
                    "title": "Протокол",
                    "url": "https://clinicaltrials.gov/study/NCT05067140",
                }
            ],
        }
    ]
    return report


class ExcelDossierTests(unittest.TestCase):
    def test_roundtrip_sources_and_literal_formula(self):
        book = load_workbook(io.BytesIO(excel_dossier(sample_report())))
        self.assertEqual(len(book.sheetnames), 10)
        self.assertEqual(book["Материалы"]["D6"].value, "=1+2")
        self.assertEqual(book["Материалы"]["D6"].data_type, "s")
        self.assertEqual(book["Материалы"]["D7"].value, "14 из 28")
        self.assertEqual(
            book["Источники"]["G6"].hyperlink.target,
            "https://clinicaltrials.gov/study/NCT05067140",
        )
        self.assertEqual(book["Пациенты РФ"].freeze_panes, "C6")
        self.assertFalse(book["Досье"].sheet_view.showGridLines)

    def test_only_drug_at_public_boundary(self):
        with patch(
            "pharmradar.blocks.workbench.web.get_card",
            return_value={"kind": "disease"},
        ):
            with self.assertRaises(ValueError):
                require_drug(None, 1)
        with patch(
            "pharmradar.blocks.workbench.web.get_card",
            return_value={"kind": "drug"},
        ):
            require_drug(None, 1)

    def test_http_export_uses_excel_content_type(self):
        import json
        from email.message import Message
        from unittest.mock import Mock

        from pharmradar.blocks.workbench.web import Handler

        request = Mock()
        request.path = "/api/dossier/export.xlsx"
        request.server.server_port = 8765
        request.headers = Message()
        body = json.dumps(sample_report()).encode()
        for key, value in {
            "Host": "localhost:8765",
            "Origin": "http://localhost:8765",
            "Content-Type": "application/json",
            "Content-Length": str(len(body)),
        }.items():
            request.headers[key] = value
        request.rfile = io.BytesIO(body)
        Handler.do_POST(request)
        args = request.send_body.call_args.args
        self.assertIn("spreadsheetml.sheet", args[1])
        self.assertEqual(
            len(load_workbook(io.BytesIO(args[0])).sheetnames), 10
        )
