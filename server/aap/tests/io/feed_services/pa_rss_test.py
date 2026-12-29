import os
from bson import ObjectId
from unittests import AAPTestCase
from aioresponses import aioresponses
from superdesk import get_resource_service
from aap.io.feeding_services.pa_rss import PARSSFeedingService

PROVIDER_URL = "https://some.api.io/v1/item"
PROVIDER = {
    "_id": ObjectId("68eeeb7f3690206b3712d0a6"),
    "config": {"url": PROVIDER_URL, "field_aliases": []},
}


class aprssTestCase(AAPTestCase):
    filename = "pa_rss.xml"

    async def asyncSetUp(self):
        await super().asyncSetUp()
        await get_resource_service("ingest_providers").post_async([PROVIDER])
        dirname = os.path.dirname(os.path.realpath(__file__))
        fixture = os.path.normpath(os.path.join(dirname, "../fixtures", self.filename))
        with open(fixture) as f:
            self.xml = f.read()

    async def test_pa_atom(self):
        provider = PROVIDER.copy()
        service = PARSSFeedingService()
        service.provider = provider

        with aioresponses() as mocked:
            mocked.get(PROVIDER_URL, body=self.xml)
            results = await service._update(provider, {})

        items = results[0]

        self.assertEqual(len(items), 1)
        target_item = items[0]

        self.assertEqual(
            target_item.get("body_html"), "<p>England loses the Ashes again.</p>"
        )
        self.assertNotIn("abstract", target_item)

        subjects = target_item.get("subject", [])
        self.assertTrue(any(s["qcode"] == "15000000" for s in subjects))

        qcodes = [s["qcode"] for s in subjects]

        target_item["slugline"] = "Cricket England"

        self.assertEqual(len(qcodes), len(set(qcodes)), "Duplicate subjects found!")
