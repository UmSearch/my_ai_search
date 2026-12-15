from uuid import uuid4

from src.ai.illustrations import evidence_text, illustrate_answer
from src.ai.onec_assets import IMAGES, SOURCE
from src.schemas.documents import DocumentImage, DocumentSchema


def manual(content: str, *names: str) -> DocumentSchema:
    return DocumentSchema(
        id=uuid4(), source_type=SOURCE, source_url="https://its.1c.ru/db/erp25ltsdoc",
        title="Подбор товаров", checksum="test", content=content,
        images=[
            DocumentImage(position=i, local_path=(IMAGES / name).as_posix(), source_url="")
            for i, name in enumerate(names)
        ],
    )


FIRST, SECOND = "a" * 64 + ".png", "b" * 64 + ".gif"


def test_attach_only_the_illustrated_step_in_answer_order():
    doc = manual(
        "Укажите склад.\n\n[Иллюстрация 1]\n\nНажмите Enter.\n\n"
        "Снимите флаг «Только склад».\n\n[Иллюстрация 2]", FIRST, SECOND,
    )
    answer = "Нажмите Enter.\n\nСнимите флаг «Только склад»."
    text, images = illustrate_answer(answer, [doc])
    assert text == answer
    assert [(img.line_index, img.filename) for img in images] == [(2, SECOND)]
    assert images[0].inline_offset is None
    assert "Иллюстрация" not in evidence_text(doc.content)


def test_inline_icons_and_multiple_screenshots():
    step = "Нажмите [Иллюстрация 1] и [Иллюстрация 1]."
    doc = manual(step + "\n\n[Иллюстрация 2] [Иллюстрация 2]", FIRST, SECOND)
    assert step in evidence_text(doc.content)
    text, images = illustrate_answer(step, [doc])
    assert text == "Нажмите [значок] и [значок]."
    assert [i.inline_offset for i in images] == [text.index("["), text.rindex("["), None]
    assert [i.filename for i in images] == [FIRST, FIRST, SECOND]


def test_ambiguous_or_unverified_lines_do_not_get_images():
    step = "Выберите товар."
    first = manual(step + "\n\n[Иллюстрация 1]", FIRST)
    second = manual(step + "\n\n[Иллюстрация 1]", SECOND)
    assert illustrate_answer(step, [first, second]) == (step, [])
    assert illustrate_answer("Выберите", [first]) == ("Выберите", [])
    assert illustrate_answer(step, [second])[1][0].filename == SECOND


def test_missing_references_and_paths_outside_the_archive_are_ignored():
    doc = manual("Откройте заказ.\n\n[Иллюстрация 1] [Иллюстрация 2]", "../" + FIRST)
    assert illustrate_answer("Откройте заказ.", [doc]) == ("Откройте заказ.", [])
