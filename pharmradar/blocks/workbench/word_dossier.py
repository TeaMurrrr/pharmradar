"""Экспорт пяти кейсов досье в копию исходного Word-шаблона."""

import copy
import io
import re
from datetime import date
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from pharmradar.database import ROOT

from .console import day_label
from .dossier_template import CASE_TITLES, TEMPLATE_NAME

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
RELS = "http://schemas.openxmlformats.org/package/2006/relationships"
ET.register_namespace("w", W)
ET.register_namespace("r", R)
ET.register_namespace("", RELS)


def word_dossier(report):
    """Вернуть DOCX с оформлением образца, используя готовые данные отчёта."""
    validate_report(report)
    with ZipFile(ROOT / "examples" / TEMPLATE_NAME) as source:
        raw_document = source.read("word/document.xml")
        namespaces = dict(
            entry
            for _, entry in ET.iterparse(
                io.BytesIO(raw_document), events=("start-ns",)
            )
        )
        for prefix, uri in namespaces.items():
            ET.register_namespace(prefix, uri)
        document = ET.fromstring(raw_document)
        body = document.find(f"{{{W}}}body")
        prototypes = {}
        for paragraph in body.findall(f".//{{{W}}}p"):
            style = paragraph.find(f"{{{W}}}pPr/{{{W}}}pStyle")
            if style is not None:
                prototypes.setdefault(style.get(f"{{{W}}}val"), paragraph)
        body_tables = body.findall(f"{{{W}}}tbl")
        table = body_tables[0]
        prototypes["Summarycell"] = (
            table.findall(f"{{{W}}}tr")[0]
            .findall(f"{{{W}}}tc")[1]
            .find(f"{{{W}}}p")
        )
        section = copy.deepcopy(body.find(f"{{{W}}}sectPr"))
        relations = ET.fromstring(source.read("word/_rels/document.xml.rels"))
        body.clear()

        def paragraph(text, style="Summarytext"):
            sample = prototypes[style]
            result = ET.Element(f"{{{W}}}p")
            props = sample.find(f"{{{W}}}pPr")
            if props is not None:
                result.append(copy.deepcopy(props))
            run = ET.SubElement(result, f"{{{W}}}r")
            runs = sample.findall(f"{{{W}}}r")
            run_props = runs[-1].find(f"{{{W}}}rPr") if runs else None
            if run_props is not None:
                run.append(copy.deepcopy(run_props))
            # XML не допускает управляющие символы из стороннего текста.
            text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", str(text))
            lines = text.split("\n")
            for i, line in enumerate(lines):
                if i:
                    ET.SubElement(run, f"{{{W}}}br")
                ET.SubElement(run, f"{{{W}}}t").text = line
            return result

        def add_table(case):
            result = ET.Element(f"{{{W}}}tbl")
            props = table.find(f"{{{W}}}tblPr")
            result.append(copy.deepcopy(props))
            grid = ET.SubElement(result, f"{{{W}}}tblGrid")
            widths = (2300, 4200, 3138)
            for width in widths:
                ET.SubElement(
                    grid, f"{{{W}}}gridCol", {f"{{{W}}}w": str(width)}
                )
            for index, values in enumerate([case["headers"], *case["rows"]]):
                row = ET.SubElement(result, f"{{{W}}}tr")
                if index == 0:
                    row_props = ET.SubElement(row, f"{{{W}}}trPr")
                    ET.SubElement(row_props, f"{{{W}}}tblHeader")
                for col, value in enumerate(values):
                    cell = ET.SubElement(row, f"{{{W}}}tc")
                    sample_table = body_tables[2] if index == 0 else table
                    cells = sample_table.findall(f"{{{W}}}tr")[0].findall(
                        f"{{{W}}}tc"
                    )
                    sample_cell = cells[min(col, len(cells) - 1)]
                    props = copy.deepcopy(sample_cell.find(f"{{{W}}}tcPr"))
                    width = props.find(f"{{{W}}}tcW")
                    if width is not None:
                        width.set(f"{{{W}}}w", str(widths[col]))
                    cell.append(props)
                    style = "Summarycell"
                    if index == 0:
                        node = sample_cell.find(
                            f"{{{W}}}p/{{{W}}}pPr/{{{W}}}pStyle"
                        )
                        if node is not None:
                            style = node.get(f"{{{W}}}val")
                    cell.append(paragraph(value, style))
            body.append(result)

        body.append(paragraph(report["title"], "Title"))
        body.append(paragraph(report["period"], "CaseIntro"))
        body.append(paragraph(report["message"], "Summarytext"))
        body.append(paragraph(report["note"], "Summarytext"))
        for index, case in enumerate(report["cases"], 1):
            body.append(paragraph(f"{index}  {case['title']}", "Heading1"))
            for text in case["paragraphs"]:
                body.append(paragraph(text))
            add_table(case)
            if index == 3:
                for item in report["evidence"]:
                    body.append(
                        paragraph(
                            f"{item['title']} — источник {item['source_id']}",
                            "Summaryhead",
                        )
                    )
                    body.append(paragraph(item["text"]))

        body.append(paragraph("Материалы и ссылки", "Heading1"))
        if not report["sources"]:
            body.append(paragraph("Материалы источников не загружены."))
        for item in report["sources"]:
            body.append(
                paragraph(f"{item['id']} — {item['name']}", "Sourcegroup")
            )
            body.append(
                paragraph(
                    "Дата публикации "
                    + day_label(item.get("published"))
                    + (
                        "; материал недоступен"
                        if item.get("status") == "unavailable"
                        else ""
                    ),
                    "Summarytext",
                )
            )
            for link in item["links"]:
                ident = "dossierLink" + str(len(relations))
                ET.SubElement(
                    relations,
                    f"{{{RELS}}}Relationship",
                    {
                        "Id": ident,
                        "Type": R + "/hyperlink",
                        "Target": link["url"],
                        "TargetMode": "External",
                    },
                )
                para = paragraph(link["title"], "Sourcelinks")
                hyperlink = ET.Element(
                    f"{{{W}}}hyperlink", {f"{{{R}}}id": ident}
                )
                for run in list(para.findall(f"{{{W}}}r")):
                    para.remove(run)
                    hyperlink.append(run)
                para.append(hyperlink)
                body.append(para)
        body.append(section)
        # Ignorable содержит имена префиксов, которые ElementTree может
        # убрать при отсутствии элементов этого пространства имён.
        serialized = ET.tostring(document)
        for prefix in document.get(
            "{http://schemas.openxmlformats.org/markup-compatibility/2006}Ignorable",
            "",
        ).split():
            if f"xmlns:{prefix}=".encode() not in serialized:
                document.set("xmlns:" + prefix, namespaces[prefix])
        output = io.BytesIO()
        with ZipFile(output, "w") as target:
            for part in source.infolist():
                data = source.read(part.filename)
                if part.filename == "word/document.xml":
                    data = ET.tostring(
                        document, encoding="utf-8", xml_declaration=True
                    )
                elif part.filename == "word/_rels/document.xml.rels":
                    data = ET.tostring(
                        relations, encoding="utf-8", xml_declaration=True
                    )
                elif part.filename.startswith(
                    ("word/header", "word/footer")
                ) and part.filename.endswith(".xml"):
                    data = data.replace(
                        "АНАЛИТИКА РПЖ".encode(), "ДОСЬЕ".encode()
                    )
                    data = data.replace(
                        "Кейсы участников".encode(), "Досье".encode()
                    )
                target.writestr(copy.copy(part), data)
        return output.getvalue()


def validate_report(report):
    """Проверить поля полученного из браузера отчёта перед OOXML-экспортом."""
    try:
        for key in ("title", "period", "message", "note"):
            if not isinstance(report[key], str):
                raise ValueError("Неверное поле отчёта")
        if [c["title"] for c in report["cases"]] != list(CASE_TITLES):
            raise ValueError("Неверный шаблон досье")
        for case in report["cases"]:
            if len(case["headers"]) != 3:
                raise ValueError("Неверная таблица")
            for text in case["paragraphs"] + case["headers"]:
                if not isinstance(text, str):
                    raise ValueError("Неверный текст")
            for row in case["rows"]:
                if len(row) != 3 or any(not isinstance(v, str) for v in row):
                    raise ValueError("Неверная строка таблицы")
        for item in report["evidence"]:
            if not isinstance(item["source_id"], (str, int)):
                raise ValueError("Неверный ID материала")
            if not isinstance(item["text"], str) or not isinstance(
                item["title"], str
            ):
                raise ValueError("Неверный материал")
        for item in report["sources"]:
            if not isinstance(item["id"], (str, int)):
                raise ValueError("Неверный ID источника")
            if item.get("published") is not None:
                date.fromisoformat(item["published"])
            if not isinstance(item["name"], str):
                raise ValueError("Неверный источник")
            for link in item["links"]:
                if not isinstance(link["title"], str) or urlsplit(
                    link["url"]
                ).scheme not in ("http", "https"):
                    raise ValueError("Неверная ссылка")
    except (KeyError, TypeError, AttributeError) as error:
        raise ValueError("Неверный формат отчёта") from error
