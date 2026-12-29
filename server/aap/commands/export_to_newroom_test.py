import json
from datetime import datetime, timezone
from unittest import mock

import aiohttp
from aioresponses import aioresponses

from superdesk.commands import cli
from superdesk.tests import TestCase

from . import export_to_newroom as export_module
from .export_to_newroom import ExportToNewsroom, NewsroomHTTPPush


class AsyncCursor:
    def __init__(self, documents, count=None):
        self.documents = documents
        self.document_count = len(documents) if count is None else count

    async def count(self):
        return self.document_count

    async def to_list(self, length=None):
        if length is None:
            return self.documents
        return self.documents[:length]


class ExportToNewsroomTest(TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()

    async def test_get_archived_data_uses_async_pages(self):
        versions = [
            datetime(2024, 1, 1, tzinfo=timezone.utc),
            datetime(2024, 1, 2, tzinfo=timezone.utc),
        ]
        service = mock.Mock()
        service.get_async = mock.AsyncMock(
            side_effect=[
                AsyncCursor([{"versioncreated": versions[0]}], count=2),
                AsyncCursor([{"item_id": "first", "versioncreated": versions[0]}]),
                AsyncCursor([{"item_id": "second", "versioncreated": versions[1]}]),
            ]
        )
        exporter = ExportToNewsroom()
        exporter.default_page_size = 1

        with mock.patch.object(export_module.superdesk, "get_resource_service", return_value=service):
            pages = [page async for page in exporter._get_archived_data()]

        self.assertEqual([[item["item_id"] for item in page] for page in pages], [["first"], ["second"]])
        self.assertEqual(service.get_async.await_count, 3)
        self.assertEqual(service.get_async.await_args.kwargs["lookup"], None)

    async def test_get_archived_data_handles_empty_cursor_with_positive_count(self):
        service = mock.Mock()
        service.get_async = mock.AsyncMock(return_value=AsyncCursor([], count=1))

        with mock.patch.object(export_module.superdesk, "get_resource_service", return_value=service):
            pages = [page async for page in ExportToNewsroom()._get_archived_data()]

        self.assertEqual(pages, [])
        service.get_async.assert_awaited_once()

    async def test_media_copy_uses_async_media_api(self):
        binary = object()
        app = mock.Mock()
        app.media.get_async = mock.AsyncMock(return_value=binary)
        transmitter = NewsroomHTTPPush()
        transmitter._media_exists = mock.AsyncMock(return_value=False)
        transmitter._transmit_media = mock.AsyncMock()
        destination = {"config": {"assets_url": "https://newsroom.example/push_binary"}}

        with mock.patch.object(
            export_module,
            "registered_transmitter_file_providers",
            [mock.Mock(return_value={"media-1": {"resource": "upload"}})],
        ), mock.patch.object(export_module, "get_current_app", return_value=app):
            await transmitter._copy_published_media_files({"item_id": "item-1"}, destination)

        app.media.get_async.assert_awaited_once_with("media-1", resource="upload")
        transmitter._transmit_media.assert_awaited_once_with(binary, destination, exists=False)

    async def test_transmit_posts_item_with_aiohttp(self):
        resource_url = "http://newsroom.example/push"
        queue_item = {
            "formatted_item": json.dumps({"guid": "item-1"}),
            "destination": {"config": {"resource_url": resource_url}},
        }
        transmitter = NewsroomHTTPPush()

        async with aiohttp.ClientSession() as session:
            transmitter.http_session = mock.AsyncMock(return_value=session)
            with aioresponses() as mocked_http:
                mocked_http.post(resource_url, status=201)
                await transmitter._transmit(queue_item, None)

        self.assertTrue(any(method == "POST" and str(url) == resource_url for method, url in mocked_http.requests))

    def test_click_command_preserves_options_and_aliases(self):
        command = cli.commands["content:export_to_newsroom"]
        options = {parameter.name: parameter for parameter in command.params}

        self.assertEqual(options["url"].opts, ["--url", "-b"])
        self.assertTrue(options["url"].required)
        self.assertEqual(options["start_date"].opts, ["--start_date", "-s"])
        self.assertEqual(options["end_date"].opts, ["--end_date", "-e"])
        self.assertEqual(options["page_size"].opts, ["--page_size", "-p"])
