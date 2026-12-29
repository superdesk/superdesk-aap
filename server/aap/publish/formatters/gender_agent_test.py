import json
from unittest.mock import AsyncMock, patch

from aioresponses import aioresponses
from yarl import URL

from superdesk.tests import TestCase
from apps.publish import init_app
from .gender_agent import GenderAgentFormatter


class GenderAgentFormatterTest(TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.formatter = GenderAgentFormatter()
        init_app(self.app)

        self.valid_article = {
            "guid": "1234",
            "headline": "Premier's announcement on local 'schools'",
            "type": "text",
            "byline": "Jane Doe",
            "subject": [{"qcode": "05005002", "name": "middle schools"}],
            "anpa_category": [{"name": "Australian General News", "qcode": "a"}],
            "body_html": "<p>First 'quoted' paragraph.</p><p>Second paragraph.</p>",
        }

        self.subscriber = {
            "_id": 1,
            "name": "Test Subscriber",
            "destinations": [
                {
                    "delivery_type": "http_push",
                    "config": {
                        "resource_url": "http://test.com.au/run_sse",
                        "secret_token": "SecretApp",
                    },
                }
            ],
        }

    def test_can_format(self):
        self.assertTrue(self.formatter.can_format("aap gender", {"type": "text"}))

    async def test_format_existing_session_success(self):
        url = "http://test.com.au/apps/SecretApp/users/user_sd/sessions/session_sd"
        with aioresponses() as mocked, patch(
            'superdesk.publish.formatters.ninjs_formatter.generate_sequence_number',
            new_callable=AsyncMock,
            return_value=1,
        ):
            mocked.get(url, status=200, payload={})
            results = await self.formatter.format(self.valid_article, self.subscriber)

        self.assertEqual(len(results), 1)
        seq, raw_doc = results[0]
        self.assertEqual(len(mocked.requests[('GET', URL(url))]), 1)
        payload = json.loads(raw_doc)

        self.assertEqual(payload["app_name"], "SecretApp")
        self.assertEqual(payload["user_id"], "user_sd")
        self.assertEqual(payload["session_id"], "session_sd")

        # Validate the payload
        inner_body = json.loads(payload["new_message"]["parts"][0]["text"])
        self.assertEqual(inner_body["item_id"], "1234")
        self.assertEqual(
            inner_body["title"], "Premier s announcement on local  schools "
        )
        self.assertIn("First  quoted  paragraph. Second paragraph.", inner_body["body"])
        self.assertEqual(inner_body["byline"], "Jane Doe")

    async def test_format_creates_session_when_missing(self):
        url = "http://test.com.au/apps/SecretApp/users/user_sd/sessions/session_sd"
        with aioresponses() as mocked, patch(
            'superdesk.publish.formatters.ninjs_formatter.generate_sequence_number',
            new_callable=AsyncMock,
            return_value=1,
        ):
            mocked.get(url, status=404, body="not found")
            mocked.post(url, status=200, payload={"created": True})
            results = await self.formatter.format(self.valid_article, self.subscriber)

        self.assertEqual(len(mocked.requests[('GET', URL(url))]), 1)
        self.assertEqual(len(mocked.requests[('POST', URL(url))]), 1)
        self.assertEqual(len(results), 1)
