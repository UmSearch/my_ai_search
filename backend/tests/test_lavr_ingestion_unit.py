import unittest

import httpx

from src.ai.ingestion.lavr import LAVR_EXPORT_URL, LavrCatalogSource


XML = """<?xml version="1.0" encoding="UTF-8"?>
<yml_catalog date="2026-12-07">
  <shop><name>LAVR</name><categories><category id="1">Автохимия</category></categories>
  <offers>
    <offer id="Ln1491"><name>Жидкий ключ LAVR</name><vendorCode>Ln1491</vendorCode>
      <categoryId>1</categoryId><description>Для ослабления резьбовых соединений.</description>
      <param name="Объем">400 мл</param><price>489</price><currencyId>RUR</currencyId>
      <picture>https://lavr.ru/upload/ln1491.jpg</picture>
      <application>Нанести на соединение и выдержать.</application>
      <warning>Не распылять возле открытого огня.</warning>
    </offer>
  </offers></shop>
</yml_catalog>"""


class LavrIngestionTests(unittest.IsolatedAsyncioTestCase):
    def test_url_policy(self):
        self.assertEqual(LavrCatalogSource.validate_url(LAVR_EXPORT_URL), LAVR_EXPORT_URL)
        for url in (
            "http://lavr.ru/content/search/download.php?brand=LAVR&type=xml",
            "https://lavr.ru/content/search/download.php?brand=OTHER&type=xml",
            "https://lavr.ru.evil.test/content/search/download.php?brand=LAVR&type=xml",
            "https://user:pass@lavr.ru/content/search/download.php?brand=LAVR&type=xml",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                LavrCatalogSource.validate_url(url)

    async def test_fetch_and_parse_catalog_product(self):
        source = LavrCatalogSource(
            transport=httpx.MockTransport(
                lambda request: httpx.Response(
                    200, content=XML.encode(), headers={"content-type": "application/xml"}
                )
            )
        )
        documents = await source.fetch()
        self.assertEqual(len(documents), 1)
        document = documents[0]
        self.assertEqual(document.knowledge_domain, "lavr")
        self.assertEqual(document.source_type, "lavr_xml")
        self.assertEqual(document.catalog_data["article"], "Ln1491")
        self.assertEqual(document.catalog_data["price"], 489.0)
        self.assertIn("Меры предосторожности", document.content)
        self.assertEqual(document.images[0].source_url, "https://lavr.ru/upload/ln1491.jpg")
