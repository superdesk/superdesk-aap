# -*- coding: utf-8; -*-
#
# This file is part of Superdesk.
#
# Copyright 2013, 2014 Sourcefabric z.u. and contributors.
#
# For the full copyright and license information, please see the
# AUTHORS and LICENSE files distributed with this source code, or
# at https://www.sourcefabric.org/superdesk/license
import json
import superdesk
from copy import deepcopy
from eve.utils import ParsedRequest

from superdesk.core import get_config
from superdesk.publish.formatters import Formatter
from .aap_formatter_common import map_priority
from superdesk.errors import FormatterError
from superdesk.metadata.item import ITEM_TYPE, CONTENT_TYPE, CONTENT_STATE, ITEM_STATE
from superdesk.text_utils import get_text
from .unicodetoascii import to_ascii
from superdesk.publish_async.utils.subscribers import generate_sequence_number


class AAPSMSFormatter(Formatter):
    name = "AAP SMS"

    type = "AAP SMS"

    async def format(self, article, subscriber, codes=None):
        """
        Constructs a dictionary that represents the parameters passed to the SMS InsertAlerts stored procedure
        :return: returns the sequence number of the subscriber and the constructed parameter dictionary
        """
        try:
            formatted_article = deepcopy(article)
            if await self._already_published(article):
                return []
            pub_seq_num = await generate_sequence_number(subscriber)
            sms_message = article.get("sms_message", article.get("abstract", ""))

            # category = 1 is used to indicate a test message
            category = (
                "1"
                if get_config(bool, "TEST_SMS_OUTPUT", True) is True
                else article.get("anpa_category", [{}])[0].get("qcode").upper()
            )

            odbc_item = {
                "Sequence": pub_seq_num,
                "Category": category,
                "Headline": to_ascii(get_text(sms_message, content="html")).replace("'", "''"),
                "Priority": map_priority(article.get("priority")),
            }

            body = self.append_body_footer(formatted_article)

            if article[ITEM_TYPE] == CONTENT_TYPE.TEXT:
                body = get_text(body, content="html")

            odbc_item["StoryText"] = to_ascii(body).replace("'", "''")  # @article_text
            odbc_item["ident"] = "0"

            return [(pub_seq_num, json.dumps(odbc_item))]
        except Exception as ex:
            raise FormatterError.AAPSMSFormatterError(ex, subscriber)

    def can_format(self, format_type, article):
        return (
            format_type == "AAP SMS"
            and article[ITEM_TYPE] == CONTENT_TYPE.TEXT
            and article.get(ITEM_STATE, "") not in {CONTENT_STATE.KILLED, CONTENT_STATE.RECALLED}
            and article.get("flags", {}).get("marked_for_sms", False)
        )

    async def _already_published(self, article):
        # need to check that a story with the same sms_message has not been published to SMS before
        query = {
            "query": {
                "filtered": {
                    "filter": {
                        "and": [
                            {"term": {"state": CONTENT_STATE.PUBLISHED}},
                            {"term": {"sms_message": article.get("sms_message", article.get("abstract", ""))}},
                            {"term": {"flags.marked_for_sms": True}},
                            {"not": {"term": {"queue_state": "in_progress"}}},
                        ]
                    }
                }
            }
        }
        req = ParsedRequest()
        req.args = {"source": json.dumps(query)}
        published = await superdesk.get_resource_service("published").get_async(req=req, lookup=None)
        return bool(published and await published.count())
