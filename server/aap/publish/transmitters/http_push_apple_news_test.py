# -*- coding: utf-8; -*-
#
# This file is part of Superdesk.
#
# Copyright 2013, 2014, 2015 Sourcefabric z.u. and contributors.
#
# For the full copyright and license information, please see the
# AUTHORS and LICENSE files distributed with this source code, or
# at https://www.sourcefabric.org/superdesk/license

import base64
import hmac
import json
from datetime import datetime
from hashlib import sha256
from unittest.mock import AsyncMock, Mock, patch

import aiohttp
from aioresponses import aioresponses
from superdesk.errors import PublishHTTPPushClientError, PublishHTTPPushError, PublishHTTPPushServerError
from superdesk.tests import TestCase
from yarl import URL

from . import http_push_apple_news as transmitter_module
from .http_push_apple_news import HTTPAppleNewsPush


class HttpAppleNewsPushTestCase(TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.http_push = HTTPAppleNewsPush()

    def get_queue_item(self):
        return {
            'destination': {
                'delivery_type': 'http_push_apple_news',
                'config': {
                    'api_secret': 'apisecret123apisecret123apisecret123',
                    'file_extension': 'json',
                    'api_key': 'apikey1234',
                    'header_image_rendition': '16-9',
                    'resource_url': 'https://news-api.apple.com',
                    'channel': 'channel1234'
                },
                'format': 'AAP Apple News',
                'name': 'Apple News'
            },
            'item_version': 5,
            'item_id': '1',
            'formatted_item': '{"test": "1"}',
            'subscriber_id': 'foo bar'
        }

    def get_services(self, item, subscriber_reference=None, archive_results=None, legal_archive_results=None):
        published_service = Mock()
        published_service.find_one_async = AsyncMock(return_value=item)

        archive_service = Mock()
        archive_service.find_one_async = AsyncMock(
            side_effect=archive_results if archive_results is not None else [None]
        )

        legal_archive_service = Mock()
        legal_archive_service.find_one_async = AsyncMock(
            side_effect=legal_archive_results if legal_archive_results is not None else [None]
        )

        reference_service = Mock()
        reference_service.get_subscriber_reference_async = AsyncMock(return_value=subscriber_reference)
        reference_service.insert_update_reference_async = AsyncMock()

        return {
            'published': published_service,
            'archive': archive_service,
            'legal_archive': legal_archive_service,
            'subscriber_transmit_references': reference_service,
        }

    def get_request(self, mocked_http, method, url):
        return mocked_http.requests[(method, URL(url))][0].kwargs

    def test_get_headers(self):
        queue_item = self.get_queue_item()
        destination = queue_item.get('destination', {})
        current_date = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
        resource_url = self.http_push._get_resource_url(destination)
        channel = self.http_push._get_channel(destination)
        url = '{}/channels/{}/articles'.format(resource_url, channel)
        canonical_request = self.http_push._get_canonical_request('POST', url, current_date)

        headers = self.http_push._get_headers(
            {'request': canonical_request, 'current_date': current_date},
            destination,
            {'accept': 'application/json'}
        )
        self.assertEqual(url, 'https://news-api.apple.com/channels/channel1234/articles')
        self.assertEqual(channel, 'channel1234')
        self.assertEqual(headers.get('accept'), 'application/json')

        api_secret = self.http_push._get_api_secret(destination)
        api_key = self.http_push._get_api_key(destination)
        key = base64.b64decode(api_secret)
        hashed_value = hmac.new(key, canonical_request, sha256)
        signature = base64.b64encode(hashed_value.digest()).decode()
        self.assertIn('HHMAC;', headers.get('authorization'))
        self.assertIn(signature, headers.get('authorization'))
        self.assertIn(api_key, headers.get('authorization'))
        self.assertIn(current_date, headers.get('authorization'))

    async def test_transmit_new_item(self):
        queue_item = self.get_queue_item()
        services = self.get_services({'item_id': '1', 'state': 'published'})
        url = 'https://news-api.apple.com/channels/channel1234/articles'

        with patch.object(transmitter_module, 'get_resource_service', side_effect=services.__getitem__), \
                aioresponses() as mocked_http:
            mocked_http.post(url, status=200, payload={'data': {'id': 'foo'}})
            await self.http_push._push_item(queue_item)

        request = self.get_request(mocked_http, 'POST', url)
        self.assertIn('multipart/form-data', request['headers']['Content-Type'])
        self.assertEqual(request['headers']['Accept'], 'application/json')
        self.assertIn(b'filename="article.json"; size=', request['data'])
        self.assertIn(b'"test": "1"', request['data'])
        services['published'].find_one_async.assert_awaited_once_with(
            req=None, item_id='1', _current_version=5
        )
        services['archive'].find_one_async.assert_awaited_once_with(req=None, _id='1')
        services['legal_archive'].find_one_async.assert_awaited_once_with(req=None, _id='1')
        services['subscriber_transmit_references'].get_subscriber_reference_async.assert_awaited_once_with(
            '1', 'foo bar'
        )
        services['subscriber_transmit_references'].insert_update_reference_async.assert_awaited_once_with(
            '1', 'foo bar', {'data': {'id': 'foo'}}, 'foo'
        )

    async def test_transmit_existing_item_includes_revision(self):
        queue_item = self.get_queue_item()
        subscriber_reference = {
            'item_id': '1',
            'subscriber_id': 'foo bar',
            'reference_id': 'foo',
            'extra': {'data': {'revision': 'test'}}
        }
        services = self.get_services({'item_id': '1', 'state': 'published'}, subscriber_reference)
        url = 'https://news-api.apple.com/articles/foo'

        with patch.object(transmitter_module, 'get_resource_service', side_effect=services.__getitem__), \
                aioresponses() as mocked_http:
            mocked_http.post(url, status=200, payload={'data': {'id': 'foo'}})
            await self.http_push._push_item(queue_item)

        request = self.get_request(mocked_http, 'POST', url)
        self.assertIn(b'filename="metadata"; size=', request['data'])
        self.assertIn(b'"revision": "test"', request['data'])
        self.assertIn(b'filename="article.json"; size=', request['data'])
        services['subscriber_transmit_references'].get_subscriber_reference_async.assert_awaited_once_with(
            '1', 'foo bar'
        )

    async def test_transmit_media_uses_async_media_and_preserves_multipart_part(self):
        queue_item = self.get_queue_item()
        queue_item['formatted_item'] = json.dumps({
            'test': '1',
            'associations': {'hero': {'mimetype': 'image/png'}}
        })
        item = {
            'item_id': '1',
            'state': 'published',
            'associations': {
                'hero': {
                    'renditions': {
                        '16-9': {'media': 'media-1', 'resource': 'upload'}
                    }
                }
            }
        }
        services = self.get_services(item)
        binary = Mock(length=len(b'image-data'))
        binary.read = AsyncMock(return_value=b'image-data')
        app = Mock()
        app.media.get_async = AsyncMock(return_value=binary)
        url = 'https://news-api.apple.com/channels/channel1234/articles'

        with patch.object(transmitter_module, 'get_resource_service', side_effect=services.__getitem__), \
                patch.object(transmitter_module, 'get_current_app', return_value=app), \
                aioresponses() as mocked_http:
            mocked_http.post(url, status=200, payload={'data': {'id': 'foo'}})
            await self.http_push._push_item(queue_item)

        request = self.get_request(mocked_http, 'POST', url)
        self.assertIn(b'filename="hero"; size=10', request['data'])
        self.assertIn(b'Content-Type: image/png', request['data'])
        self.assertIn(b'image-data', request['data'])
        app.media.get_async.assert_awaited_once_with('media-1', resource='upload')
        binary.read.assert_awaited_once_with()

    async def test_transmit_delete_item(self):
        queue_item = self.get_queue_item()
        queue_item['destination']['config']['channel'] = 'channel1234'
        subscriber_reference = {
            'item_id': '1',
            'subscriber_id': 'foo bar',
            'reference_id': 'foo',
            'extra': {'data': {'revision': 'test'}}
        }
        services = self.get_services({'item_id': '1', 'state': 'killed'}, subscriber_reference)
        url = 'https://news-api.apple.com/articles/foo'

        with patch.object(transmitter_module, 'get_resource_service', side_effect=services.__getitem__), \
                aioresponses() as mocked_http:
            mocked_http.delete(url, status=204)
            await self.http_push._push_item(queue_item)

        request = self.get_request(mocked_http, 'DELETE', url)
        self.assertEqual(request['headers']['Accept'], 'application/json')
        self.assertNotIn('Content-Type', request['headers'])
        services['subscriber_transmit_references'].insert_update_reference_async.assert_not_awaited()

    async def test_transmit_uses_legal_archive_for_rewrite_lookup(self):
        queue_item = self.get_queue_item()
        item = {
            'item_id': '1',
            'state': 'published',
            'rewrite_of': 'rewrite-1',
            'rewrite_sequence': 1
        }
        services = self.get_services(item, legal_archive_results=[{'rewrite_of': 'original'}])
        url = 'https://news-api.apple.com/channels/channel1234/articles'

        with patch.object(transmitter_module, 'get_resource_service', side_effect=services.__getitem__), \
                aioresponses() as mocked_http:
            mocked_http.post(url, status=200, payload={'data': {'id': 'foo'}})
            await self.http_push._push_item(queue_item)

        services['archive'].find_one_async.assert_awaited_once_with(req=None, _id='rewrite-1')
        services['legal_archive'].find_one_async.assert_awaited_once_with(req=None, _id='rewrite-1')
        services['subscriber_transmit_references'].get_subscriber_reference_async.assert_awaited_once_with(
            'original', 'foo bar'
        )

    async def test_transmit_fail_with_client_error(self):
        queue_item = self.get_queue_item()
        services = self.get_services({'item_id': '1', 'state': 'published'})
        url = 'https://news-api.apple.com/channels/channel1234/articles'

        with patch.object(transmitter_module, 'get_resource_service', side_effect=services.__getitem__), \
                aioresponses() as mocked_http:
            mocked_http.post(url, status=400, body='Failed to process request', content_type='text/plain')
            with self.assertRaises(PublishHTTPPushClientError) as context:
                await self.http_push._push_item(queue_item)

        self.assertIn('HTTP push publish client error', str(context.exception))
        self.assertIn('Failed to process request', str(context.exception.system_exception))
        self.assertEqual(context.exception.status_code, 400)

    async def test_transmit_fail_with_server_error(self):
        queue_item = self.get_queue_item()
        services = self.get_services({'item_id': '1', 'state': 'published'})
        url = 'https://news-api.apple.com/channels/channel1234/articles'

        with patch.object(transmitter_module, 'get_resource_service', side_effect=services.__getitem__), \
                aioresponses() as mocked_http:
            mocked_http.post(url, status=503, body='Service unavailable', content_type='text/plain')
            with self.assertRaises(PublishHTTPPushServerError) as context:
                await self.http_push._push_item(queue_item)

        self.assertIn('503', str(context.exception.system_exception))
        self.assertIn('Service unavailable', str(context.exception.system_exception))

    async def test_transmit_fail_with_network_error(self):
        queue_item = self.get_queue_item()
        services = self.get_services({'item_id': '1', 'state': 'published'})
        url = 'https://news-api.apple.com/channels/channel1234/articles'

        with patch.object(transmitter_module, 'get_resource_service', side_effect=services.__getitem__), \
                aioresponses() as mocked_http:
            mocked_http.post(url, exception=aiohttp.ClientConnectionError('offline'))
            with self.assertRaises(PublishHTTPPushError) as context:
                await self.http_push._push_item(queue_item)

        self.assertIs(type(context.exception), PublishHTTPPushError)
        self.assertIn('Queue Id', str(context.exception.system_exception))

    async def test_transmit_missing_item_does_not_send_request(self):
        queue_item = self.get_queue_item()
        services = self.get_services(None)

        with patch.object(transmitter_module, 'get_resource_service', side_effect=services.__getitem__):
            with self.assertRaisesRegex(Exception, 'Could not find the item to publish'):
                await self.http_push._push_item(queue_item)

    async def test_async_transmit_entry_point_awaits_push(self):
        queue_item = self.get_queue_item()
        self.http_push._push_item = AsyncMock()

        await self.http_push._transmit(queue_item, None)

        self.http_push._push_item.assert_awaited_once_with(queue_item)
