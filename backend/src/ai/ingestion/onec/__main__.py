"""Импорт документации 1С:ERP 2.5 LTS для LAVR."""

import argparse
import asyncio
import sys

from src.ai.ingestion.onec.archive import Archive
from src.ai.ingestion.onec.catalog import select_pages


def arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    download = commands.add_parser("download", help="Скачать через браузер на компьютере")
    download.add_argument("--browser", choices=("msedge", "chrome", "chromium"), default="msedge")
    download.add_argument("--refresh", action="store_true", help="Обновить даже сохранённые страницы")
    reparse = commands.add_parser("reparse", help="Заново разобрать локальные статьи без сети")
    index = commands.add_parser("index", help="Обновить поисковый индекс в контейнере app")
    index.add_argument("--force", action="store_true", help="Переиндексировать и неизменённые документы")

    for command in (download, reparse, index):
        scope = command.add_mutually_exclusive_group(required=True)
        scope.add_argument("--section", help="Номер из оглавления, например 4.11 или 4")
        scope.add_argument("--all", action="store_true", help="Всё руководство")
    for command in (download, reparse):
        command.add_argument("--preview", action="store_true", help="Подготовить локальный HTML для просмотра")
    return parser.parse_args()


def main() -> None:
    args = arguments()
    archive = Archive()
    if args.action == "download":
        from src.ai.ingestion.onec.download import download

        download(archive, args.section, args.browser, args.refresh)

    pages = select_pages(archive.pages(), args.section)
    if args.action == "index":
        from src.ai.ingestion.onec.index import index

        asyncio.run(index(archive, pages, args.force, full=args.all))
        return

    if args.action == "reparse":
        for page in pages:
            old = archive.read(page)
            print(archive.save(page, old.html, old.files).summary())

    if args.preview:
        print(f"Откройте {archive.preview(pages)}")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, RuntimeError) as error:
        sys.exit(f"Импорт остановлен: {error}")
    except KeyboardInterrupt:
        sys.exit("Остановлено. Завершённые страницы сохранены.")
