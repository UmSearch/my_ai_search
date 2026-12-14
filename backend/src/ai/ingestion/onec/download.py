from src.ai.ingestion.onec.archive import Archive, Snapshot
from src.ai.ingestion.onec.browser import ManualReader, open_manual
from src.ai.ingestion.onec.catalog import Page, select_pages
from src.ai.ingestion.onec.parser import article_body, image_url


def download_page(reader: ManualReader, archive: Archive, page: Page) -> Snapshot:
    html = reader.article(page)
    images = article_body(html).find_all("img")
    files = {}
    for number, image in enumerate(images, start=1):
        url = image_url(image)
        if url not in files:
            body, extension = reader.image(url)
            files[url] = archive.store_image(body, extension)
        if number % 25 == 0:
            print(f"  Иллюстрации: {number}/{len(images)}", flush=True)
    return archive.save(page, html, files)


def download(archive: Archive, section: str | None, browser: str, refresh: bool) -> None:
    failed = []
    consecutive_errors = 0
    skipped = 0
    with open_manual(browser) as reader:
        pages = reader.catalog()
        selected = select_pages(pages, section)
        archive.save_catalog(pages)
        print(f"Страниц в оглавлении: {len(pages)}, выбрано: {len(selected)}")
        for number, page in enumerate(selected, start=1):
            if not refresh and archive.cached(page) is not None:
                skipped += 1
                continue
            print(f"[{number}/{len(selected)}] {page.path[-1]}", flush=True)
            try:
                snapshot = download_page(reader, archive, page)
            except ValueError as error:
                print(f"Не загружено: {page.url} — {error}", flush=True)
                failed.append(page.key)
                consecutive_errors += 1
                if consecutive_errors >= 3 or reader.tab.is_closed():
                    print("Выгрузка прервана. Завершённые страницы сохранены.", flush=True)
                    break
            else:
                consecutive_errors = 0
                print(snapshot.summary(), flush=True)
    if failed:
        raise RuntimeError(f"Не удалось загрузить: {', '.join(failed)}. Повторите команду.")
    print(f"Готово: {len(selected)} страниц, из них уже были на диске: {skipped}.")
