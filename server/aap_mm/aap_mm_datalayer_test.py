import json
import re
from unittest.mock import AsyncMock, Mock, patch
from urllib.parse import parse_qs, urlsplit

from aioresponses import aioresponses
from superdesk.errors import SuperdeskApiError
from superdesk.metadata.item import PUB_STATUS
from superdesk.tests import TestCase

from aap_mm import AAPSearchIngestServiceAsync
from aap_mm.aap_mm_datalayer import AAPMMDatalayer


SEARCH_URL = "https://media.example"
ANONYMOUS_TOKEN_URL = f"{SEARCH_URL}/Users/AnonymousToken"
SEARCH_ENDPOINT = re.compile(rf"^{re.escape(SEARCH_URL)}/Assets/search\?")


def make_asset(asset_id="asset-1", **values):
    return {
        "AssetId": asset_id,
        "Title": "Archive image",
        "Description": "An image from the archive",
        "Credit": "AAP",
        "CreationDate": "2025-02-03T04:05:06+00:00",
        "AssetType": "IMAGE",
        "Preview": {"Href": "https://media.example/files/original.jpg"},
        "Thumbnail": {"Href": "https://media.example/files/thumbnail.jpg"},
        "SpecialInstructions": "",
        **values,
    }


class AAPMMDatalayerTestCase(TestCase):
    def setUp(self):
        super().setUp()
        self.datalayer = AAPMMDatalayer(self.app)
        self.datalayer.init_app(self.app)

    async def test_find_async_authenticates_builds_query_and_checks_crop_sizes(self):
        vocabulary_service = Mock(
            find_one_async=AsyncMock(
                return_value={"items": [{"height": 150, "width": 150}]}
            )
        )
        response = {
            "Assets": [
                make_asset(OriginalImageHeight="100", OriginalImageWidth="100")
            ],
            "Total": 1,
            "FacetResults": {},
        }
        request = {
            "query": {
                "bool": {
                    "filter": [
                        {"term": {"type": json.dumps(["picture"])}},
                        {"term": {"category": json.dumps(["S"])}},
                    ]
                }
            },
            "post_filter": {
                "and": [{"range": {"firstcreated": {"gte": "now-7d"}}}]
            },
            "sort": [{"firstcreated": "desc"}],
            "size": 10,
            "from": 20,
        }

        with (
            patch("aap_mm.aap_mm_datalayer.get_config", return_value=SEARCH_URL),
            patch(
                "aap_mm.aap_mm_datalayer.get_resource_service",
                return_value=vocabulary_service,
            ),
            aioresponses() as mocked,
        ):
            mocked.get(ANONYMOUS_TOKEN_URL, headers={"Set-Cookie": "archive=anon"})
            mocked.post(SEARCH_ENDPOINT, payload=response)

            cursor = await self.datalayer.find_async("aapmm", request, None)

        self.assertEqual(len(cursor.docs), 1)
        self.assertEqual(cursor.docs[0]["pubstatus"], PUB_STATUS.HOLD)
        vocabulary_service.find_one_async.assert_awaited_once_with(
            req=None, _id="crop_sizes"
        )

        search_url = next(
            str(url)
            for (method, url) in mocked.requests
            if method == "POST" and url.path.endswith("/Assets/search")
        )
        self.assertEqual(
            parse_qs(urlsplit(search_url).query),
            {"Query": ["*"], "pageSize": ["10"], "pageNumber": ["3"]},
        )

    async def test_find_async_retries_server_errors_with_bounded_attempts(self):
        with (
            patch("aap_mm.aap_mm_datalayer.get_config", return_value=SEARCH_URL),
            aioresponses() as mocked,
        ):
            mocked.get(
                ANONYMOUS_TOKEN_URL,
                headers={"Set-Cookie": "archive=anon"},
                repeat=True,
            )
            mocked.post(SEARCH_ENDPOINT, status=503, repeat=True)

            with self.assertRaises(SuperdeskApiError):
                await self.datalayer.find_async("aapmm", {"query": {}}, None)

        search_requests = [
            requests
            for (method, url), requests in mocked.requests.items()
            if method == "POST" and url.path.endswith("/Assets/search")
        ]
        self.assertEqual(sum(len(requests) for requests in search_requests), 3)

    async def test_find_one_raw_async_downloads_and_stores_media_asynchronously(self):
        asset_url = f"{SEARCH_URL}/Assets/asset-2"
        login_url = f"{SEARCH_URL}/Users/login"
        resolutions_url = f"{SEARCH_URL}/Assets/Resolutions"
        original_url = f"{SEARCH_URL}/Assets/asset-2/Original/download"
        put_async = AsyncMock(return_value="media-2")
        rendition_result = {"original": {"media": "media-2"}}

        with (
            patch("aap_mm.aap_mm_datalayer.get_config", return_value=SEARCH_URL),
            patch(
                "aap_mm.aap_mm_datalayer.process_file_from_stream",
                return_value=("original.jpg", "image/jpeg", {}),
            ),
            patch(
                "aap_mm.aap_mm_datalayer.get_renditions_spec_async",
                new_callable=AsyncMock,
                return_value={},
            ) as get_renditions_spec,
            patch(
                "aap_mm.aap_mm_datalayer.create_renditions_in_celery",
                new_callable=AsyncMock,
                return_value=rendition_result,
            ) as create_renditions,
            patch.object(self.app.media, "put_async", put_async),
            aioresponses() as mocked,
        ):
            mocked.post(login_url, headers={"Set-Cookie": "archive=authenticated"})
            mocked.get(asset_url, payload=make_asset("asset-2"))
            mocked.post(resolutions_url, payload={"Image": [{"Name": "Original"}]})
            mocked.get(original_url, body=b"original image bytes")

            await self.datalayer.set_credentials_async("archive-user", "secret")
            item = await self.datalayer.find_one_raw_async("aapmm", "asset-2")

        self.assertEqual(item["_id"], "asset-2")
        self.assertEqual(item["renditions"], rendition_result)
        put_async.assert_awaited_once()
        get_renditions_spec.assert_awaited_once_with(no_custom_crops=True)
        create_renditions.assert_awaited_once_with(
            "media-2",
            {},
            "image",
            delete_all_on_error=True,
            insert_metadata=False,
            content_type="image/jpeg",
        )

    async def test_find_one_raw_async_deletes_media_when_rendition_generation_fails(self):
        asset_url = f"{SEARCH_URL}/Assets/asset-4"
        original_url = "https://media.example/files/original.jpg"
        put_async = AsyncMock(return_value="media-4")
        delete_async = AsyncMock()

        with (
            patch("aap_mm.aap_mm_datalayer.get_config", return_value=SEARCH_URL),
            patch(
                "aap_mm.aap_mm_datalayer.process_file_from_stream",
                return_value=("original.jpg", "image/jpeg", {}),
            ),
            patch(
                "aap_mm.aap_mm_datalayer.get_renditions_spec_async",
                new_callable=AsyncMock,
                return_value={},
            ),
            patch(
                "aap_mm.aap_mm_datalayer.create_renditions_in_celery",
                new_callable=AsyncMock,
                side_effect=RuntimeError("rendition service unavailable"),
            ),
            patch.object(self.app.media, "put_async", put_async),
            patch.object(self.app.media, "delete_async", delete_async),
            aioresponses() as mocked,
        ):
            mocked.get(ANONYMOUS_TOKEN_URL, headers={"Set-Cookie": "archive=anon"})
            mocked.get(asset_url, payload=make_asset("asset-4"))
            mocked.get(original_url, body=b"original image bytes")

            with self.assertRaises(SuperdeskApiError):
                await self.datalayer.find_one_raw_async("aapmm", "asset-4")

        put_async.assert_awaited_once()
        delete_async.assert_awaited_once_with("media-4")

    async def test_find_one_raw_async_downloads_video_and_saves_thumbnail(self):
        asset_url = f"{SEARCH_URL}/Assets/asset-video"
        video_url = "https://media.example/files/video.mp4"
        thumbnail_url = "https://media.example/files/video-thumbnail.jpg"
        put_async = AsyncMock(side_effect=["media-video", "media-thumbnail"])
        rendition_result = {"original": {"media": "media-video"}}

        def config_value(config_type, key):
            return SEARCH_URL if key == "AAP_MM_SEARCH_URL" else "https"

        with (
            patch(
                "aap_mm.aap_mm_datalayer.get_config", side_effect=config_value
            ),
            patch(
                "aap_mm.aap_mm_datalayer.process_file_from_stream",
                side_effect=[
                    ("clip.mp4", "video/mp4", {}),
                    ("thumbnail.jpg", "image/jpeg", {}),
                ],
            ),
            patch(
                "aap_mm.aap_mm_datalayer.get_renditions_spec_async",
                new_callable=AsyncMock,
                return_value={},
            ),
            patch(
                "aap_mm.aap_mm_datalayer.create_renditions_in_celery",
                new_callable=AsyncMock,
                return_value=rendition_result,
            ),
            patch("aap_mm.aap_mm_datalayer.url_for", return_value="https://desk/media-thumbnail") as url_for,
            patch.object(self.app.media, "put_async", put_async),
            aioresponses() as mocked,
        ):
            mocked.get(ANONYMOUS_TOKEN_URL, headers={"Set-Cookie": "archive=anon"})
            mocked.get(
                asset_url,
                payload=make_asset(
                    "asset-video",
                    AssetType="VIDEO",
                    Preview=[{"Href": video_url}],
                    Layout={"Href": thumbnail_url},
                ),
            )
            mocked.get(video_url, body=b"video bytes")
            mocked.get(thumbnail_url, body=b"thumbnail bytes")

            item = await self.datalayer.find_one_raw_async("aapmm", "asset-video")

        self.assertEqual(item["renditions"]["original"], rendition_result["original"])
        self.assertEqual(
            item["renditions"]["thumbnail"],
            {
                "href": "https://desk/media-thumbnail",
                "media": "media-thumbnail",
                "mimetype": "image/jpeg",
            },
        )
        self.assertEqual(put_async.await_count, 2)
        url_for.assert_called_once_with(
            "upload_raw.get_upload_as_data_uri",
            media_id="media-thumbnail",
            _external=True,
            _scheme="https",
        )


class AAPSearchIngestServiceTestCase(TestCase):
    async def test_fetch_async_awaits_the_backend_raw_fetch(self):
        backend = Mock(
            find_one_raw_async=AsyncMock(return_value={"guid": "asset-3"})
        )
        service = AAPSearchIngestServiceAsync(
            datasource=None, backend=backend, source="aapmm"
        )

        result = await service.fetch_async("asset-3")

        self.assertEqual(result, {"guid": "asset-3"})
        backend.find_one_raw_async.assert_awaited_once_with("asset-3", "asset-3")
