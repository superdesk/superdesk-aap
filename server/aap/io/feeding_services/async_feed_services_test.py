import re
from unittest.mock import AsyncMock, Mock, patch

from aioresponses import aioresponses
from superdesk.tests import TestCase

from aap.io.feeding_services.aapr import AAPRFeedingService
from aap.io.feeding_services.bang import BangFeedingService
from aap.io.feeding_services.cision import CisionFeedingService


AAPR_LOGIN_URL = "https://contentaapr.com.au/api/v1.0/auth/login"
AAPR_RELEASES_URL = "https://contentaapr.com.au/api/v1.0/releases"
CISION_RELEASES_URL = "https://contentapi.cision.com/api/v1.0/releases"


def make_provider(login_url, releases_url, **config):
    return {
        "_id": "test_provider",
        "config": {
            "username": "test-user",
            "password": "test-password",
            "login_api_url": login_url,
            "releases_api_url": releases_url,
            "releases_public_url": "https://contentaapr.com.au/public/",
            **config,
        },
    }


class AAPRFeedingServiceAsyncTestCase(TestCase):
    def test_valid_token_accepts_legacy_expiry_without_timezone(self):
        provider = make_provider(
            AAPR_LOGIN_URL,
            AAPR_RELEASES_URL,
            token="aapr-token",
            token_expiry="20991231T235959",
        )

        self.assertTrue(AAPRFeedingService()._valid_token(provider))

    async def test_config_test_logs_in(self):
        provider = make_provider(AAPR_LOGIN_URL, AAPR_RELEASES_URL)
        service = AAPRFeedingService()

        with aioresponses() as mocked:
            mocked.post(
                AAPR_LOGIN_URL,
                payload={"auth_token": "aapr-token", "expires": "20991231T235959+0000"},
            )
            await service.config_test(provider)

        self.assertEqual(provider["config"]["username"], "test-user")

    async def test_update_fetches_release_and_persists_checkpoint(self):
        provider = make_provider(
            AAPR_LOGIN_URL,
            AAPR_RELEASES_URL,
            token="aapr-token",
            token_expiry="20991231T235959+0000",
            last_release_id=None,
        )
        provider_service = Mock(system_update_async=AsyncMock())
        service = AAPRFeedingService()
        release_url = f"{AAPR_RELEASES_URL}/release-1"

        with patch(
            "aap.io.feeding_services.aapr.superdesk.get_resource_service",
            return_value=provider_service,
        ):
            with aioresponses() as mocked:
                mocked.get(
                    re.compile(rf"^{re.escape(AAPR_RELEASES_URL)}\?"),
                    payload={
                        "data": [
                            {
                                "url": release_url,
                                "date": "20260415T023000+0000",
                                "release_id": "release-1",
                                "summary": "Release summary",
                                "title": "Release headline",
                            }
                        ]
                    },
                )
                mocked.get(
                    release_url,
                    payload={
                        "data": {
                            "release_id": "release-1",
                            "title": "Release headline",
                            "body": "<p>Release body</p>",
                            "date": "20260415T023000+0000",
                        }
                    },
                )
                items = await service._update(provider, {})

        self.assertEqual(items[0][0]["headline"], "Release headline")
        self.assertEqual(provider["config"]["last_release_id"], "release-1")
        self.assertEqual(provider_service.system_update_async.await_count, 1)

    async def test_release_failure_clears_token(self):
        provider = make_provider(
            AAPR_LOGIN_URL,
            AAPR_RELEASES_URL,
            token="stale-token",
            token_expiry="20991231T235959+0000",
            last_release_id=None,
        )
        provider_service = Mock(system_update_async=AsyncMock())
        service = AAPRFeedingService()

        with patch(
            "aap.io.feeding_services.aapr.superdesk.get_resource_service",
            return_value=provider_service,
        ):
            with aioresponses() as mocked:
                mocked.get(re.compile(rf"^{re.escape(AAPR_RELEASES_URL)}\?"), status=500)
                items = await service._update(provider, {})

        self.assertEqual(items, [])
        self.assertIsNone(provider["config"]["token"])
        self.assertIsNone(provider["config"]["token_expiry"])
        provider_service.system_update_async.assert_awaited_once()


class CisionFeedingServiceAsyncTestCase(TestCase):
    def test_valid_token_accepts_legacy_expiry_without_timezone(self):
        provider = make_provider(
            "https://contentapi.cision.com/api/v1.0/auth/login",
            CISION_RELEASES_URL,
            token="cision-token",
            token_expiry="20991231T235959",
        )

        self.assertTrue(CisionFeedingService()._valid_token(provider))

    async def test_deleted_release_is_unpublished_notified_and_checkpointed(self):
        provider = make_provider(
            "https://contentapi.cision.com/api/v1.0/auth/login",
            CISION_RELEASES_URL,
            token="cision-token",
            token_expiry="20991231T235959+0000",
            kill_email="kill@example.com",
            last_deleted_release_id=None,
            last_release_id=None,
        )
        vocabulary_service = Mock(
            find_one_async=AsyncMock(
                side_effect=[
                    {"items": []},
                    {"items": []},
                ]
            )
        )
        archive_service = Mock(
            find_one_async=AsyncMock(return_value={"_id": "archive-1", "pubstatus": "usable"})
        )
        unpublish_service = Mock(patch_async=AsyncMock())
        provider_service = Mock(system_update_async=AsyncMock())
        resource_services = {
            "vocabularies": vocabulary_service,
            "archive": archive_service,
            "archive_unpublish": unpublish_service,
            "ingest_providers": provider_service,
        }
        service = CisionFeedingService()
        entry = {
            "release_id": "deleted-release",
            "status": "DELETED",
            "title": "A removed story",
            "summary": "Please disregard this story",
            "date": "20260415T023000+0000",
        }
        send_email = AsyncMock()

        with (
            patch(
                "aap.io.feeding_services.cision.superdesk.get_resource_service",
                side_effect=resource_services.__getitem__,
            ),
            patch("aap.io.feeding_services.cision.get_config", return_value=["admin@example.com"], create=True),
            patch("aap.io.feeding_services.cision.render_template", new_callable=AsyncMock) as render_template,
            patch("aap.io.feeding_services.cision.send_email", send_email),
        ):
            render_template.side_effect = ["<p>HTML</p>", "plain text"]
            with aioresponses() as mocked:
                mocked.get(
                    re.compile(rf"^{re.escape(CISION_RELEASES_URL)}\?"),
                    payload={"data": [entry]},
                )
                items = await service._update(provider, {})

        self.assertEqual(items, [[]])
        archive_service.find_one_async.assert_awaited_once_with(
            req=None, ingest_id="cisiondeleted-release"
        )
        unpublish_service.patch_async.assert_awaited_once_with(
            id="archive-1",
            updates={
                "auto_publish": True,
                "headline": "A removed story",
                "body_html": "Please disregard this story",
                "abstract": "A removed story",
            },
        )
        send_email.assert_awaited_once_with(
            subject="CISION: A removed story",
            sender="admin@example.com",
            recipients=["kill@example.com"],
            html_body="<p>HTML</p>",
            text_body="plain text",
        )
        self.assertEqual(provider["config"]["last_deleted_release_id"], "deleted-release")
        self.assertGreaterEqual(provider_service.system_update_async.await_count, 1)


class BangFeedingServiceAsyncTestCase(TestCase):
    async def test_update_fetches_all_configured_feeds_and_awaits_parser(self):
        provider = {
            "_id": "bang-provider",
            "config": {
                "music_url": "https://bang.example/music.xml",
                "movies_url": "https://bang.example/movies.xml",
                "showbiz_url": "https://bang.example/showbiz.xml",
            },
        }
        parser = Mock(parse=AsyncMock(return_value=[{"guid": "bang-story"}]))
        service = BangFeedingService()
        service.provider = provider
        urls = list(provider["config"].values())

        with patch.object(service, "get_feed_parser", new_callable=AsyncMock, return_value=parser):
            with aioresponses() as mocked:
                for url in urls:
                    mocked.get(url, body="<NewsML />")
                items = await service._update(provider, {})

        self.assertEqual(len(items), 3)
        self.assertEqual(parser.parse.await_count, 3)
        self.assertEqual([item[0]["guid"] for item in items], ["bang-story"] * 3)
