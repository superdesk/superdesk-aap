# -*- coding: utf-8; -*-
#
# This file is part of Superdesk.
#
# Copyright 2018 Sourcefabric z.u. and contributors.
#
# For the full copyright and license information, please see the
# AUTHORS and LICENSE files distributed with this source code, or
# at https://www.sourcefabric.org/superdesk/license

from contextvars import ContextVar
from datetime import datetime, timedelta

from superdesk import get_resource_service
from superdesk.core import get_config
from superdesk.resource import Resource
from superdesk.errors import SuperdeskApiError

from analytics.base_report import BaseReportService
from analytics.chart_config import SDChart, ChartConfig
from analytics.common import (
    get_utc_offset_in_minutes,
    relative_to_absolute_datetime,
    REPORT_CONFIG,
    CHART_TYPES,
)


class SMSReportResource(Resource):
    """SMS Report schema"""

    item_methods = ['GET']
    resource_methods = ['GET']
    privileges = {'GET': 'sms_report'}
    projection = False


class SMSReportService(BaseReportService):
    _stages_to_exclude = ContextVar('sms_report_stages_to_exclude', default=())

    repos = ['published', 'archived']
    aggregations = {
        'sms': {
            'terms': {
                'field': 'flags.marked_for_sms',
                'min_doc_count': 0
            }
        }
    }

    defaultConfig = {
        REPORT_CONFIG.CHART_TYPES: {
            # Disable Table chart type
            # The 'report_configs' endpoint will omit table from the result
            CHART_TYPES.BAR: {'enabled': True},
            CHART_TYPES.COLUMN: {'enabled': True},
            CHART_TYPES.AREA: {'enabled': False},
            CHART_TYPES.LINE: {'enabled': False},
            CHART_TYPES.PIE: {'enabled': False},
            CHART_TYPES.SCATTER: {'enabled': False},
            CHART_TYPES.SPLINE: {'enabled': False},

            CHART_TYPES.TABLE: {'enabled': True}
        }
    }

    async def get_async(self, req, **lookup):
        if self.exclude_stages_with_global_read_off:
            stages = await get_resource_service('stages').get_stages_by_visibility_async(is_visible=False)
            excluded_stages = [str(stage['_id']) for stage in stages]
        else:
            excluded_stages = []

        token = self._stages_to_exclude.set(excluded_stages)
        try:
            return await super().get_async(req, **lookup)
        finally:
            self._stages_to_exclude.reset(token)

    def get_stages_to_exclude(self):
        return list(self._stages_to_exclude.get())

    def _get_histogram_aggregation(self, interval, args, aggregations):
        params = args.get('params') or {}
        lt, gte, time_zone = self._es_get_date_filters(params)

        offset = 0
        if interval == 'week':
            start_of_week = get_config(int, 'START_OF_WEEK', 0)
            if start_of_week == 0:
                offset = -24
            elif start_of_week > 1:
                offset = (start_of_week - 1) * 24

        if lt.startswith('now'):
            extended_bounds = {
                'max': relative_to_absolute_datetime(lt, '%Y-%m-%dT%H:%M:%S'),
                'min': relative_to_absolute_datetime(gte, '%Y-%m-%dT%H:%M:%S'),
            }
        else:
            extended_bounds = {
                'min': gte[:-5],
                'max': lt[:-5],
            }

        return {
            'dates': {
                'date_histogram': {
                    'field': self.histogram_source_field,
                    'interval': interval,
                    'time_zone': time_zone,
                    'min_doc_count': 0,
                    'offset': '{}h'.format(offset),
                    'extended_bounds': extended_bounds,
                    'format': "yyyy-MM-dd'T'HH:mm:ss",
                },
                'aggs': aggregations,
            }
        }

    def _get_request_or_lookup(self, req, **lookup):
        args = super()._get_request_or_lookup(req, **lookup)

        lt, gte, time_zone = self._es_get_date_filters(args.get('params') or {})

        if lt is None and gte is None:
            raise SuperdeskApiError.badRequestError('Must provide date filters')

        return args

    async def generate_report(self, docs, args):
        agg_buckets = self.get_aggregation_buckets(getattr(docs, 'hits'), ['dates'])
        date_buckets = agg_buckets.get('dates') or {}

        if len(date_buckets) < 1:
            return {}

        report = {
            'start': date_buckets[0].get('key_as_string'),
            'start_epoch': date_buckets[0].get('key'),
            'interval': self.get_histogram_interval_ms(args),
            'with_sms': [],
            'without_sms': []
        }

        for bucket in agg_buckets.get('dates') or []:
            sms_buckets = (bucket.get('sms') or {}).get('buckets') or []

            with_sms = 0
            without_sms = 0

            for sms in sms_buckets:
                key = sms.get('key_as_string') or sms.get('key')
                if key == 'true' or key == 'T':
                    with_sms = sms.get('doc_count')
                else:
                    without_sms = sms.get('doc_count')

            report['with_sms'].append(with_sms)
            report['without_sms'].append(without_sms)

        return report

    async def generate_highcharts_config(self, docs, args):
        params = args.get('params') or {}
        report = await self.generate_report(docs, args)
        histogram = params.get('histogram') or {}
        interval = histogram.get('interval') or 'daily'
        point_interval = report.get('interval')
        start_epoch = report.get('start_epoch')
        with_sms = report.get('with_sms')
        without_sms = report.get('without_sms')
        chart_type = (params.get('chart') or {}).get('type') or 'column'

        if (params.get('chart') or {}).get('title'):
            title = params['chart']['title']
        else:
            if interval == 'hourly':
                title = 'Hourly SMS Report'
            elif interval == 'weekly':
                title = 'Weekly SMS Report'
            else:
                title = 'Daily SMS Report'

        if (params.get('chart') or {}).get('subtitle'):
            subtitle = params['chart']['subtitle']
        else:
            subtitle = ChartConfig.gen_subtitle_for_dates(params)

        # Calculate the UTC Offset in minutes for the start date of the results
        # This will cause an issue if a report crosses over the daylight savings change
        # Any data after the daylight savings change will be 1 hour out
        timezone_offset = get_utc_offset_in_minutes(
            datetime.utcfromtimestamp(int(report['start_epoch'] / 1000))
        )

        def gen_chart_config():
            chart = SDChart.Chart(
                'sms_report',
                title=title,
                subtitle=subtitle,
                chart_type='highcharts',
                start_of_week=get_config(int, 'START_OF_WEEK', 0),
                timezone_offset=timezone_offset,
                use_utc=False
            )

            chart.set_translation('sms', 'SMS', {
                'with_sms': 'With SMS',
                'without_sms': 'Without SMS'
            })

            axis = chart.add_axis().set_options(
                y_title='Published Stories',
                x_title=chart.get_translation_title('sms'),
                type='datetime',
                default_chart_type=chart_type,
                point_start=start_epoch,
                point_interval=point_interval,
                stack_labels=False
            )

            axis.add_series().set_options(
                field='sms',
                name='with_sms',
                data=with_sms
            )

            axis.add_series().set_options(
                field='sms',
                name='without_sms',
                data=without_sms
            )

            return chart.gen_config()

        def gen_table_config():
            date_header = 'Date'
            if interval == 'hourly':
                date_header = 'Date/Time'
            elif interval == 'weekly':
                date_header = 'Week Starting'

            headers = [date_header, 'With SMS', 'Without SMS']
            rows = []
            totals = [0, 0]
            date_format = '%b %-d %H:%M' if interval == 'hourly' else '%b %-d'

            for index in range(0, len(with_sms)):
                current_interval = datetime.strftime(
                    datetime.utcfromtimestamp(int(report['start_epoch'] / 1000)) + timedelta(
                        seconds=(index * (point_interval / 1000)),
                        minutes=timezone_offset
                    ),
                    date_format
                )

                totals[0] += with_sms[index]
                totals[1] += without_sms[index]

                rows.append([
                    current_interval,
                    with_sms[index],
                    without_sms[index]
                ])

            rows.append([
                'Total',
                totals[0],
                totals[1]
            ])

            return {
                'id': 'sms_report',
                'type': 'table',
                'chart': {'type': 'column'},
                'headers': headers,
                'title': title,
                'rows': rows
            }

        report['highcharts'] = [
            gen_table_config() if chart_type == 'table' else gen_chart_config()
        ]

        return report
