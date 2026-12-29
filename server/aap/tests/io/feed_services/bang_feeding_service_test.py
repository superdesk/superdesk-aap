import os
from aioresponses import aioresponses
from superdesk import get_resource_service
from unittests import AAPTestCase
from aap.io.feeding_services.bang import BangFeedingService


PROVIDER = {"_id": "test_provider",
            "config": {
                "showbiz_url": "https://url.com/111/aa",
                "music_url": "https://url.com/222/bb",
                "movies_url": "https://url.com/333/cc"
            },
            "feed_parser": "Bang Showbiz"
            }

VOCABULARIES = [
    {"_id": "locators",
     "items": []
     }
]


class bangTestCase(AAPTestCase):

    _calls = None
    filename = "ABC3058248.xml"

    async def asyncSetUp(self):
        await super().asyncSetUp()
        await get_resource_service('vocabularies').create_async(VOCABULARIES)
        await get_resource_service('ingest_providers').create_async([PROVIDER])
        dirname = os.path.dirname(os.path.realpath(__file__))
        fixture = os.path.normpath(os.path.join(dirname, "../fixtures", self.filename))
        with open(fixture) as f:
            self.xml = f.read()

    async def test_request(self):
        provider = PROVIDER.copy()
        service = BangFeedingService()
        service.provider = provider
        urls = list(provider['config'].values())
        with aioresponses() as mocked:
            for url in urls:
                mocked.get(url, body=self.xml)
            items = await service._update(provider, {})
        self.assertEqual(len(items), 3)
