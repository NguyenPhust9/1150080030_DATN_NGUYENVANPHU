"""Ghi tệp Excel (.xlsx) tối giản, không cần thư viện ngoài (giữ gói Vercel nhỏ gọn).

Hỗ trợ nhiều sheet, dòng tiêu đề, dòng tiêu đề cột in đậm có nền, cố định dòng tiêu đề,
độ rộng cột, số tiền định dạng "#,##0", ngày tháng thật (định dạng dd/mm/yyyy) và dòng tổng.
"""

import io
import re
import zipfile
from datetime import date, datetime
from decimal import Decimal
from xml.sax.saxutils import escape

from django.http import HttpResponse
from django.utils import timezone

# Chỉ số style trong styles.xml bên dưới.
DEFAULT, HEADER, MONEY, DATE, TITLE, TOTAL_TEXT, TOTAL_MONEY, NUMBER, SUBTITLE = range(9)
_ILLEGAL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_EPOCH = date(1899, 12, 30)

STYLES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
<numFmts count="3"><numFmt numFmtId="164" formatCode="#,##0"/><numFmt numFmtId="165" formatCode="dd/mm/yyyy"/><numFmt numFmtId="166" formatCode="#,##0.##"/></numFmts>
<fonts count="4">
<font><sz val="11"/><name val="Calibri"/></font>
<font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font>
<font><b/><sz val="14"/><color rgb="FF431407"/><name val="Calibri"/></font>
<font><b/><sz val="11"/><name val="Calibri"/></font>
</fonts>
<fills count="4">
<fill><patternFill patternType="none"/></fill>
<fill><patternFill patternType="gray125"/></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FFEA580C"/><bgColor indexed="64"/></patternFill></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FFFFEDD5"/><bgColor indexed="64"/></patternFill></fill>
</fills>
<borders count="2">
<border><left/><right/><top/><bottom/><diagonal/></border>
<border><left style="thin"><color rgb="FFE7E5E4"/></left><right style="thin"><color rgb="FFE7E5E4"/></right><top style="thin"><color rgb="FFE7E5E4"/></top><bottom style="thin"><color rgb="FFE7E5E4"/></bottom><diagonal/></border>
</borders>
<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
<cellXfs count="9">
<xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1"><alignment vertical="top" wrapText="1"/></xf>
<xf numFmtId="0" fontId="1" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1"><alignment vertical="center" wrapText="1"/></xf>
<xf numFmtId="164" fontId="0" fillId="0" borderId="1" xfId="0" applyNumberFormat="1" applyBorder="1"><alignment vertical="top"/></xf>
<xf numFmtId="165" fontId="0" fillId="0" borderId="1" xfId="0" applyNumberFormat="1" applyBorder="1"><alignment horizontal="center" vertical="top"/></xf>
<xf numFmtId="0" fontId="2" fillId="0" borderId="0" xfId="0" applyFont="1"/>
<xf numFmtId="0" fontId="3" fillId="3" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1"/>
<xf numFmtId="164" fontId="3" fillId="3" borderId="1" xfId="0" applyNumberFormat="1" applyFont="1" applyFill="1" applyBorder="1"/>
<xf numFmtId="166" fontId="0" fillId="0" borderId="1" xfId="0" applyNumberFormat="1" applyBorder="1"><alignment vertical="top"/></xf>
<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"><alignment vertical="top"/></xf>
</cellXfs>
<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>
</styleSheet>"""


def _col(index):
    name = ""
    index += 1
    while index:
        index, rem = divmod(index - 1, 26)
        name = chr(65 + rem) + name
    return name


class Sheet:
    def __init__(self, name, title="", subtitle=""):
        self.name = re.sub(r"[\[\]:*?/\\]", " ", name)[:31] or "Sheet"
        self.title = title
        self.subtitle = subtitle
        self.columns = []  # (tiêu đề, độ rộng, kiểu: text|money|date|number)
        self.rows = []
        self.totals = None

    def column(self, header, width=14, kind="text"):
        self.columns.append((header, width, kind))
        return self

    def add(self, *values):
        self.rows.append(values)

    def total(self, label, **sums):
        """Dòng tổng: sums = {chỉ số cột: giá trị}."""
        self.totals = (label, sums)

    def _cell(self, ref, value, style):
        if value is None or value == "":
            return f'<c r="{ref}" s="{style}"/>'
        if isinstance(value, datetime):
            value = timezone.localtime(value).date() if timezone.is_aware(value) else value.date()
        if isinstance(value, date):
            return f'<c r="{ref}" s="{DATE if style == DEFAULT else style}"><v>{(value - _EPOCH).days}</v></c>'
        if isinstance(value, bool):
            value = "Có" if value else "Không"
        if isinstance(value, (int, float, Decimal)):
            return f'<c r="{ref}" s="{style}"><v>{value}</v></c>'
        text = escape(_ILLEGAL.sub("", str(value)))
        return f'<c r="{ref}" s="{style}" t="inlineStr"><is><t xml:space="preserve">{text}</t></is></c>'

    def xml(self):
        out, row_no = [], 0

        def put(cells, height=None):
            nonlocal row_no
            row_no += 1
            attrs = f' ht="{height}" customHeight="1"' if height else ""
            out.append(f'<row r="{row_no}"{attrs}>' + "".join(
                self._cell(f"{_col(i)}{row_no}", value, style) for i, (value, style) in enumerate(cells)
            ) + "</row>")

        if self.title:
            put([(self.title, TITLE)], 22)
        if self.subtitle:
            put([(self.subtitle, SUBTITLE)])
        if self.title or self.subtitle:
            row_no += 1
        put([(header, HEADER) for header, _, _ in self.columns], 30)
        header_row = row_no
        kinds = {"money": MONEY, "date": DATE, "number": NUMBER}
        for values in self.rows:
            put([(value, kinds.get(self.columns[i][2], DEFAULT) if i < len(self.columns) else DEFAULT)
                 for i, value in enumerate(values)])
        if self.totals:
            label, sums = self.totals
            cells = []
            for i in range(len(self.columns)):
                if i == 0:
                    cells.append((label, TOTAL_TEXT))
                elif str(i) in sums or i in sums:
                    cells.append((sums.get(i, sums.get(str(i))), TOTAL_MONEY))
                else:
                    cells.append(("", TOTAL_TEXT))
            put(cells)
        cols = "".join(
            f'<col min="{i + 1}" max="{i + 1}" width="{width}" customWidth="1"/>'
            for i, (_, width, _) in enumerate(self.columns)
        )
        last = _col(max(len(self.columns) - 1, 0))
        return (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            f'<sheetViews><sheetView workbookViewId="0"><pane ySplit="{header_row}" topLeftCell="A{header_row + 1}" '
            'activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>'
            f"<cols>{cols}</cols><sheetData>{''.join(out)}</sheetData>"
            + (f'<autoFilter ref="A{header_row}:{last}{max(row_no, header_row)}"/>' if self.rows else "")
            + '<pageMargins left="0.5" right="0.5" top="0.6" bottom="0.6" header="0.3" footer="0.3"/>'
            '<pageSetup orientation="landscape" paperSize="9" fitToWidth="1" fitToHeight="0"/></worksheet>'
        )


def build_workbook(sheets):
    names, seen = [], set()
    for sheet in sheets:
        name, n = sheet.name, 2
        while name.lower() in seen:
            name = f"{sheet.name[:28]} ({n})"
            n += 1
        seen.add(name.lower())
        names.append(name)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
            + "".join(
                f'<Override PartName="/xl/worksheets/sheet{i}.xml" '
                'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
                for i in range(1, len(sheets) + 1)
            )
            + "</Types>"
        ))
        z.writestr("_rels/.rels", (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            "</Relationships>"
        ))
        z.writestr("xl/workbook.xml", (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
            + "".join(
                f'<sheet name="{escape(name, {chr(34): "&quot;"})}" sheetId="{i}" r:id="rId{i}"/>'
                for i, name in enumerate(names, 1)
            )
            + "</sheets></workbook>"
        ))
        z.writestr("xl/_rels/workbook.xml.rels", (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            + "".join(
                f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
                f'Target="worksheets/sheet{i}.xml"/>'
                for i in range(1, len(sheets) + 1)
            )
            + f'<Relationship Id="rId{len(sheets) + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
            "</Relationships>"
        ))
        z.writestr("xl/styles.xml", STYLES)
        for i, sheet in enumerate(sheets, 1):
            z.writestr(f"xl/worksheets/sheet{i}.xml", sheet.xml())
    return buffer.getvalue()


def xlsx_response(filename, sheets):
    stamp = timezone.localtime().strftime("%Y%m%d-%H%M")
    response = HttpResponse(
        build_workbook(sheets),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = f'attachment; filename="{filename}-{stamp}.xlsx"'
    return response
