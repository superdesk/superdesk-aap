import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, patch

from superdesk.etree import etree
from superdesk.io.feed_parsers import NITFFeedParser
from superdesk.tests import TestCase

from aap.io.feed_parsers import bang_parser
from aap.io.feed_parsers.bang_parser import BangShowbizParser
from aap.io.feed_parsers.globenewswire import GlobeNewsWireNITF
from aap.io.feeding_services.bang import SHOWBIZ_ID


class BangShowbizParserAsyncTestCase(TestCase):
    async def test_parse_returns_feed_items(self):
        fixture_path = Path(__file__).parents[2] / "tests" / "io" / "fixtures" / "ABC3058248.xml"
        xml = etree.fromstring(await asyncio.to_thread(fixture_path.read_bytes))
        provider = {
            "name": "Test",
            "current_id": SHOWBIZ_ID,
            "config": {SHOWBIZ_ID: "https://bang.example/showbiz.xml"},
            "source": "BANG",
        }

        with patch.object(bang_parser.app.locators, "find_cities", return_value=[]):
            items = await BangShowbizParser().parse(xml, provider)

        self.assertEqual(items[0]["headline"], "Headline text here")
        self.assertEqual(items[0]["abstract"], "Summary text here")
        self.assertEqual(items[0]["body_html"], "<p>Body here</p><p>more here</p>")


class GlobeNewsWireParserAsyncTestCase(TestCase):
    async def test_parse_awaits_core_nitf_parser(self):
        parser = GlobeNewsWireNITF()
        provider = {"name": "GlobeNewswire"}

        with patch.object(NITFFeedParser, "parse", new_callable=AsyncMock, return_value={"guid": "wire-1"}) as parse:
            item = await parser.parse(None, provider)

        parse.assert_awaited_once_with(None, provider)
        self.assertEqual(item["guid"], "wire-1")
        self.assertEqual(item["anpa_category"], [{"qcode": "j"}])
        self.assertEqual(item["slugline"], "GlobeNewswire")
