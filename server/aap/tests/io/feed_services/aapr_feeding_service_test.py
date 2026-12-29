import os
import json
import re
from aioresponses import aioresponses
from superdesk import get_resource_service
from unittests import AAPTestCase
from aap.io.feeding_services.aapr import AAPRFeedingService


PROVIDER = {
    "_id": "test_provider",
    "config": {
        "username": "test",
        "password": "test",
        "auth_required": False,
        # Fake URLs used as we are mocking a request anyway
        "login_api_url": "https://contentaapr.com.au/api/v1.0/auth/login",
        "token": "token",
        "token_expiry": "20261020T041827+0000",
        "releases_api_url": "https://contentaapr.com.au/api/v1.0/releases",
        "releases_public_url": "https://contentaapr.com.au/api/v1.0/releases"
        # "kill_email": "test@a.com"
    },
}


class AAPRTestCase(AAPTestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        await get_resource_service("archive").create_async(
            [
                {
                    "_id": "123456789",
                    "ingest_id": "AAPR20261016T043100",
                    "state": "published",
                    "type": "text",
                    "_current_version": 1,
                    "unique_name": "1234",
                    "pubstatus": "usable",
                }
            ],
        )
        await get_resource_service("ingest").create_async(
            [
                {
                    "_id": "123456789",
                    "guid": "AAPRb02c6ea1-2d4c-481a-b33a-5d9b5790ced7:1",
                }
            ],
        )
        await get_resource_service("ingest_providers").create_async([PROVIDER])

    async def test_request(self):
        provider = PROVIDER.copy()
        service = AAPRFeedingService()
        release_url = "https://contentaapr.com.au/api/v1.0/releases/b02c6ea1-2d4c-481a-b33a-5d9b5790ced7"
        releases_url = PROVIDER["config"]["releases_api_url"]
        dirname = os.path.dirname(os.path.realpath(__file__))
        fixture = os.path.normpath(os.path.join(dirname, "../fixtures", "aapr.json"))
        with open(fixture, "r") as f:
            release = json.load(f)

        with aioresponses() as mocked:
            mocked.post(
                PROVIDER["config"]["login_api_url"],
                payload={"auth_token": "token", "expires": "20261020T041827+0000"},
            )
            summary = "Revolutionary breath lozenges - delivering breath that smells like burnt toast."
            mocked.get(
                re.compile(rf"^{re.escape(releases_url)}\?"),
                payload={
                    "data": [
                        {
                            "url": release_url,
                            "dateline": "SYDNEY, Oct. 16, 2026",
                            "summary": summary,
                            "release_id": "b02c6ea1-2d4c-481a-b33a-5d9b5790ced7",
                            "date": "20261016T043100+0000",
                            "title": "AAPR launches revolutionary breath lozenges - TOAST",
                        }
                    ]
                },
            )
            mocked.get(release_url, payload=release)
            results = await service._update(provider, {})

        items = results[0]
        self.assertEqual(
            items[0]["headline"],
            "AAPR launches revolutionary breath lozenges - TOAST",
        )
        self.assertEqual(len(items[0]["extra"]["multimedia"]), 3)
        self.assertIn("thumbnailurl", items[0]["extra"]["multimedia"][0])
        self.assertEqual(items[0]["extra"]["multimedia"][0].get("type"), "photo")
