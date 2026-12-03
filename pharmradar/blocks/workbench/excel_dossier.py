"""Табличный XLSX-снимок досье без повторного сбора и вызова модели."""

import io
import re
from textwrap import wrap

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.page import PageMargins

from .word_dossier import validate_report


def excel_dossier(report):
    """Выгрузить пять разделов, материалы и ссылки как проверяемый снимок.

    Пользовательский текст всегда записывается строкой, даже начиная с =,
    чтобы цитата источника не стала исполняемой формулой Excel.
    """
    validate_report(report)
    workbook = Workbook()
    workbook.remove(workbook.active)

    def sheet(name, title, headers, rows):
        page = workbook.create_sheet(name)
        page.sheet_view.showGridLines = False
        page.column_dimensions["A"].width = 2
        for column, width in zip("BCDEFG", [42, 70, 65, 25, 30, 65]):
            page.column_dimensions[column].width = width
        entries = [(2, [title]), (3, [name]), (5, headers)]
        expanded = []
        for values in rows:
            chunks = [
                [str(v)[i : i + 900] for i in range(0, len(str(v)), 900)]
                if v is not None and str(v)
                else [""]
                for v in values
            ]
            for i in range(max(map(len, chunks))):
                expanded.append([c[i] if i < len(c) else "" for c in chunks])
        entries.extend(enumerate(expanded, 6))
        for ri, values in entries:
            lines = 1
            for ci, value in enumerate(values, 2):
                value = "" if value is None else str(value)
                # Длинные материалы разбиваются ниже, не теряем хвост ячейки.
                if len(value) > 32767:
                    raise ValueError("Текст ячейки превышает предел Excel")
                cell = page.cell(ri, ci, value)
                cell.data_type = "s"
                cell.font = Font(
                    name="Calibri",
                    size=14 if ri == 2 else 10,
                    bold=ri in (2, 5),
                )
                cell.alignment = Alignment(vertical="top", wrap_text=True)
                if ri == 5:
                    cell.fill = PatternFill("solid", fgColor="E8EEF2")
                if re.fullmatch(r"https?://\S+", value):
                    cell.hyperlink = value
                    cell.font = Font(
                        name="Calibri",
                        size=10,
                        color="0563C1",
                        underline="single",
                    )
                width = page.column_dimensions[cell.column_letter].width
                lines = max(
                    lines,
                    sum(
                        max(1, len(wrap(line, int(width))))
                        for line in value.split("\n")
                    ),
                )
            page.row_dimensions[ri].height = min(409, max(18, lines * 14))
        page.row_dimensions[2].height = max(
            60, page.row_dimensions[2].height * 1.6
        )
        page.freeze_panes = "C6"
        last_column = page.cell(5, len(headers) + 1).column_letter
        page.auto_filter.ref = f"B5:{last_column}{max(5, page.max_row)}"
        page.sheet_properties.pageSetUpPr.fitToPage = True
        page.page_setup.orientation = "landscape"
        page.page_setup.paperSize = page.PAPERSIZE_A4
        page.page_setup.fitToWidth = 1
        page.page_setup.fitToHeight = 0
        page.page_margins = PageMargins(
            left=0.25,
            right=0.25,
            top=0.25,
            bottom=0.25,
            header=0.1,
            footer=0.1,
        )
        page.print_title_rows = "1:5"
        return page

    product = report.get("product_card")
    if product:
        if (
            not isinstance(product, dict)
            or len(product.get("headers", [])) != 4
            or any(
                not isinstance(row, list)
                or len(row) != 4
                or any(not isinstance(v, str) for v in row)
                for row in product.get("rows", [])
            )
        ):
            raise ValueError("Неверная карточка препарата")
        page = sheet(
            "Карточка препарата",
            product["title"],
            product["headers"],
            product["rows"],
        )
        page.column_dimensions["E"].width = 65
        for row in page.iter_rows(min_row=6, min_col=2, max_col=2):
            row[0].fill = PatternFill("solid", fgColor="0B6267")
            row[0].font = Font(name="Calibri", size=10, color="FFFFFF")
    sheet(
        "Досье",
        report["title"],
        ["Поле", "Сведения"],
        [
            ["Период обнаружения событий", report["period"]],
            ["Показание", report.get("indication", "")],
            ["Статус", report["message"]],
            ["Ограничения", report["note"]],
            [
                "Формат",
                "Снимок отчёта. Изменения ячеек не пересчитывают "
                "когорту и не возвращаются в радар.",
            ],
        ],
    )
    names = [
        "Пациенты РФ",
        "Применение",
        "Клиническое сравнение",
        "Потребность",
        "Решение",
    ]
    for name, case in zip(names, report["cases"]):
        rows = [[p, "", ""] for p in case["paragraphs"]] + case["rows"]
        sheet(name, case["title"], case["headers"], rows)
    clinical = report.get("clinical_table")
    if clinical:
        if (
            not isinstance(clinical, dict)
            or len(clinical.get("headers", [])) != 3
            or any(
                not isinstance(row, list)
                or len(row) != 3
                or any(not isinstance(v, str) for v in row)
                for row in clinical.get("rows", [])
            )
        ):
            raise ValueError("Неверная клиническая таблица")
        sheet(
            "Клинические результаты",
            "Наблюдавшиеся результаты",
            clinical["headers"],
            clinical["rows"],
        )
    materials = []
    for item in report["evidence"]:
        # Разделение на строки сохраняет полный текст и читаемую высоту.
        for line in item["text"].splitlines() or [""]:
            for offset in range(0, max(1, len(line)), 1200):
                materials.append(
                    [
                        item["source_id"],
                        item["title"],
                        line[offset : offset + 1200],
                    ]
                )
    sheet(
        "Материалы",
        "Материалы и основания отбора",
        ["Источник ID", "Материал", "Текст"],
        materials,
    )
    sources = []
    for source in report["sources"]:
        for link in source["links"] or [{}]:
            sources.append(
                [
                    source["id"],
                    source["name"],
                    source.get("published"),
                    source["status"],
                    link.get("title"),
                    link.get("url"),
                ]
            )
    sheet(
        "Источники",
        "Источники досье",
        [
            "ID",
            "Источник",
            "Дата публикации",
            "Доступность",
            "Документ",
            "Ссылка",
        ],
        sources,
    )
    output = io.BytesIO()
    workbook.save(output)
    return output.getvalue()
