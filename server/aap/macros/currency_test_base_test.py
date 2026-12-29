# -*- coding: utf-8; -*-
#
# This file is part of Superdesk.
#
# Copyright 2013, 2014 Sourcefabric z.u. and contributors.
#
# For the full copyright and license information, please see the
# AUTHORS and LICENSE files distributed with this source code, or
# at https://www.sourcefabric.org/superdesk/license

import re
from http import HTTPStatus

from aioresponses import CallbackResult, aioresponses
from superdesk.tests import TestCase

from .aap_currency_base import clear_rate_cache


class CurrencyTestClass(TestCase):
    resp = {'success': True,
            'rates': {"EUR": 1.0, "AUD": 2.0, "USD": 1.0, "NZD": 4.0, "CHF": 1.0, "CNY": 1.0, "GBP": 1.0,
                      "JPY": 1.0}}

    status = 200

    def setUp(self):
        super().setUp()
        clear_rate_cache()
        self.mock = aioresponses()
        self.mock.start()
        self.mock.get(
            re.compile(r"http://data\.fixer\.io/api/latest.*"),
            callback=self._response_callback,
            repeat=True,
        )
        self.addCleanup(self.mock.stop)

    def _response_callback(self, url, **kwargs):
        return CallbackResult(
            status=self.status,
            payload=self.resp,
            reason=HTTPStatus(self.status).phrase,
        )

    def clearCache(self):
        clear_rate_cache()
