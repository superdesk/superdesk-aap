import asyncio
from contextvars import ContextVar
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from analytics import base_report as analytics_base_report
from analytics.common import MIME_TYPES
from analytics.stats.stats_report_service import StatsReportService
from superdesk.tests import TestCase

from . import mission_report, sms_report


class Cursor:
    def __init__(self, hits=None, docs=None):
        self.hits = hits or {}
        self.docs = docs or []

    async def to_list(self, length=None):
        return self.docs if length is None else self.docs[:length]


def patch_attribute(test_case, target, attribute, value, raising=True):
    patcher = patch.object(target, attribute, value, create=not raising)
    patcher.start()
    test_case.addCleanup(patcher.stop)


class AsyncReportsTestCase(TestCase):
    async def test_mission_category_lookup_uses_async_service(self):
        vocabularies = Mock()
        vocabularies.find_one_async = AsyncMock(
            return_value={
                "items": [
                    {"qcode": "a", "name": "A"},
                    {"qcode": "b", "name": "B", "is_active": False},
                    {"qcode": "c", "name": "C"},
                ]
            }
        )
        patch_attribute(self, mission_report, "get_resource_service", lambda name: vocabularies)

        categories = await mission_report.MissionReportService._get_filtered_categories(
            {"params": {"must_not": {"categories": ["c"]}}}
        )

        vocabularies.find_one_async.assert_awaited_once_with(req=None, _id="categories")
        assert categories == {"a": {"qcode": "a", "name": "A"}}

    async def test_mission_report_consumes_async_cursor_and_integer_hit_total(self):
        service = mission_report.MissionReportService.__new__(mission_report.MissionReportService)
        cursor = Cursor(
            hits={"hits": {"total": 4}},
            docs=[
                {"state": "killed", "extra": {"mission": {"reasons": "duplicate"}}},
                {"state": "recalled", "extra": {"mission": {"reasons": "withdrawn"}}},
                {"state": "corrected"},
            ],
        )

        report = await service.generate_report({mission_report.REPORT_TYPES.KILLS: cursor}, {})

        assert service._get_total_hits(cursor) == 4
        assert service._get_total_hits(Cursor(hits={"hits": {"total": {"value": 5}}})) == 5
        assert service._get_total_hits(Cursor(hits={"hits": {"total": SimpleNamespace(value=6)}})) == 6
        assert len(report["kills"]) == 1
        assert len(report["takedowns"]) == 1
        assert len(report["corrections"]) == 1

    async def test_mission_highcharts_awaits_report_generation(self):
        service = mission_report.MissionReportService.__new__(mission_report.MissionReportService)

        report = await service.generate_highcharts_config({}, {})

        assert report["highcharts"][0]["title"] == "There were no stories published"

    async def test_mission_csv_report_is_prepared_during_async_query(self):
        service = mission_report.MissionReportService.__new__(mission_report.MissionReportService)
        cursor = Cursor(hits={"aggregations": {"timeline": {"operations": {"buckets": [{"doc_count": 3}]}}}})
        query = AsyncMock(return_value=cursor)
        patch_attribute(self, StatsReportService, "run_query", query)
        reports = {
            name: name == "sms_alerts"
            for name in ("summary", "categories", "corrections", "kills", "takedowns", "sms_alerts", "updates")
        }
        params = {"source": {"query": {"filtered": {"filter": {"bool": {"must": [], "must_not": []}}}}}}
        args = {"params": {"reports": reports}, "return_type": MIME_TYPES.CSV}

        docs = await service.run_query(params, args)
        report = service.generate_csv(docs, args)

        query.assert_awaited_once()
        assert report["sms_alerts"] == 3
        assert report["highcharts"] == []

    async def test_sms_report_reads_async_aggregation_cursor(self):
        service = sms_report.SMSReportService.__new__(sms_report.SMSReportService)
        docs = Cursor(
            hits={
                "aggregations": {
                    "dates": {
                        "buckets": [
                            {
                                "key_as_string": "2026-01-01T00:00:00",
                                "key": 1767225600000,
                                "sms": {
                                    "buckets": [
                                        {"key_as_string": "true", "doc_count": 2},
                                        {"key_as_string": "false", "doc_count": 4},
                                    ]
                                },
                            }
                        ]
                    }
                }
            }
        )

        report = await service.generate_report(docs, {"params": {"histogram": {"interval": "daily"}}})

        assert report["with_sms"] == [2]
        assert report["without_sms"] == [4]

    async def test_sms_chart_awaits_report_and_preserves_table_output(self):
        service = sms_report.SMSReportService.__new__(sms_report.SMSReportService)
        patch_attribute(self, sms_report, "get_utc_offset_in_minutes", lambda date: 0)
        service.generate_report = AsyncMock(
            return_value={
                "start": "2026-01-01T00:00:00",
                "start_epoch": 1767225600000,
                "interval": 86400000,
                "with_sms": [2],
                "without_sms": [4],
            }
        )
        args = {
            "params": {
                "histogram": {"interval": "daily"},
                "chart": {"type": "table"},
            }
        }

        report = await service.generate_highcharts_config(Cursor(), args)

        service.generate_report.assert_awaited_once()
        assert report["highcharts"][0]["rows"][-1] == ["Total", 2, 4]

    def test_sms_histogram_does_not_request_elasticsearch_version(self):
        service = sms_report.SMSReportService.__new__(sms_report.SMSReportService)
        service._es_get_date_filters = Mock(
            return_value=(
                "2026-01-08T00:00:00+0000",
                "2026-01-01T00:00:00+0000",
                "+00:00",
            )
        )
        patch_attribute(self, sms_report, "get_config", lambda config_type, key, default=None: 0)
        patch_attribute(
            self,
            analytics_base_report,
            "get_elastic_version",
            lambda: self.fail("histogram generation must not query Elasticsearch version"),
        )

        aggregation = service.get_histogram_aggregation(
            {"sms": {"terms": {"field": "flags.marked_for_sms"}}},
            {},
            {"params": {"histogram": {"interval": "weekly"}}},
        )

        date_histogram = aggregation["dates"]["date_histogram"]
        assert date_histogram["interval"] == "week"
        assert date_histogram["offset"] == "-24h"
        assert date_histogram["extended_bounds"] == {
            "min": "2026-01-01T00:00:00",
            "max": "2026-01-08T00:00:00",
        }

    async def test_sms_stage_exclusions_are_async_and_request_local(self):
        request_name = ContextVar("request_name")

        class StagesService:
            async def get_stages_by_visibility_async(self, is_visible=False):
                await asyncio.sleep(0)
                return [{"_id": request_name.get()}]

        async def get_report(self, req, **lookup):
            stages = self.get_stages_to_exclude()
            await asyncio.sleep(0)
            return stages

        stages_service = StagesService()
        patch_attribute(self, sms_report, "get_resource_service", lambda name: stages_service, raising=False)
        patch_attribute(self, analytics_base_report, "get_resource_service", lambda name: stages_service)
        patch_attribute(self, analytics_base_report.BaseReportService, "get_async", get_report)
        service = sms_report.SMSReportService.__new__(sms_report.SMSReportService)

        async def request(stage_id):
            token = request_name.set(stage_id)
            try:
                return await service.get_async(None)
            finally:
                request_name.reset(token)

        results = await asyncio.gather(request("stage-a"), request("stage-b"))

        assert results == [["stage-a"], ["stage-b"]]
