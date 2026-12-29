# -*- coding: utf-8; -*-
#
# This file is part of Superdesk.
#
# Copyright 2013, 2014 Sourcefabric z.u. and contributors.
#
# For the full copyright and license information, please see the
# AUTHORS and LICENSE files distributed with this source code, or
# at https://www.sourcefabric.org/superdesk/license

from superdesk.eve_async import AsyncBaseService
from superdesk.resource_fields import ID_FIELD


class SubscriberTransmitReferenceService(AsyncBaseService):
    async def get_subscriber_reference_async(self, item_id, subscriber_id):
        return await self.find_one_async(req=None, item_id=item_id, subscriber_id=subscriber_id)

    async def insert_update_reference_async(self, item_id, subscriber_id, extra, reference_id):
        reference = await self.find_one_async(req=None, reference_id=reference_id)
        if not reference:
            await self.post_async(
                [
                    {
                        'item_id': item_id,
                        'reference_id': reference_id,
                        'subscriber_id': subscriber_id,
                        'extra': extra
                    }
                ]
            )
        else:
            await self.patch_async(reference[ID_FIELD], {'extra': extra})
