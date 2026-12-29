# -*- coding: utf-8; -*-
#
# This file is part of Superdesk.
#
# Copyright 2013, 2014, 2015, 2016, 2017 Sourcefabric z.u. and contributors.
#
# For the full copyright and license information, please see the
# AUTHORS and LICENSE files distributed with this source code, or
# at https://www.sourcefabric.org/superdesk/license
import json
import logging
import click
from datetime import timedelta, datetime

import superdesk
from superdesk.utc import utcnow, get_date
from eve.utils import ParsedRequest
from superdesk.resource_fields import ID_FIELD, VERSION
from superdesk.publish.transmitters.http_push import HTTPPushService
from superdesk.publish import registered_transmitter_file_providers
from superdesk.publish.formatters import NINJSFormatter
from superdesk.utils import json_serialize_datetime_objectId
from superdesk.commands import cli
from superdesk.core import get_current_app

logger = logging.getLogger(__name__)


class NewsroomExportFormatter(NINJSFormatter):
    def __init__(self):
        self.format_type = 'Newsroom Export'
        self.can_export = False
        self.can_preview = False

    def format(self, article, subscriber, codes=None):
        try:
            ninjs = self._transform_to_ninjs(article, subscriber)
            return json.dumps(ninjs, default=json_serialize_datetime_objectId)
        except Exception:
            logger.exception('Failed to format the item {}.'.format(article.get(ID_FIELD)))


class NewsroomHTTPPush(HTTPPushService):
    async def transmit(self, queue_item):
        try:
            await self._transmit(queue_item, None)
            logger.info('Successfully transmitted item {}'.format(queue_item.get('item_id')))
        except Exception:
            logger.exception("Failed to transmit the item {}.".format(queue_item.get('item_id')))

    async def _copy_published_media_files(self, item, destination):
        assets_url = self._get_assets_url(destination)
        if not (isinstance(assets_url, str) and assets_url.strip()):
            return

        media = {}
        for get_files in registered_transmitter_file_providers:
            media.update(get_files(self.NAME, item))

        app = get_current_app()
        for media_id, rendition in media.items():
            if not await self._media_exists(media_id, destination):
                binary = await app.media.get_async(media_id, resource=rendition.get("resource", "upload"))
                await self._transmit_media(binary, destination, exists=False)


@cli.command("content:export_to_newsroom")
@click.option("--url", "-b", "url", required=True)
@click.option("--start_date", "-s", "start_date", required=False)
@click.option("--end_date", "-e", "end_date", required=False)
@click.option("--page_size", "-p", "page_size", required=False)
async def cli_export_to_newsroom(url, start_date=None, end_date=None, page_size=None):
    await ExportToNewsroom().run(url, start_date, end_date, page_size)


class ExportToNewsroom:

    default_page_size = 500
    default_start_date = utcnow() - timedelta(days=180)
    default_end_date = utcnow()

    async def run(self, url, start_date=None, end_date=None, page_size=None):
        try:
            if start_date:
                self.default_start_date = get_date(start_date)
                self.default_end_date = get_date(end_date)

            if page_size:
                self.default_page_size = int(page_size)

            await self.export(url)
        except Exception:
            logger.exception('Failed to run the command.')

    async def export(self, url):
        try:
            transmitter = NewsroomHTTPPush()
            async for items in self._get_archived_data():
                for item in items:
                    logger.info('Format item:{} start time: {}'.format(item.get('item_id'), datetime.now()))
                    queue_item = self._format_item(item, url)
                    logger.info('Format item:{} end time: {}'.format(item.get('item_id'), datetime.now()))
                    logger.info('Transmit item:{} start time: {}'.format(item.get('item_id'), datetime.now()))
                    await transmitter.transmit(queue_item)
                    logger.info('Transmit item:{} end time: {}'.format(item.get('item_id'), datetime.now()))
        except Exception:
            logger.exception('Failed to export data.')

    async def _get_archived_data(self):
        req = self._get_request(self.default_start_date, self.default_end_date)
        service = superdesk.get_resource_service('search')
        cursor = await service.get_async(req=req, lookup=None)
        count = await cursor.count()
        no_of_pages = 0
        version_created = None
        if count:
            no_of_pages = len(range(0, count, self.default_page_size))
            first_items = await cursor.to_list(length=1)
            if first_items:
                version_created = first_items[0]['versioncreated']
            else:
                no_of_pages = 0

        for page in range(0, no_of_pages):
            logger.info('Fetching archived and published items '
                        'for page number: {} of {}. version_created: {}'. format((page + 1),
                                                                                 no_of_pages,
                                                                                 version_created))
            req = self._get_request(version_created, self.default_end_date if no_of_pages - 1 == page else None)
            cursor = await service.get_async(req=req, lookup=None)
            items = await cursor.to_list()
            if len(items) > 0:
                version_created = items[len(items) - 1]['versioncreated']
            logger.info('Fetched No. of Items: {} for page: {} of {} '
                        'For export to newsroom.'.format(len(items), (page + 1), no_of_pages))
            yield items

    def _format_item(self, item, url):
        queue_item = {
            'formatted_item': NewsroomExportFormatter().format(item, None),
            'item_id': item.get('item_id'),
            'item_version': item.get(VERSION),
            'destination': {
                'name': 'Newsroom Export',
                'format': 'ninjs',
                'config': {
                    'resource_url': '{}/push'.format(url),
                    'assets_url': '{}/push_binary'.format(url)
                },
                'delivery_type': 'http_push'
            },
        }
        return queue_item

    def _get_request(self, start_date, end_date=None):
        logger.info('Requesting data from start date: {} ------ end date: {}'.format(start_date, end_date))
        date_range = {
            'gte': start_date.strftime('%Y-%m-%dT%H:%M:%S%z')
        }

        if end_date:
            date_range['lt'] = end_date.strftime('%Y-%m-%dT%H:%M:%S%z')

        query = {
            'query': {
                'filtered': {
                    'query': {
                        'bool': {
                            'must': [
                                {'range': {'expiry': {'lt': self.default_end_date.strftime('%Y-%m-%dT%H:%M:%S%z')}}},
                                {'range': {'versioncreated': date_range}},
                                {'term': {'type': 'text'}}
                            ],
                            'must_not': [
                                {
                                    'terms': {
                                        'task.desk': [
                                            '5785c6f7a5398f12510ea67f',
                                            '5779f0fea5398f03377794ed',
                                            '578d6f8ea5398f06614bee1a',
                                            '576b617ca5398f65d22aad91',
                                            '576ccf97a5398f65cfa55f2e',
                                            '576cd04cca6a93509529796d'
                                        ]
                                    }
                                },
                                {
                                    'and': [
                                        {'type': {'value': 'published'}},
                                        {'term': {'task.desk': '5728402eca6a9348ef1189e9'}}
                                    ]
                                }
                            ]
                        }
                    }
                }
            },
            'from': 0,
            'size': self.default_page_size,
            'sort': [{'versioncreated': 'asc'}]
        }

        req = ParsedRequest()
        req.args = {'source': json.dumps(query), 'repo': 'archived,published'}
        return req
