# -*- coding: utf-8; -*-
#
# This file is part of Superdesk.
#
# Copyright 2013, 2014, 2015 Sourcefabric z.u. and contributors.
#
# For the full copyright and license information, please see the
# AUTHORS and LICENSE files distributed with this source code, or
# at https://www.sourcefabric.org/superdesk/license

from datetime import datetime

import io
import superdesk
from apps.publish import init_app
from superdesk.publish import SUBSCRIBER_TYPES
from superdesk.tests import TestCase

from .aap_formatter_common import map_priority
from .anpa_formatter import AAPAnpaFormatter


class ANPAFormatterTest(TestCase):
    subscribers = [
        {
            "_id": "65f000000000000000000001",
            "name": "notes",
            "subscriber_type": SUBSCRIBER_TYPES.WIRE,
            "email": "test@sourcefabric.org",
            "media_type": "media",
            "is_active": True,
            "sequence_num_settings": {"max": 10, "min": 1},
            "destinations": [
                {
                    "name": "ANPA",
                    "delivery_type": "email",
                    "format": "ANPA",
                    "config": {"recipients": "test@sourcefabric.org"},
                }
            ],
        }
    ]

    article = {
        "source": "AAP",
        "_updated": datetime.strptime("2015-10-13 23:45", "%Y-%m-%d %H:%M"),
        "anpa_category": [{"qcode": "a"}],
        "headline": "This is a test headline",
        "slugline": "slugline",
        "subject": [{"qcode": "02011001"}],
        "anpa_take_key": "take_key",
        "urgency": 5,
        "unique_id": "1",
        "body_html": "<p>The story body</p>",
        "type": "text",
        "word_count": "1",
        "priority": 1,
        "task": {"desk": 1},
        "body_footer": "<p>call helpline 999 if you are planning<br>to quit smoking</p>",
    }

    desks = [{"_id": 1, "name": "National"}, {"_id": 2, "name": "Sports"}, {"_id": 3, "name": "Finance"}]

    vocab = [
        {
            "_id": "categories",
            "items": [
                {"is_active": True, "name": "Overseas Sport", "qcode": "S", "subject": "15000000"},
                {"is_active": True, "name": "Finance", "qcode": "F", "subject": "04000000"},
                {"is_active": True, "name": "General News", "qcode": "A"},
                {"is_active": True, "name": "bogus", "qcode": "b"},
            ],
        }
    ]

    async def asyncSetUp(self):
        await super().asyncSetUp()
        init_app(self.app)
        await superdesk.get_resource_service("desks").create_async(self.desks)
        await superdesk.get_resource_service("vocabularies").create_async(self.vocab)

    async def testANPAFormatter(self):
        subscriber = dict(self.subscribers[0])

        f = AAPAnpaFormatter()
        resp = (await f.format(self.article.copy(), subscriber, ["axx"]))[0]
        seq = resp["published_seq_num"]
        item = resp["encoded_item"]

        self.assertGreater(int(seq), 0)

        lines = io.StringIO(item.decode())

        line = lines.readline()
        self.assertTrue("axx" in line[1:])

        line = lines.readline()
        self.assertEqual(line[:3], "")  # Skip the sequence

        line = lines.readline()
        self.assertEqual(line, "f a bc-slugline   10-14 0001\r\n")

        line = lines.readline()
        self.assertEqual(line.strip(), "This is a test headline")

        line = lines.readline()
        self.assertEqual(line.strip(), "slugline take_key")

        line = lines.readline()
        self.assertEqual(line.strip(), "The story body")

        line = lines.readline()
        self.assertEqual(line.strip(), "call helpline 999 if you are planning")

        line = lines.readline()
        self.assertEqual(line.strip(), "to quit smoking")

        lines.readline()
        line = lines.readline()
        self.assertEqual(line.strip(), "AAP")

    async def testANPAWithNoSelectorsFormatter(self):
        subscriber = dict(self.subscribers[0])
        subscriber["name"] = "not notes"

        f = AAPAnpaFormatter()
        resp = (await f.format(self.article.copy(), subscriber))[0]
        seq = resp["published_seq_num"]
        item = resp["encoded_item"]

        self.assertGreater(int(seq), 0)

        lines = io.StringIO(item.decode())

        line = lines.readline()
        self.assertEqual(line[:3], "")  # Skip the sequence

        line = lines.readline()
        self.assertEqual(line[0:20], "f a bc-slugline   ")  # skip the date

        line = lines.readline()
        self.assertEqual(line.strip(), "This is a test headline")

        line = lines.readline()
        self.assertEqual(line.strip(), "slugline take_key")

        line = lines.readline()
        self.assertEqual(line.strip(), "The story body")

        line = lines.readline()
        self.assertEqual(line.strip(), "call helpline 999 if you are planning")

        line = lines.readline()
        self.assertEqual(line.strip(), "to quit smoking")

        lines.readline()
        line = lines.readline()
        self.assertEqual(line.strip(), "AAP")

    async def testANPAWithBylineFormatter(self):
        subscriber = dict(self.subscribers[0])
        subscriber["name"] = "not notes"
        byline_article = dict(self.article.copy())
        byline_article["byline"] = "<p>Joe Blogs</p>"

        f = AAPAnpaFormatter()
        resp = (await f.format(byline_article, subscriber))[0]
        seq = resp["published_seq_num"]
        item = resp["encoded_item"]

        self.assertGreater(int(seq), 0)

        lines = io.StringIO(item.decode())

        line = lines.readline()
        self.assertEqual(line[:3], "")  # Skip the sequence

        line = lines.readline()
        self.assertEqual(line[0:20], "f a bc-slugline   ")  # skip the date

        line = lines.readline()
        self.assertEqual(line.strip(), "This is a test headline")

        line = lines.readline()
        self.assertEqual(line.strip(), "slugline take_key")

        line = lines.readline()
        self.assertEqual(line.strip(), "Joe Blogs")

        line = lines.readline()
        self.assertEqual(line.strip(), "The story body")

        line = lines.readline()
        self.assertEqual(line.strip(), "call helpline 999 if you are planning")

        line = lines.readline()
        self.assertEqual(line.strip(), "to quit smoking")

        lines.readline()
        line = lines.readline()
        self.assertEqual(line.strip(), "AAP")

    async def testServiceLevelFormatter(self):
        subscriber = dict(self.subscribers[0])
        subscriber["name"] = "not notes"
        service_level_article = dict(self.article.copy())
        service_level_article["genre"] = [{"qcode": "Results (sport)"}]
        service_level_article["anpa_category"] = [{"qcode": "S"}]
        f = AAPAnpaFormatter()
        resp = (await f.format(service_level_article, subscriber))[0]
        seq = resp["published_seq_num"]
        item = resp["encoded_item"]

        self.assertGreater(int(seq), 0)

        lines = io.StringIO(item.decode())

        line = lines.readline()
        self.assertEqual(line[:3], "")  # Skip the sequence

        line = lines.readline()
        self.assertEqual(line[0:20], "f s bc-slugline   ")  # skip the date

    async def testMultipleCategoryFormatter(self):
        subscriber = dict(self.subscribers[0])
        multi_article = dict(self.article.copy())
        multi_article.pop("anpa_category")
        multi_article["anpa_category"] = [{"qcode": "a"}, {"qcode": "b"}]
        f = AAPAnpaFormatter()
        docs = await f.format(multi_article, subscriber, ["Axy", "Bkl"])

        self.assertEqual(len(docs), 2)
        cat = "a"
        for doc in docs:
            item = doc["encoded_item"]
            lines = io.StringIO(item.decode())
            line = lines.readline()
            line = lines.readline()
            line = lines.readline()
            self.assertEqual(line[2:3], cat)  # skip the date
            cat = "b"

    async def test_process_headline_empty_sequence_short_headline(self):
        f = AAPAnpaFormatter()
        article = {"headline": "1234567890" * 5}
        anpa = []
        f._process_headline(anpa, article, b"a")
        self.assertEqual(anpa[0], b"12345678901234567890123456789012345678901234567890")

    async def test_headline_with_markup(self):
        f = AAPAnpaFormatter()
        article = {"headline": "<p>headline</p>"}
        anpa = []
        f._process_headline(anpa, article, b"a")
        self.assertEqual(anpa[0], b"headline")

    async def test_process_headline_empty_sequence_long_headline(self):
        f = AAPAnpaFormatter()
        article = {"headline": "1234567890" * 7}
        anpa = []
        f._process_headline(anpa, article, b"a")
        self.assertEqual(anpa[0], b"1234567890123456789012345678901234567890123456789012345678901234")

    async def test_process_headline_with_sequence_short_headline(self):
        f = AAPAnpaFormatter()
        article = {"headline": "1234567890=7", "sequence": 7}
        anpa = []
        f._process_headline(anpa, article, b"a")
        self.assertEqual(anpa[0], b"1234567890=7")

    async def test_process_headline_with_sequence_long_headline(self):
        f = AAPAnpaFormatter()
        article1 = {"headline": "1234567890" * 7 + "=7", "sequence": 7}
        anpa = []
        f._process_headline(anpa, article1, b"a")
        self.assertEqual(anpa[0], b"12345678901234567890123456789012345678901234567890123456789012=7")
        article2 = {"headline": "1234567890" * 7 + "=7", "sequence": 17}
        anpa = []
        f._process_headline(anpa, article2, b"a")
        self.assertEqual(anpa[0], b"1234567890123456789012345678901234567890123456789012345678901=17")

    async def test_process_headline_locator_inject(self):
        f = AAPAnpaFormatter()
        article3 = {"headline": "1234567890" * 3, "place": [{"qcode": "VIC", "name": "VIC"}]}
        anpa = []
        f._process_headline(anpa, article3, b"a")
        self.assertEqual(anpa[0], b"VIC:123456789012345678901234567890")

    async def test_map_priority(self):
        self.assertEqual("f", map_priority(1))
        self.assertEqual("u", map_priority(2))
        self.assertEqual("b", map_priority(3))
        self.assertEqual("r", map_priority(4))
        self.assertEqual("r", map_priority(5))
        self.assertEqual("r", map_priority(6))
        self.assertEqual("r", map_priority(None))
        self.assertEqual("r", map_priority(7))
        self.assertEqual("r", map_priority(""))

    async def test_dateline_with_empty_text(self):
        f = AAPAnpaFormatter()
        subscriber = dict(self.subscribers[0])
        item = self.article.copy()
        item.update({"dateline": {"text": None}})
        resp = (await f.format(item, subscriber))[0]
        self.assertTrue("The story body" in resp["encoded_item"].decode("ascii"))

    async def test_dateline_injection(self):
        f = AAPAnpaFormatter()
        subscriber = dict(self.subscribers[0])
        item = self.article.copy()
        item.update({"dateline": {"text": "SYDNEY, June 27 AAP -"}})
        resp = (await f.format(item, subscriber))[0]
        out = resp["encoded_item"]
        lines = io.StringIO(out.decode())
        self.assertTrue(lines.getvalue().find("SYDNEY, June 27 AAP - The story body") > 0)

    async def test_ednote_injection(self):
        f = AAPAnpaFormatter()
        subscriber = dict(self.subscribers[0])
        item = self.article.copy()
        item.update({"ednote": "Note this"})
        resp = (await f.format(item, subscriber))[0]
        out = resp["encoded_item"]
        lines = io.StringIO(out.decode())
        self.assertTrue(lines.getvalue().find("Note this") > 0)

    async def test_div_body(self):
        f = AAPAnpaFormatter()
        subscriber = dict(self.subscribers[0])
        item = self.article.copy()
        item.update(
            {
                "body_html": "<div>Kathmandu Holdings has lodged a claim in the New Zealand High"
                " Court for the recovery of costs associated with last year's takeover bid from Briscoe"
                " Group.</div><div>Kathmandu Holdings has lodged a claim in the New Zealand High Court for "
                "the recovery of costs associated with last year's takeover bid from Briscoe Group."
                "</div><div><br></div><div>Kathmandu incurred costs in relation to the takeover bid. "
                "After an initial request for payment on November 20, 2015 and subsequent correspondence, "
                "Briscoe made a payment of $637,711.65 on May 25, 2016 without prejudice to its position on "
                "what sum Kathmandu is entitled to recover.</div><div><br></div><div>Kathmandu considers the "
                "full amount claimed is recoverable and has issued legal proceedings for the balance of monies"
                " owed.</div>"
            }
        )
        resp = (await f.format(item, subscriber))[0]
        out = resp["encoded_item"]
        lines = io.StringIO(out.decode())
        self.assertTrue(lines.getvalue().split("\n")[7].find("   Kathmandu incurred costs in relation") == 0)

    async def test_span_body(self):
        f = AAPAnpaFormatter()
        subscriber = dict(self.subscribers[0])
        item = self.article.copy()
        item.update(
            {
                "body_html": "<p>Dental materials maker and marketer SDI has boosted its shares after reporting a lift"
                " in sales, with improvements across Europe, Brazil and North America.</p>"
                '<p>SDI&nbsp;<span style="background-color: transparent;">reported a 7.8 per cent lift in unaudited'
                " sales to $74 million for the year to June 30, 2016 on Monday, up from $68.7 million a year "
                "earlier.</span></p><p>The company said it expected to report a post-tax profit of between $7.2 million"
                " and $7.8 million when it releases its full-year results on August 29.</p><p>Shares in SDI gained "
                "6.5 cents - a 12.2 per cent increase - to close at 59.5 cents on Monday.</p>"
            }
        )
        resp = (await f.format(item, subscriber))[0]
        out = resp["encoded_item"]
        lines = io.StringIO(out.decode())
        self.assertTrue(lines.getvalue().split("\n")[5].find("   SDI reported a 7.8 per cent lift in unaudited") == 0)

    async def test_br_body(self):
        f = AAPAnpaFormatter()
        subscriber = dict(self.subscribers[0])
        item = self.article.copy()
        item.update(
            {
                "body_html": "<p>Dental materials maker and marketer SDI<br> has boosted its shares after "
                "reporting a lift in"
                " sales, with improvements across Europe, Brazil and North America.</p>"
                '<p>SDI&nbsp;<span style="background-color: transparent;">reported a 7.8 per cent lift in unaudited'
                " sales to $74 million for the year to June 30, 2016 on Monday, up from $68.7 million a year "
                "earlier.</span></p><p>The company said it expected to report a post-tax profit of between $7.2 million"
                " and $7.8 million when it releases its full-year results on August 29.</p><p>Shares in SDI gained "
                "6.5 cents - a 12.2 per cent increase - to close at 59.5 cents on Monday.</p>"
            }
        )
        resp = (await f.format(item, subscriber))[0]
        out = resp["encoded_item"]

        lines = io.StringIO(out.decode())
        self.assertTrue(lines.getvalue().split("\n")[4].find("   Dental materials maker and marketer SDI") == 0)
        self.assertTrue(lines.getvalue().split("\n")[5].find(" has boosted its shares after reporting") == 0)

    async def test_none_body(self):
        f = AAPAnpaFormatter()
        subscriber = dict(self.subscribers[0])
        item = self.article.copy()
        item.update({"anpa_take_key": None, "byline": None, "abstract": None})
        resp = (await f.format(item, subscriber))[0]
        self.assertTrue("encoded_item" in resp)

    async def test_preformated(self):
        f = AAPAnpaFormatter()
        subscriber = dict(self.subscribers[0])
        item = self.article.copy()
        item.update({"body_html": "<pre>Test line 1\rTest line 2</pre>", "format": "preserved"})
        resp = (await f.format(item, subscriber))[0]
        out = resp["encoded_item"]

        lines = io.StringIO(out.decode())
        self.assertEqual(lines.getvalue().split("\r")[3].lstrip(), "Test line 1")
        self.assertEqual(lines.getvalue().split("\r")[4], "Test line 2")

    async def test_fancy_quotes(self):
        f = AAPAnpaFormatter()
        subscriber = dict(self.subscribers[0])
        item = self.article.copy()
        item.update(
            {
                "body_html": '<p>"quoted”</p>'
                "<p>“In“ IBAC’s</p>"
                "<p>Short hyphen­not handled fix one day!</p>"
                '<p>“Then ‘You can’t have it’," </p>',
                "format": "html",
                "dateline": {"text": "SYDNEY, June 27 AAP -"},
            }
        )
        resp = (await f.format(item, subscriber))[0]
        out = resp["encoded_item"]

        lines = io.StringIO(out.decode())
        self.assertIn('"quoted"', lines.getvalue().split("\r")[3].lstrip())
        self.assertEqual(lines.getvalue().split("\r")[4].lstrip(), '"In" IBAC\'s')
        self.assertEqual(lines.getvalue().split("\r")[6].lstrip(), "\"Then 'You can't have it',\" ")

    async def test_embed_in_body_body(self):
        f = AAPAnpaFormatter()
        subscriber = dict(self.subscribers[0])
        item = self.article.copy()
        item.update(
            {
                "associations": {
                    "editor_0": {
                        "_id": "urn:newsml:localhost:2023-03-08T16:33:26.413814:8b4458f7-6952-444f-b6d0-2494140b382b",
                        "media": "64081e26b7c313e2fbbd21ae",
                    }
                },
                "refs": [
                    {
                        "key": "editor_0",
                        "_id": "urn:newsml:localhost:2023-03-08T16:33:26.413814:8b4458f7-6952-444f-b6d0-2494140b382b",
                        "uri": None,
                        "guid": "urn:newsml:localhost:2023-03-08T16:33:26.413814:8b4458f7-6952-444f-b6d0-2494140b382b",
                        "type": "audio",
                        "source": "AAP",
                    },
                    {
                        "key": "featuremedia",
                        "_id": "tag:localhost:2023:b33349dd-9ca0-485f-9783-ab7e14644172",
                        "uri": "20230504001794146907",
                        "guid": "tag:localhost:2023:b33349dd-9ca0-485f-9783-ab7e14644172",
                        "type": "picture",
                        "source": "AAP Image",
                    },
                ],
                "body_html": "<p>&nbsp;</p>"
                "<p>pre amble</p>"
                '<!-- EMBED START Image {id: "editor_0"} -->'
                "<figure>"
                '    <img src="http://localhost:5000/api/upload-raw/64535be6aff6f0ecc83f5212.jpg"'
                'alt="BUDGET23 JIM CHALMERS PORTRAIT" />'
                "    <figcaption>Australian Treasurer Jim Chalmers poses for </figcaption>"
                "</figure>"
                '<!-- EMBED END Image {id: "editor_0"} -->'
                "<p>post amble</p>",
                "fields_meta": {
                    "body_html": {
                        "draftjsState": [
                            {
                                "blocks": [
                                    {
                                        "key": "77gu7",
                                        "text": " ",
                                        "type": "unstyled",
                                        "depth": 0,
                                        "inlineStyleRanges": [],
                                        "entityRanges": [],
                                        "data": {"MULTIPLE_HIGHLIGHTS": {}},
                                    },
                                    {
                                        "key": "6km5k",
                                        "text": "pre amble",
                                        "type": "unstyled",
                                        "depth": 0,
                                        "inlineStyleRanges": [],
                                        "entityRanges": [],
                                        "data": {"MULTIPLE_HIGHLIGHTS": {}},
                                    },
                                    {
                                        "key": "evl7j",
                                        "text": " ",
                                        "type": "atomic",
                                        "depth": 0,
                                        "inlineStyleRanges": [],
                                        "entityRanges": [{"offset": 0, "length": 1, "key": 0}],
                                        "data": {},
                                    },
                                    {
                                        "key": "68kr9",
                                        "text": "post amble",
                                        "type": "unstyled",
                                        "depth": 0,
                                        "inlineStyleRanges": [],
                                        "entityRanges": [],
                                        "data": {},
                                    },
                                ],
                                "entityMap": {
                                    "0": {
                                        "type": "MEDIA",
                                        "mutability": "MUTABLE",
                                        "data": {
                                            "media": {
                                                "_id": "tag:localhost:2023:b33349dd-9ca0-485f-9783-ab7e14644172",
                                            }
                                        },
                                    }
                                },
                            }
                        ]
                    },
                    "headline": {
                        "draftjsState": [
                            {
                                "blocks": [
                                    {
                                        "key": "e87io",
                                        "text": "Budget with a pic",
                                        "type": "unstyled",
                                        "depth": 0,
                                        "inlineStyleRanges": [],
                                        "entityRanges": [],
                                        "data": {"MULTIPLE_HIGHLIGHTS": {}},
                                    }
                                ],
                                "entityMap": {},
                            }
                        ]
                    },
                },
            }
        )
        resp = (await f.format(item, subscriber))[0]
        out = resp["encoded_item"]

        lines = io.StringIO(out.decode())
        print(lines.getvalue())
        self.assertTrue(lines.getvalue().split("\n")[4].find("   pre amble") == 0)
        self.assertTrue(lines.getvalue().split("\n")[6].find("   post amble") == 0)
