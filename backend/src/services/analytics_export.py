"""Build a real Excel report from the admin dashboard snapshot."""
from datetime import date, datetime
from io import BytesIO
import json

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Font, PatternFill


def _value(value):
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, (dict, list, tuple)):
        value = json.dumps(value, ensure_ascii=False, default=str)
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return ILLEGAL_CHARACTERS_RE.sub("", str(value))[:32767]


def _sheet(book, name, rows):
    sheet = book.create_sheet(name)
    rows = list(rows)
    keys = list(dict.fromkeys(key for row in rows for key in row))
    if not keys:
        sheet.append(["Нет данных"])
        return
    sheet.append(keys)
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="0D8064")
    for row_index, row in enumerate(rows, 2):
        for column, key in enumerate(keys, 1):
            cell = sheet.cell(row_index, column, _value(row.get(key)))
            if isinstance(cell.value, str):
                cell.data_type = "s"  # Never evaluate user content as an Excel formula.
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    for cells in sheet.columns:
        sheet.column_dimensions[cells[0].column_letter].width = min(60, max(15, max(len(str(c.value or "")) for c in cells) + 2))


def build_analytics_xlsx(data, days):
    book = Workbook()
    book.remove(book.active)
    feedback = data.get("feedback", {})
    _sheet(book, "Сводка", [{"period_days": days, **data.get("overview", {}),
                            "positive_ratings": feedback.get("positive", 0),
                            "negative_ratings": feedback.get("negative", 0)}])
    for key, title in (("timeline", "Динамика"), ("hourly_distribution", "Часы"),
                       ("equipment_breakdown", "Оборудование"), ("tickets_by_status", "Заявки"),
                       ("top_gaps", "Пробелы"), ("specialists_load", "Нагрузка специалистов")):
        _sheet(book, title, data.get(key) or [])
    _sheet(book, "Всплеск проблем", [data["spike_alert"]] if data.get("spike_alert") else [])
    _sheet(book, "Отрицательные оценки", feedback.get("negative_answers") or [])
    output = BytesIO()
    book.save(output)
    return output.getvalue()
