# -*- coding: utf-8; -*-
#
# This file is part of Superdesk.
#
# Copyright 2013, 2014, 2015 Sourcefabric z.u. and contributors.
#
# For the full copyright and license information, please see the
# AUTHORS and LICENSE files distributed with this source code, or
# at https://www.sourcefabric.org/superdesk/license

import logging
import json
import base64
import hmac
from datetime import datetime
from hashlib import sha256
import aiohttp
from superdesk.core import get_current_app
from superdesk.core.web import AsyncHttpClientSessionMixin
from superdesk.publish.publish_service import PublishService
from superdesk.publish import register_transmitter
from superdesk.errors import PublishHTTPPushError, PublishHTTPPushServerError, PublishHTTPPushClientError
from superdesk import get_resource_service
from superdesk.resource_fields import ID_FIELD
from superdesk.metadata.item import ITEM_STATE, CONTENT_STATE


errors = [PublishHTTPPushError.httpPushError().get_error_description()]
logger = logging.getLogger(__name__)


class HTTPAppleNewsPush(AsyncHttpClientSessionMixin, PublishService):
    headers = {"Accept": "application/json"}
    date_format = '%Y-%m-%dT%H:%M:%S+00:00'

    async def _transmit(self, queue_item, subscriber):
        """
        @see: PublishService._transmit
        """
        await self._push_item(queue_item)

    def _get_headers(self, data, destination, current_headers):
        """Get headers"""
        api_secret = self._get_api_secret(destination)
        api_key = self._get_api_key(destination)
        key = base64.b64decode(api_secret)
        hashed_value = hmac.new(key, data.get('request'), sha256)
        signature = base64.b64encode(hashed_value.digest()).decode()
        headers = {
            'authorization': 'HHMAC; key=%s; signature=%s; date=%s' % (api_key, signature, data.get('current_date'))
        }
        headers.update(current_headers)
        return headers

    async def _get_item(self, queue_item):
        return await get_resource_service('published').find_one_async(
            req=None,
            item_id=queue_item.get('item_id'),
            _current_version=queue_item.get('item_version')
        )

    async def _get_original_guid(self, item):
        """
        Chase up the rewrite list until we get to the orignal in either the archive or legal archive (if the item has
        expired from production
        :param item:
        :return:
        """
        guid = item.get('rewrite_of', item.get('guid', item.get('item_id', None)))
        for _i in range(item.get('rewrite_sequence', 1)):
            prev = await get_resource_service('archive').find_one_async(req=None, _id=guid)
            if not prev:
                prev = await get_resource_service('legal_archive').find_one_async(req=None, _id=guid)
            if not prev or not prev.get('rewrite_of'):
                break
            guid = prev['rewrite_of']
        return guid

    async def _push_item(self, queue_item):
        data = json.loads(queue_item['formatted_item'])
        associations = data.pop('associations', None)
        destination = queue_item.get('destination', {})
        item = await self._get_item(queue_item)
        if not item:
            raise Exception('Could not find the item to publish.')

        resource_url = self._get_resource_url(destination)
        channel = self._get_channel(destination)
        current_date = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
        method = 'POST' if item.get(ITEM_STATE) not in {CONTENT_STATE.RECALLED, CONTENT_STATE.KILLED} else 'DELETE'

        original_id = await self._get_original_guid(item)
        service = get_resource_service('subscriber_transmit_references')
        subscriber_reference = await service.get_subscriber_reference_async(
            original_id,
            queue_item.get('subscriber_id')
        )
        metadata = {}

        if not subscriber_reference:
            url = '{}/channels/{}/articles'.format(resource_url, channel)
        else:
            url = '{}/articles/{}'.format(resource_url, subscriber_reference.get('reference_id'))

        # generate body and content type for request
        content_type = 'application/json'
        body = b''
        if item.get(ITEM_STATE) not in {CONTENT_STATE.RECALLED, CONTENT_STATE.KILLED}:
            parts = []
            if subscriber_reference:
                # if the item is already published then we need revision
                metadata['data'] = {
                    'revision': subscriber_reference.get('extra').get('data').get('revision'),
                }
                metadata_payload = json.dumps(metadata)
                parts = [self._part('metadata', metadata_payload, len(metadata_payload), 'application/json')]

            payload = json.dumps(data)
            parts.append(self._part('article.json', payload, len(payload), 'application/json'))

            for association, details in (associations or {}).items():
                binary = await self._get_media(association, self._get_header_image_rendition(destination), item)
                if binary:
                    parts.append(self._part(
                        association,
                        await binary.read(),
                        binary.length,
                        details.get('mimetype', 'image/jpeg')
                    ))

            multipart = aiohttp.MultipartWriter('form-data')
            for name, part_data, length, part_content_type in parts:
                multipart.append(
                    part_data,
                    headers={
                        'Content-Disposition': 'form-data; filename="%s"; size=%d' % (name, length),
                        'Content-Type': part_content_type,
                    }
                )
            body = await multipart.as_bytes()
            content_type = multipart.headers['Content-Type']
            canonical_request = self._get_canonical_request(method, url, current_date, content_type, body)
        else:
            canonical_request = self._get_canonical_request(method, url, current_date)

        headers = self._get_headers(
            {'request': canonical_request, 'current_date': current_date},
            destination,
            self.headers
        )

        response_status = None
        response_text = None
        try:
            session = await self.http_session()
            request_options = {'headers': headers}
            if item.get(ITEM_STATE) not in {CONTENT_STATE.RECALLED, CONTENT_STATE.KILLED}:
                headers['Content-Type'] = content_type
                request_options['data'] = body

            async with session.request(method, url, **request_options) as response:
                response_status = response.status
                response_text = await response.text()
                response.raise_for_status()

            if item.get(ITEM_STATE) not in {CONTENT_STATE.RECALLED, CONTENT_STATE.KILLED}:
                apple_article = json.loads(response_text)
                await service.insert_update_reference_async(
                    original_id,
                    queue_item.get('subscriber_id'),
                    apple_article,
                    apple_article.get('data').get('id')
                )

            logging.info('Apple News: Successfully transmitted {}.'.format(item.get('item_id')))
        except Exception as ex:
            logger.exception(ex)
            if response_status is not None:
                message = 'Error pushing item to apple news %s: %s' % (response_status, response_text)
            else:
                message = 'Failed to publish item to apple news. Queue Id: {}'.format(queue_item.get(ID_FIELD))
            self._raise_publish_error(response_status or 0, Exception(message), destination)

    def _part(self, name, data, length, content_type):
        return name, data, length, content_type

    async def _get_media(self, name, rendition_name, item):
        featuremedia = (item.get('associations') or {}).get(name)
        if not featuremedia:
            return None

        rendition = (featuremedia.get('renditions') or {}).get(rendition_name)
        if rendition:
            return await get_current_app().media.get_async(
                rendition.get('media'),
                resource=rendition.get('resource', 'upload')
            )
        return None

    def _get_resource_url(self, destination):
        """Get the resource url"""
        return destination.get('config', {}).get('resource_url')

    def _get_canonical_request(self, method, url, date, content_type='', body=b''):
        """Get the canonical request"""
        return method.encode() + url.encode() + date.encode() + content_type.encode() + body

    def _get_channel(self, destination):
        """Get the channel"""
        return destination.get('config', {}).get('channel')

    def _get_api_key(self, destination):
        """Get the api key"""
        return destination.get('config', {}).get('api_key')

    def _get_api_secret(self, destination):
        """Get the api secret"""
        return destination.get('config', {}).get('api_secret')

    def _get_header_image_rendition(self, destination):
        return destination.get('config', {}).get('header_image_rendition') or '16-9'

    def _raise_publish_error(self, status_code, e, destination=None):
        if status_code >= 400 and status_code < 500:
            raise PublishHTTPPushClientError.httpPushError(e, destination)
        elif status_code >= 500 and status_code < 600:
            raise PublishHTTPPushServerError.httpPushError(e, destination)
        else:
            raise PublishHTTPPushError.httpPushError(e, destination)


register_transmitter('http_push_apple_news', HTTPAppleNewsPush(), errors)
