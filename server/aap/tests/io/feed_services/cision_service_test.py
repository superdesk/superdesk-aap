import os
import json
import re
from aioresponses import aioresponses
from superdesk import get_resource_service
from unittests import AAPTestCase
from aap.io.feeding_services.cision import CisionFeedingService


PROVIDER = {"_id": "test_provider",
            "config": {
                "username": "test",
                "password": "test",
                "auth_required": False,
                "login_api_url": "https://contentapi.cision.com/api/v1.0/auth/login",
                "token": "token",
                "token_expiry": "20220620T041827+0000",
                "releases_api_url": "https://contentapi.cision.com/api/v1.0/releases",
                "kill_email": "test@a.com"
            }
            }

VOCABULARIES = [{
    "_id": "prnnewswire_location_map",
    "items": [
        {
            "is_active": True,
            "geocode": "USA",
            "qcode": "US"
        },
        {
            "is_active": True,
            "geocode": "CAM",
            "qcode": "CAM"
        },
        {
            "is_active": True,
            "geocode": "UNK",
            "qcode": "UK"
        },
        {
            "is_active": True,
            "geocode": "NZD",
            "qcode": "NZ"
        },
        {
            "is_active": True,
            "geocode": "MDE",
            "qcode": "MID"
        },
        {
            "is_active": True,
            "geocode": "JPN",
            "qcode": "JPN"
        },
        {
            "is_active": True,
            "geocode": "IE",
            "qcode": "IRE"
        },
        {
            "is_active": True,
            "geocode": "EUR",
            "qcode": "EUR"
        },
        {
            "is_active": True,
            "geocode": "CHN",
            "qcode": "CHN"
        },
        {
            "is_active": True,
            "geocode": "CAN",
            "qcode": "CAN"
        },
        {
            "is_active": True,
            "geocode": "AFR",
            "qcode": "AFR"
        },
        {
            "is_active": True,
            "geocode": "ASA",
            "qcode": "ASIA"
        }
    ]
},
    {"_id": "locators",
     "items": []
     }
]


class cisionTestCase(AAPTestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        await get_resource_service('vocabularies').create_async(VOCABULARIES)
        await get_resource_service('archive').create_async([{
            '_id': "123456789", "ingest_id": "cision20200706C2855",
            "state": "published", "type": "text", "_current_version": 1,
            "unique_name": "1234", "pubstatus": "usable"
        }])
        await get_resource_service('ingest').create_async([{
            '_id': "123456789", "guid": "cision20221115AE36825:1"
        }])
        await get_resource_service('ingest_providers').create_async([PROVIDER])

    async def _update_with_response(self, service, provider, entry, release=None):
        login_url = provider['config']['login_api_url']
        releases_url = provider['config']['releases_api_url']
        with aioresponses(passthrough=["http://localhost:9200"]) as mocked:
            mocked.post(
                login_url,
                payload={"auth_token": "token", "expires": "20200804T181906+0000"},
            )
            mocked.get(
                re.compile(rf"^{re.escape(releases_url)}\?"),
                payload={"data": [entry]},
            )
            if release is not None:
                mocked.get(entry['url'], payload=release)
            return await service._update(provider, {})

    async def test_request(self):
        provider = PROVIDER.copy()
        service = CisionFeedingService()
        service.provider = provider
        release_url = "https://contentapi.cision.com/api/v1.0/releases/20200706C2855"
        published_entry = {
            "company": ["ACME Limited"],
            "date": "20200706T154100+0000",
            "release_id": "20200706C2855",
            "title": "ACME Does Something",
            "url": release_url,
            "status": "PUBLISHED",
            "summary": "no dateline source",
            "dateline": "DALLAS, Aug. 28, 2020",
        }
        dirname = os.path.dirname(os.path.realpath(__file__))
        fixture = os.path.normpath(os.path.join(dirname, '../fixtures', 'cision.json'))
        with open(fixture, 'r') as f:
            release = json.load(f)

        with self.app.mail.record_messages() as outbox:
            items = (await self._update_with_response(service, provider, published_entry, release))[0]
            self.assertEqual(items[0]['headline'], 'ACME Provides Business Update on Hurricane Laura Impact')

            deleted_entry = {
                "company": ["ACME"],
                "release_id": "20200706C2855",
                "status": "DELETED",
                "summary": (
                    "<p>We are advised by ACME that journalists and other readers should disregard the news "
                    "release, ACME Got it wrong and will pretend it never happened, issued "
                    "<span class=\"xn-chron\">July 19, 2022</span> over PR Newswire.</p><p></p><p>SOURCE  ACME</p>"
                ),
                "date": "20200706T154100+0000",
                "title": "/DISREGARD RELEASE: ACME/",
                "url": None,
            }
            items = (await self._update_with_response(service, provider, deleted_entry))[0]
            self.assertEqual(len(items), 0)
            self.assertEqual(len(outbox), 1)
            self.assertEqual(outbox[0].subject, 'CISION: /DISREGARD RELEASE: ACME/')

            items = (await self._update_with_response(service, provider, deleted_entry))[0]
            self.assertEqual(len(items), 0)
            self.assertEqual(len(outbox), 1)

            provider['config']['last_deleted_release_id'] = ''
            items = (await self._update_with_response(service, provider, deleted_entry))[0]
            self.assertEqual(len(items), 0)
            self.assertEqual(len(outbox), 1)
