"""Чтение через видимый браузер. Авторизацию выполняет сам пользователь."""

import json
import re
from collections.abc import Callable
from contextlib import contextmanager
from queue import Empty, Queue
from threading import Thread
from time import monotonic, sleep
from typing import TypeVar
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup
from playwright.sync_api import BrowserContext, Error as BrowserError
from playwright.sync_api import Page as BrowserPage
from playwright.sync_api import TimeoutError as BrowserTimeout
from playwright.sync_api import sync_playwright

from src.ai.ingestion.onec.catalog import ROOT, Page, parse_catalog
from src.ai.ingestion.onec.parser import article_body, image_url

T = TypeVar("T")


class AccessError(RuntimeError):
    """Выгрузку целиком нужно остановить до восстановления доступа."""


class TemporaryError(Exception):
    """Запрос можно повторить, не меняя сеанс ИТС."""


def _browser_error_reason(error: BrowserError) -> str:
    # В Call log Playwright могут быть заголовки запроса, включая Cookie.
    if isinstance(error, BrowserTimeout):
        return "истекло время ожидания"
    message = str(error).partition("\n")[0]
    for code in ("ECONNRESET", "ETIMEDOUT", "ECONNREFUSED", "EPIPE", "ERR_CONNECTION_RESET"):
        if code in message:
            return code
    return "ошибка Playwright"


def _check_status(status: int) -> None:
    if status in (401, 403, 429):
        raise AccessError(f"ИТС вернул HTTP {status}. Выгрузка остановлена.")
    if status in (408, 500, 502, 503, 504):
        raise TemporaryError(f"HTTP {status}")
    if status >= 400:
        raise ValueError(f"ИТС вернул HTTP {status}")


def _open_guide(context: BrowserContext) -> None:
    tab = context.new_page()
    try:
        tab.goto(ROOT, wait_until="commit")
    except BrowserError as error:
        # ИТС может сам начать переход на страницу входа.
        if "interrupted by another navigation" not in str(error):
            raise


def _is_guide(url: str) -> bool:
    target = urlsplit(url)
    root = urlsplit(ROOT)
    return (
        target.scheme == root.scheme
        and target.netloc == root.netloc
        and (target.path.rstrip("/") == root.path or target.path.startswith(root.path + "/"))
    )


def _login_form_visible(scope) -> bool:
    # #login может быть контейнером или элементом шапки. Проверяем именно
    # видимое поле пароля, а не произвольный элемент с таким идентификатором.
    return bool(scope.locator('input[type="password"]:visible').count())


def _access_denied(text: str) -> bool:
    text = " ".join(text.casefold().split())
    return any(phrase in text for phrase in (
        "доступ к данному материалу ограничен",
        "доступ к этому материалу ограничен",
        "для просмотра данного материала необходимо авторизоваться",
        "для просмотра этого материала необходимо авторизоваться",
    ))


def _normalize_heading(value: str) -> str:
    value = " ".join(value.casefold().replace("ё", "е").split())
    return re.sub(r"^\d+(?:\.\d+)*\.?\s+", "", value).strip(" .")


def _matches_article(dom: BeautifulSoup, page: Page) -> bool:
    if not dom.h1:
        return False
    text = dom.get_text(" ", strip=True)
    if _access_denied(text):
        return False
    # ИТС может менять разметку закладок. Разрешаем только точное совпадение
    # заголовка или идентификатора целевой статьи, не произвольный документ.
    bookmark = dom.h1.find_parent("a", class_="bookmark")
    if bookmark and bookmark.get("id"):
        return bookmark["id"].casefold() == page.key.casefold()
    return _normalize_heading(dom.h1.get_text(" ", strip=True)) == _normalize_heading(page.path[-1])


def _guide_state(tab: BrowserPage) -> tuple[bool, str]:
    """Проверяем фактическую готовность документа, а не ссылку на профиль."""
    url = urlsplit(tab.url)
    # Не выводим query и fragment: URL входа может содержать служебные токены.
    location = f"{url.hostname or ''}{url.path}" or "пустая вкладка"
    if not _is_guide(tab.url):
        if url.hostname == "login.1c.ru":
            return False, "страница входа 1С"
        return False, f"{location}: откройте руководство в этой вкладке"

    if _login_form_visible(tab):
        return False, "В основной вкладке открыта форма ввода пароля"

    if not tab.locator("iframe#w_metadata_doc_frame").count():
        return False, f"{location}: iframe руководства ещё не появился"

    frame = tab.frame_locator("iframe#w_metadata_doc_frame")
    body = frame.locator("body")
    if not body.count():
        return False, f"{location}: iframe загружается"

    if _login_form_visible(frame):
        return False, "В iframe открыта форма ввода пароля"
    text = body.inner_text(timeout=1500)
    if _access_denied(text):
        return False, "ИТС сообщает об ограничении доступа к материалу"
    if not frame.locator("h1").count():
        return False, f"{location}: в iframe пока нет заголовка статьи"
    if not text.strip():
        return False, f"{location}: документ пока пуст"
    toc = tab.locator('li[id^="toc_"] > a[href*="/bookmark/"]')
    find_button = tab.locator("#w_metadata_findintoc_href")
    if not toc.count() and not find_button.count():
        return False, f"{location}: оглавление ещё не доступно"
    heading = frame.locator("h1").first.inner_text(timeout=1500)
    heading = " ".join(heading.split())[:160]
    return True, f"{location}: руководство готово; заголовок: {heading}"


def _confirm_login(context: BrowserContext) -> None:
    """Только пользователь решает, когда завершён вход. Playwright остаётся в главном потоке."""
    result: Queue[BaseException | None] = Queue(maxsize=1)

    def read_confirmation() -> None:
        try:
            input("Когда войдёте в ИТС и увидите текст руководства, нажмите Enter здесь: ")
        except (EOFError, KeyboardInterrupt) as error:
            result.put(error)
        else:
            result.put(None)

    Thread(target=read_confirmation, daemon=True).start()
    while True:
        try:
            confirmation = result.get_nowait()
        except Empty:
            tabs = [tab for tab in context.pages if not tab.is_closed()]
            if not tabs or not context.browser or not context.browser.is_connected():
                raise AccessError("Окно браузера было закрыто до подтверждения входа.")
            try:
                tabs[-1].wait_for_timeout(250)
            except BrowserError:
                if not tabs[-1].is_closed():
                    raise
            continue
        if confirmation is not None:
            raise AccessError("Не получено ручное подтверждение входа.") from confirmation
        print("[ИТС] Вход подтверждён пользователем. Проверяю доступность руководства…", flush=True)
        return


def _wait_for_guide(context: BrowserContext, timeout: float = 60) -> BrowserPage:
    """Вход может завершиться в новой вкладке или на главной странице ИТС."""
    deadline = monotonic() + timeout
    last_status = None
    last_log = 0.0
    while monotonic() < deadline:
        tabs = [tab for tab in context.pages if not tab.is_closed()]
        if not tabs:
            raise AccessError("Окно входа было закрыто.")

        states = []
        for tab in reversed(tabs):
            try:
                ready, status = _guide_state(tab)
            except BrowserError:
                # При редиректе iframe может быть заменён между двумя запросами.
                if tab.is_closed():
                    continue
                if not context.browser or not context.browser.is_connected():
                    raise
                states.append("вкладка или iframe меняется, жду")
                continue
            if ready:
                print(f"[ИТС] {status}", flush=True)
                return tab
            states.append(status)

        status = " | ".join(dict.fromkeys(states)) or "ожидаю вкладку"
        now = monotonic()
        if status != last_status or now - last_log >= 10:
            print(f"[ИТС] {status}", flush=True)
            last_status, last_log = status, now

        # Не используем input() или time.sleep(): Playwright должен обрабатывать
        # навигации и события браузера, пока пользователь завершает вход.
        try:
            tabs[-1].wait_for_timeout(500)
        except BrowserError:
            if not tabs[-1].is_closed():
                raise

    raise AccessError(
        f"Руководство не стало доступно за {timeout:g} сек. Последнее состояние: {last_status}. "
        f"После входа откройте {ROOT} в окне, запущенном парсером."
    )


@contextmanager
def open_manual(channel: str):
    with sync_playwright() as playwright:
        browser = None
        try:
            browser = playwright.chromium.launch(headless=False, channel=channel)
            context = browser.new_context()
            print("Войдите в ИТС в открывшемся окне.", flush=True)
            print(f"Если после входа открылась главная, перейдите в этом же окне на {ROOT}", flush=True)
            print("До подтверждения загрузка не начнётся. Окно не закрывайте.", flush=True)
            _open_guide(context)
            _confirm_login(context)
            tab = _wait_for_guide(context)
            print("Руководство открыто. Читаю оглавление…", flush=True)
            yield ManualReader(tab)
        except BrowserError as error:
            raise AccessError(f"Браузер ИТС: {_browser_error_reason(error)}.") from None
        finally:
            try:
                if browser is not None:
                    browser.close()
            except BrowserError:
                # Не перекрываем исходную ошибку, если браузер уже отключился.
                pass


class ManualReader:
    def __init__(self, tab: BrowserPage):
        self.tab = tab
        self.frame = tab.frame_locator("iframe#w_metadata_doc_frame")

    def _retry(self, label: str, load: Callable[[], T]) -> T:
        for delay in (1, 3, None):
            try:
                return load()
            except TemporaryError as error:
                reason = str(error)
            except BrowserError as error:
                if self.tab.is_closed():
                    raise AccessError("Окно ИТС закрыто. Повторите команду.") from None
                reason = _browser_error_reason(error)
            if delay is None:
                break
            print(f"[ИТС] {label} — {reason}. Повтор через {delay} с.", flush=True)
            self.tab.wait_for_timeout(delay * 1000)
        raise ValueError(f"{label} — {reason} после трёх попыток")

    def catalog(self) -> list[Page]:
        self.frame.locator("h1").first.wait_for(state="attached", timeout=30000)
        ready, status = _guide_state(self.tab)
        if not ready:
            raise AccessError(f"Руководство недоступно: {status}")
        link = self.tab.locator('li[id^="toc_"] > a[href*="/bookmark/"]').first
        if not link.count():
            self.tab.locator("#w_metadata_findintoc_href").click(timeout=15000)
        link.wait_for(state="attached", timeout=20000)
        # Первый найденный пункт может находиться во вложенном UL.
        # parse_catalog сам выбирает только ссылки дерева оглавления; остальной
        # HTML используется лишь в памяти и не сохраняется в локальный архив.
        return parse_catalog(self.tab.locator("body").inner_html(timeout=15000))

    def article(self, page: Page) -> str:
        print(f"[ИТС] Открываю статью: {page.key}", flush=True)
        return self._retry(page.key, lambda: self._read_article(page))

    def _read_article(self, page: Page) -> str:
        # После сбоя предыдущей страницы её iframe может ещё отсутствовать.
        # Проверяем только документ, который собираемся сохранить.
        if urlsplit(self.tab.url).hostname == "login.1c.ru":
            raise AccessError("ИТС перенаправил на страницу входа. Повторите команду.")
        try:
            response = self.tab.goto(page.url, wait_until="domcontentloaded", timeout=45000)
        except BrowserError as error:
            if "interrupted by another navigation" not in str(error):
                raise
        else:
            if response is not None:
                _check_status(response.status)
        deadline = monotonic() + 30
        while monotonic() < deadline:
            try:
                if urlsplit(self.tab.url).hostname != "its.1c.ru":
                    raise AccessError("ИТС перенаправил за пределы руководства. Проверьте вход.")
                if _login_form_visible(self.tab) or _login_form_visible(self.frame):
                    raise AccessError("ИТС показывает форму ввода пароля. Проверьте авторизацию.")
                body = self.frame.locator("body")
                if body.count():
                    # Снимок HTML и его реального базового адреса из одного DOM.
                    # URL iframe может быть about:blank; document.baseURI при этом
                    # содержит адрес исходного .htm, относительно которого живут _img/.
                    snapshot = body.evaluate(
                        "body => ({html: body.innerHTML, base_uri: body.ownerDocument.baseURI})",
                        timeout=1500,
                    )
                    html = snapshot["html"]
                    base_uri = snapshot["base_uri"]
                    dom = BeautifulSoup(html, "html.parser")
                    if _access_denied(dom.get_text(" ", strip=True)):
                        raise AccessError("Нет доступа к статье. Проверьте авторизацию и подписку.")
                    # Проверяем закладку в том же снимке HTML, который будем сохранять.
                    if _matches_article(dom, page):
                        soup = article_body(html)
                        break
            except BrowserTimeout:
                pass
            self.tab.wait_for_timeout(300)
        else:
            raise TemporaryError("не дождались нужной статьи в ИТС")
        # Канонизируем адреса относительно ИТС до сохранения HTML на диск.
        for number, image in enumerate(soup.find_all("img"), start=1):
            try:
                # Разрешаем относительный src относительно исходной статьи,
                # затем применяем существующую проверку допустимого источника.
                # Архив получает абсолютные URL; download и reparse не меняются.
                raw_src = image.get("src", "").strip()
                if not raw_src:
                    raise ValueError("У иллюстрации отсутствует src")
                image["src"] = urljoin(base_uri, raw_src)
                image["src"] = image_url(image)
            except ValueError:
                self._diagnose_image(number, image)
                raise
        print(f"[ИТС] HTML статьи получен, адреса иллюстраций проверены: {len(soup.find_all('img'))}", flush=True)
        return str(soup)

    def _diagnose_image(self, number, image) -> None:
        """Report DOM metadata only; do not make network requests or export cookies."""
        def safe_url(value):
            if value is None or value == "":
                return value
            value = str(value)
            try:
                parsed = urlsplit(value)
            except ValueError:
                return "<invalid URL>"
            if parsed.scheme and parsed.scheme not in ("http", "https"):
                return f"<{parsed.scheme}: redacted>"
            # Never include credentials, query strings or fragments in diagnostics.
            if parsed.username is not None or parsed.password is not None:
                return "<URL with credentials redacted>"
            return parsed._replace(query="", fragment="").geturl()[:600]

        report = {
            "failed_article_image_number": number,
            "parsed_src": safe_url(image.get("src")),
            "parsed_data_src": safe_url(image.get("data-src")),
            "parsed_data_original": safe_url(image.get("data-original")),
        }
        try:
            raw = self.frame.locator("body").evaluate("""body => ({
                frame_url: body.ownerDocument.URL,
                base_uri: body.ownerDocument.baseURI,
                image_count: body.querySelectorAll('img').length,
                images: Array.from(body.querySelectorAll('img'), (img, i) => ({
                    dom_index: i + 1,
                    src: img.getAttribute('src'),
                    resolved_src: img.src,
                    current_src: img.currentSrc,
                    data_src: img.getAttribute('data-src'),
                    data_original: img.getAttribute('data-original'),
                    data_lazy_src: img.getAttribute('data-lazy-src'),
                    has_srcset: img.hasAttribute('srcset'),
                    complete: img.complete,
                    natural_width: img.naturalWidth,
                    natural_height: img.naturalHeight
                }))
            })""", timeout=5000)
            report["frame_url"] = safe_url(raw["frame_url"])
            report["base_uri"] = safe_url(raw["base_uri"])
            report["dom_image_count"] = raw["image_count"]
            matches = [item for item in raw["images"] if item["src"] == image.get("src")]
            # Include all images for small articles, otherwise only matching elements.
            selected = raw["images"] if len(raw["images"]) <= 30 else matches[:10]
            report["images"] = [
                {key: safe_url(value) if key in (
                    "src", "resolved_src", "current_src", "data_src", "data_original", "data_lazy_src"
                ) else value for key, value in item.items()}
                for item in selected
            ]
        except Exception as error:
            report["diagnostic_error_type"] = type(error).__name__
        print("=== ONEC IMAGE DEBUG BEGIN ===", flush=True)
        print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)
        print("=== ONEC IMAGE DEBUG END ===", flush=True)

    def image(self, url: str) -> tuple[bytes, str]:
        sleep(0.25)
        return self._retry("Иллюстрация", lambda: self._read_image(url))

    def _read_image(self, url: str) -> tuple[bytes, str]:
        # Используем авторизацию текущего контекста без экспорта cookies.
        # APIRequestContext хранит ответы в памяти до явного освобождения.
        response = self.tab.request.get(
            url, headers={"Referer": ROOT}, max_redirects=0, timeout=30000
        )
        try:
            _check_status(response.status)
            if 300 <= response.status < 400:
                raise AccessError(f"ИТС перенаправил запрос изображения, HTTP {response.status}.")
            if "text/html" in response.headers.get("content-type", ""):
                raise AccessError("Вместо изображения пришла HTML-страница. Проверьте вход.")
            data = response.body()
            return data, _image_type(data)
        finally:
            response.dispose()


def _image_type(data: bytes) -> str:
    formats = {
        b"\x89PNG\r\n\x1a\n": "png", b"\xff\xd8\xff": "jpg",
        b"GIF87a": "gif", b"GIF89a": "gif", b"BM": "bmp",
        b"II*\x00": "tif", b"MM\x00*": "tif",
    }
    for signature, extension in formats.items():
        if data.startswith(signature):
            return extension
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "webp"
    raise ValueError("Неизвестный формат или пустое изображение")
