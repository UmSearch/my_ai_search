from io import BytesIO
from openpyxl import load_workbook
from src.services.analytics_export import build_analytics_xlsx


def test_export_is_xlsx_and_does_not_execute_user_formula():
    data = {"overview": {"total_questions": 2}, "feedback": {
        "positive": 1, "negative": 1,
        "negative_answers": [{"question": "=1+1", "answer": "тест"},
                             {"question": None, "answer": "второй ответ"}],
    }}
    book = load_workbook(BytesIO(build_analytics_xlsx(data, 7)))
    assert book["Сводка"]["A2"].value == 7
    sheet = book["Отрицательные оценки"]
    cell = sheet["A2"]
    assert cell.value == "=1+1"
    assert cell.data_type == "s"
    assert sheet["B3"].value == "второй ответ"
    assert "Нагрузка специалистов" in book.sheetnames
    assert "Всплеск проблем" in book.sheetnames
