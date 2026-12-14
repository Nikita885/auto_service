import re
from decimal import Decimal
from io import BytesIO
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile

from apps.master.finance import METRICS

HEADINGS = ("Выручка", "Себестоимость", "Валовая прибыль", "Вознаграждение", "После начислений")
NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG = "http://schemas.openxmlformats.org/package/2006/relationships"
XML_CONTROLS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")
STYLES = f"""<styleSheet xmlns="{NS}">
<numFmts count="1"><numFmt numFmtId="164" formatCode="#,##0.######"/></numFmts>
<fonts count="2"><font><sz val="10"/><name val="Calibri"/></font>
<font><b/><sz val="10"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font></fonts>
<fills count="3"><fill><patternFill patternType="none"/></fill>
<fill><patternFill patternType="gray125"/></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FF112340"/><bgColor indexed="64"/>
</patternFill></fill></fills>
<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>
<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
<cellXfs count="4">
<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>
<xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1"/>
<xf numFmtId="4" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>
<xf numFmtId="164" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>
</cellXfs>
<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>
</styleSheet>"""


def _cell(value, header=False):
    if value is None:
        return "<c/>"
    if isinstance(value, Decimal):
        style = 3 if value.as_tuple().exponent < -2 else 2
        return f'<c s="{style}"><v>{value}</v></c>'
    literal = escape(XML_CONTROLS.sub("", str(value)))
    style = ' s="1"' if header else ""
    return f'<c{style} t="inlineStr"><is><t xml:space="preserve">{literal}</t></is></c>'


def _sheet(rows, header_row):
    widths = {}
    data = []
    for row_number, row in enumerate(rows, 1):
        cells = "".join(_cell(value, row_number == header_row) for value in row)
        data.append(f"<row>{cells}</row>")
        for column, value in enumerate(row, 1):
            if value is not None:
                widths[column] = min(54, max(widths.get(column, 12), len(str(value)) + 3))
    columns = "".join(
        f'<col min="{index}" max="{index}" width="{width}" customWidth="1"/>'
        for index, width in sorted(widths.items())
    )
    views = (
        f'<sheetViews><sheetView workbookViewId="0"><pane ySplit="{header_row}" '
        f'topLeftCell="A{header_row + 1}" activePane="bottomLeft" state="frozen"/>'
        '</sheetView></sheetViews>'
    )
    return (f'<worksheet xmlns="{NS}">{views}<cols>{columns}</cols><sheetData>'
            + "".join(data) + "</sheetData></worksheet>")


def export(report):
    names = report["employees"]
    keys = [key for key in names if not report["employee"] or key == report["employee"]]
    period = report["period"]
    summary = [
        ("Период", period["date_from"], period["date_to"]),
        ("Точка", report["point"] or "Все точки"),
        ("Исполнитель", names.get(report["employee"], report["employee"] or "Все")),
        ("Заказ-нарядов без движений в выборке", str(len(report["incomplete"]))),
        ("Категория", "Исполнитель", *HEADINGS),
        ("Общий итог", "", *(report["totals"][metric] for metric in METRICS)),
    ]
    for group in report["breakdown"]:
        summary.append((group["label"], "Итого", *(group["totals"][key] for key in METRICS)))
        for key in keys:
            data = group["by_employee"].get(key)
            if data:
                summary.append((group["label"], names[key], *(data[metric] for metric in METRICS)))
    detail = [("Точка", "Запись", "Заказ-наряд", "Дата движения", "Номенклатура", "Исполнитель",
               "Участие, %", "Цена документа", *HEADINGS)]
    for document in report["documents"]:
        for row in document["rows"]:
            detail.append((
                document["point"], document["booking"], document["number"], row["date"],
                row["name"],
                names[row["employee"]], row["participation"], row["price"],
                *(row[key] for key in METRICS),
            ))
    composition = [("Заказ-наряд", "Тип", "Строка", "Связанная работа", "Номенклатура",
                    "Количество", "Ед.", "Цена", "Скидка", "Сумма", "Материалы к работе")]
    payroll = [("Заказ-наряд", "Работа", "Исполнитель", "Участие, %", "Вид начисления",
                "Ставка", "База до скидки", "База после скидки", "Начислено в документе")]
    for document in report["documents"]:
        for line in document["composition"]:
            composition.append((
                document["number"], line["kind"], line["line_id"], line.get("work_id"),
                line["name"],
                Decimal(line["quantity"]), line["unit"],
                *(Decimal(line[key]) if line.get(key) is not None else None
                  for key in ("price", "discount", "total", "material_total")),
            ))
            for worker in line.get("performers", []):
                if report["employee"] and (worker["ref"] or "unassigned") != report["employee"]:
                    continue
                base_before = line.get("base_before_discount")
                base_after = line.get("base_after_discount")
                payroll.append((
                    document["number"], line["name"], worker["name"],
                    Decimal(worker["participation"]), worker["accrual_type"],
                    Decimal(worker["rate"]),
                    Decimal(base_before) if base_before is not None else None,
                    Decimal(base_after) if base_after is not None else None,
                    Decimal(worker["amount"]),
                ))
    sheets = (("Итоги", summary, 5), ("Движения", detail, 1), ("Состав", composition, 1),
              ("Начисления", payroll, 1))
    children = []
    links = [f'<Relationship Id="styles" Type="{REL}/styles" Target="styles.xml"/>']
    overrides = [
        '<Override PartName="/xl/styles.xml" ContentType='
        '"application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
    ]
    result = BytesIO()
    with ZipFile(result, "w", ZIP_DEFLATED) as archive:
        for index, (title, rows, header_row) in enumerate(sheets, 1):
            part = f"worksheets/sheet{index}.xml"
            archive.writestr(f"xl/{part}", _sheet(rows, header_row))
            children.append(f'<sheet name="{title}" sheetId="{index}" r:id="rId{index}"/>')
            links.append(f'<Relationship Id="rId{index}" Type="{REL}/worksheet" Target="{part}"/>')
            overrides.append(
                f'<Override PartName="/xl/{part}" ContentType='
                '"application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            )
        archive.writestr("xl/workbook.xml",
                         f'<workbook xmlns="{NS}" xmlns:r="{REL}"><sheets>'
                         + "".join(children) + "</sheets></workbook>")
        archive.writestr("xl/_rels/workbook.xml.rels",
                         f'<Relationships xmlns="{PKG}">' + "".join(links) + "</Relationships>")
        archive.writestr("xl/styles.xml", STYLES)
        archive.writestr("_rels/.rels",
                         f'<Relationships xmlns="{PKG}"><Relationship Id="rId1" '
                         f'Type="{REL}/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        archive.writestr("[Content_Types].xml",
                         '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                         '<Default Extension="rels" ContentType='
                         '"application/vnd.openxmlformats-package.relationships+xml"/>'
                         '<Default Extension="xml" ContentType="application/xml"/>'
                         '<Override PartName="/xl/workbook.xml" ContentType='
                         '"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                         + "".join(overrides) + "</Types>")
    return result.getvalue()
