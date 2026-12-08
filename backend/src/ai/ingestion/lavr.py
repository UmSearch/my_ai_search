"""Import the public LAVR product XML export without crawling product pages."""
import asyncio
import hashlib
import json
from decimal import Decimal, InvalidOperation
from urllib.parse import parse_qs, urlsplit
from xml.etree import ElementTree as ET

import httpx

from src.schemas.documents import DocumentAddSchema, DocumentImage


LAVR_EXPORT_URL = "https://lavr.ru/content/search/download.php?brand=LAVR&type=xml"
_ALLOWED_HOSTS = {"lavr.ru", "www.lavr.ru"}


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _text(node: ET.Element | None) -> str:
    if node is None:
        return ""
    return " ".join(" ".join(node.itertext()).split())


def _first_text(node: ET.Element, names: tuple[str, ...]) -> str:
    wanted = set(names)
    for child in node.iter():
        if _local_name(child.tag) in wanted:
            value = _text(child)
            if value:
                return value
    return ""


def _all_text(node: ET.Element, names: tuple[str, ...]) -> list[str]:
    wanted = set(names)
    values = []
    for child in node.iter():
        if _local_name(child.tag) in wanted:
            value = _text(child)
            if value and value not in values:
                values.append(value)
    return values


def _price(value: str) -> float | None:
    if not value:
        return None
    try:
        return float(Decimal(value.replace(" ", "").replace(",", ".")))
    except (InvalidOperation, ValueError):
        return None


class LavrCatalogSource:
    def __init__(self, transport=None, max_bytes: int = 50_000_000):
        self.transport = transport
        self.max_bytes = max_bytes

    @staticmethod
    def validate_url(url: str) -> str:
        parsed = urlsplit(url.strip())
        query = parse_qs(parsed.query)
        if (
            parsed.scheme != "https"
            or parsed.hostname not in _ALLOWED_HOSTS
            or parsed.username
            or parsed.password
            or parsed.port not in (None, 443)
            or parsed.path != "/content/search/download.php"
            or query.get("brand") != ["LAVR"]
            or query.get("type") != ["xml"]
        ):
            raise ValueError("Only the official LAVR XML export is allowed")
        return LAVR_EXPORT_URL

    async def fetch(self, url: str = LAVR_EXPORT_URL) -> list[DocumentAddSchema]:
        url = self.validate_url(url)
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(120.0, connect=120.0),
            follow_redirects=False,
            transport=self.transport,
        ) as client:
            for attempt in range(3):
                try:
                    response = await client.get(url)
                    break
                except httpx.RequestError:
                    if attempt == 2:
                        raise
                    await asyncio.sleep(2**attempt)
            if response.is_redirect:
                raise ValueError("The LAVR export must not redirect")
            response.raise_for_status()
            content_type = response.headers.get("content-type", "").lower()
            if all(token not in content_type for token in ("xml", "text", "octet-stream")):
                raise ValueError("Expected an XML LAVR export")
            if len(response.content) > self.max_bytes:
                raise ValueError("The LAVR export is too large")
            return self.parse(response.content, url)

    def parse(self, payload: bytes, source_url: str = LAVR_EXPORT_URL) -> list[DocumentAddSchema]:
        self.validate_url(source_url)
        root = ET.fromstring(payload)
        categories = {
            category.get("id", ""): _text(category)
            for category in root.iter()
            if _local_name(category.tag) == "category" and category.get("id")
        }
        product_nodes = [
            node for node in root.iter()
            if _local_name(node.tag) in {"offer", "product", "item"}
            and (_first_text(node, ("name", "title", "product_name")) or node.get("id"))
        ]
        if not product_nodes:
            raise ValueError("No product records found in the LAVR XML export")

        documents = []
        for position, node in enumerate(product_nodes):
            document = self._document_from_node(node, position, source_url, categories)
            if document is not None:
                documents.append(document)
        if not documents:
            raise ValueError("The LAVR XML export contains no usable products")
        return documents

    def _document_from_node(
        self, node: ET.Element, position: int, source_url: str, categories: dict[str, str]
    ) -> DocumentAddSchema | None:
        name = _first_text(node, ("name", "title", "product_name", "model"))
        article = _first_text(node, ("article", "sku", "vendorcode", "vendor_code", "code"))
        article = article or node.get("id", "")
        if not name or not article:
            return None

        category = _first_text(node, ("category", "category_name", "section", "group"))
        if not category:
            category_id = _first_text(node, ("categoryid", "category_id"))
            category = categories.get(category_id, "")
        description = _first_text(node, ("description", "annotation", "short_description", "full_description"))
        instructions = _all_text(node, ("instruction", "instructions", "application", "usage", "how_to_use"))
        precautions = _all_text(node, ("precaution", "precautions", "safety", "warning", "warnings"))
        compatibility = _all_text(node, ("compatibility", "compatible", "vehicle", "application_area"))
        characteristics = {}
        for child in node.iter():
            key = _local_name(child.tag)
            value = _text(child)
            if key in {"param", "property", "characteristic", "feature"} and value:
                label = child.get("name") or child.get("key") or key
                characteristics[label] = value

        price_text = _first_text(node, ("price", "price_retail", "retail_price"))
        currency = _first_text(node, ("currency", "currency_id", "currencyid")) or node.get("currency", "")
        image_urls = _all_text(node, ("picture", "image", "image_url", "photo"))
        images = [
            DocumentImage(source_url=image, caption=name, position=index)
            for index, image in enumerate(image_urls)
            if image.startswith(("https://", "http://"))
        ]
        catalog_data = {
            "brand": "LAVR",
            "article": article,
            "category": category or None,
            "description": description or None,
            "characteristics": characteristics,
            "instructions": instructions,
            "precautions": precautions,
            "compatibility": compatibility,
            "price": _price(price_text),
            "currency": currency or None,
            "availability": _first_text(node, ("availability", "available", "stock")) or None,
            "images": [image.source_url for image in images],
            "source_export": source_url,
        }
        content_parts = [
            f"Товар: {name}",
            f"Артикул: {article}",
            f"Категория: {category}" if category else "",
            f"Описание: {description}" if description else "",
            "Характеристики: " + "; ".join(f"{key}: {value}" for key, value in characteristics.items()),
            "Способ применения: " + " ".join(instructions),
            "Меры предосторожности: " + " ".join(precautions),
            "Совместимость и область применения: " + " ".join(compatibility),
            f"Цена в выгрузке: {price_text} {currency}".strip() if price_text else "",
        ]
        content = "\n".join(part for part in content_parts if part.strip())
        document_url = f"{source_url}#article={article}"
        checksum = hashlib.sha256(
            json.dumps(catalog_data, ensure_ascii=False, sort_keys=True).encode()
        ).hexdigest()
        return DocumentAddSchema(
            knowledge_domain="lavr",
            source_type="lavr_xml",
            source_url=document_url,
            title=f"{name} / {article}",
            content=content,
            checksum=checksum,
            manufacturer="LAVR",
            images=images,
            catalog_data=catalog_data,
        )
