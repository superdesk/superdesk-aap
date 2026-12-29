# -*- coding: utf-8; -*-
#
# This file is part of Superdesk.
#
# Copyright 2013, 2014, 2015 Sourcefabric z.u. and contributors.
#
# For the full copyright and license information, please see the
# AUTHORS and LICENSE files distributed with this source code, or
# at https://www.sourcefabric.org/superdesk/license

import json
from unittest.mock import AsyncMock, patch

import superdesk
from superdesk.tests import TestCase
from apps.publish import init_app
from .aap_ninjs_formatter import AAPNINJSFormatter


TEST_SUBSCRIBER = {
    "_id": "65f000000000000000000001",
    "name": "Test Subscriber",
    "subscriber_type": "wire",
    "email": "test@sourcefabric.org",
    "sequence_num_settings": {"min": 1, "max": 10},
}


@patch("aap.publish.formatters.aap_ninjs_formatter.generate_sequence_number", new_callable=AsyncMock, return_value=1)
class AAPNINJSFormatterTest(TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.formatter = AAPNINJSFormatter()
        init_app(self.app)
        self.maxDiff = None
        await superdesk.get_resource_service("vocabularies").create_async(
            [
                {
                    "_id": "locators",
                    "display_name": "Locators",
                    "type": "unmanageable",
                    "unique_field": "qcode",
                    "items": [
                        {
                            "is_active": True,
                            "name": "NSW",
                            "qcode": "NSW",
                            "state": "New South Wales",
                            "country": "Australia",
                            "world_region": "Oceania",
                            "group": "Australia",
                        },
                    ],
                }
            ]
        )

    async def test_aap_ninjs(self, _generate_sequence_number):
        article = {
            "guid": "20150723001158606583",
            "_current_version": 1,
            "type": "text",
            "family_id": "1234",
        }
        seq, doc = (await self.formatter.format(article, TEST_SUBSCRIBER))[0]
        formatted = json.loads(doc)
        self.assertEqual(formatted["original_item"], "1234")
