"""Excel export of the admin dashboard and all downvoted answers."""

from datetime import datetime, timezone
from io import BytesIO

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter


def _sheet(book, name, columns, rows):
    sheet = book.create_sheet(name)
    sheet.freeze_panes = "A2"
    sheet.sheet_view.showGridLines = False
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
    sheet.page_setup.orientation = "landscape"
    sheet.print_title_rows = "1:1"
    header = []
    for i, (title, width) in enumerate(columns, 1):
        sheet.column_dimensions[get_column_letter(i)].width = width
        cell = WriteOnlyCell(sheet, value=title)
        cell.fill = PatternFill("solid", fgColor="125943")
        cell.font = Font(bold=True, color="FFFFFF")
        cell.alignment = Alignment(vertical="center")
        header.append(cell)
    sheet.row_dimensions[1].height = 26
    sheet.append(header)
    count = 1
    for count, row in enumerate(rows, 2):
        cells = []
        for value in row:
            if isinstance(value, str):
                value = ILLEGAL_CHARACTERS_RE.sub("", value)
            cell = WriteOnlyCell(sheet, value=value)
            if isinstance(value, str):
                # Questions, emails and model output must remain literal text in Excel.
                cell.data_type = "s"
                cell.alignment = Alignment(vertical="top", wrap_text=True)
            elif isinstance(value, datetime):
                cell.number_format = "dd.mm.yyyy hh:mm"
            if count % 2 == 0:
                cell.fill = PatternFill("solid", fgColor="EDF6F1")
            cells.append(cell)
        sheet.append(cells)
    sheet.auto_filter.ref = f"A1:{get_column_letter(len(columns))}{count}"


def build_report(data, feedback, days):
    book = Workbook(write_only=True)
    overview = data["overview"]
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    statuses = {
        "answered": "Есть ответ",
        "not_found": "Не найден",
        "off_topic": "Вне темы",
    }
    summary = [
        ("Сформировано (UTC)", now),
        ("Период, суток", days),
        ("Вопросов за период", overview["total_questions"]),
        ("С ответом", overview["answered_count"]),
        ("Без ответа", overview["unanswered_count"]),
        ("Доля ответов, %", overview["answer_rate"]),
        ("Положительные оценки за период", feedback["positive"]),
        ("Отрицательные оценки за период", feedback["total"]),
        ("Открытые темы на дату отчёта", overview["open_clusters_count"]),
        ("Активные документы на дату отчёта", overview["active_documents_count"]),
        ("Активные заявки на дату отчёта", overview["open_tickets"]),
        ("Всего заявок на дату отчёта", overview["total_tickets"]),
    ]
    if alert := data["spike_alert"]:
        summary.extend(
            [
                ("Пик проблем", alert["time"]),
                ("Проблем на пике", alert["problems_count"]),
                ("Частый вопрос на пике", alert["top_question"]),
            ]
        )
    _sheet(book, "Сводка", [("Показатель", 45), ("Значение", 40)], summary)
    _sheet(
        book,
        "Отрицательные оценки",
        [
            ("Оценка (UTC)", 22),
            ("Вопрос", 48),
            ("Ответ", 80),
            ("Статус", 18),
            ("ID диалога", 40),
            ("ID ответа", 40),
        ],
        (
            (
                r["rated_at"].astimezone(timezone.utc).replace(tzinfo=None),
                r["question"],
                r["answer"],
                statuses.get(r["status"], r["status"]),
                str(r["conversation_id"]),
                str(r["id"]),
            )
            for r in feedback["items"]
        ),
    )
    _sheet(
        book,
        "Динамика",
        [("Период", 20), ("С ответом", 18), ("Проблемы", 18)],
        ((r["label"], r["answered"], r["problems"]) for r in data["timeline"]),
    )
    _sheet(
        book,
        "Нагрузка",
        [("Час", 16), ("Запросов", 18), ("Проблемы", 18)],
        ((r["hour"], r["total"], r["problems"]) for r in data["hourly_distribution"]),
    )
    _sheet(
        book,
        "Оборудование",
        [("Категория", 32), ("Вопросов", 18)],
        ((r["name"], r["count"]) for r in data["equipment_breakdown"]),
    )
    _sheet(
        book,
        "Заявки",
        [("Статус на дату отчёта", 32), ("Заявок", 18)],
        ((r["status"], r["count"]) for r in data["tickets_by_status"]),
    )
    _sheet(
        book,
        "Специалисты",
        [("Специалист", 38), ("Назначено всего", 22), ("Решено", 18)],
        ((r["email"], r["total"], r["resolved"]) for r in data["specialists_load"]),
    )
    _sheet(
        book,
        "Топ-5 открытых тем",
        [("Вопрос", 80), ("Пользователей", 20), ("Запросов", 18)],
        (
            (r["question"], r["unique_users_count"], r["total_attempts"])
            for r in data["top_gaps"]
        ),
    )
    output = BytesIO()
    book.save(output)
    return output.getvalue()
