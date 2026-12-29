# -*- coding: utf-8; -*-
#
# This file is part of Superdesk.
#
# Copyright 2013, 2014 Sourcefabric z.u. and contributors.
#
# For the full copyright and license information, please see the
# AUTHORS and LICENSE files distributed with this source code, or
# at https://www.sourcefabric.org/superdesk/license

import unittest
from .aap_currency_base import update_suffix
from decimal import Decimal
import aiohttp

from .aap_currency_base import get_all_rates
from .currency_test_base_test import CurrencyTestClass


class CurrencyBaseTestCase(unittest.TestCase):

    def test_update_suffix(self):
        value, suffix, precision = update_suffix(Decimal(250), None)
        self.assertTupleEqual((value, suffix), (Decimal(250), None))
        value, suffix, precision = update_suffix(Decimal(2500), None)
        self.assertTupleEqual((value, suffix), (Decimal(2500), None))
        value, suffix, precision = update_suffix(Decimal(25000), None)
        self.assertTupleEqual((value, suffix), (Decimal(25000), None))
        value, suffix, precision = update_suffix(Decimal(250000), None)
        self.assertTupleEqual((value, suffix), (Decimal(250000), None))

        value, suffix, precision = update_suffix(Decimal(1200000), None)
        value = Decimal(1200000) / Decimal(1000000)
        self.assertTupleEqual((value, suffix), (value, 'million'))

        value, suffix, precision = update_suffix(Decimal(250), 'million')
        self.assertTupleEqual((value, suffix), (Decimal(250), 'million'))
        value, suffix, precision = update_suffix(Decimal(2500), 'million')
        self.assertTupleEqual((value, suffix), (Decimal(2.5), 'billion'))
        value, suffix, precision = update_suffix(Decimal(25000), 'million')
        self.assertTupleEqual((value, suffix), (Decimal(25), 'billion'))
        value, suffix, precision = update_suffix(Decimal(250000), 'million')
        self.assertTupleEqual((value, suffix), (Decimal(250), 'billion'))

        value, suffix, precision = update_suffix(Decimal(250), 'billion')
        self.assertTupleEqual((value, suffix), (Decimal(250), 'billion'))
        value, suffix, precision = update_suffix(Decimal(3500), 'billion')
        value = Decimal(3500) / Decimal(1000)
        self.assertTupleEqual((value, suffix), (value, 'trillion'))


class CurrencyRateCacheTestCase(CurrencyTestClass):
    async def test_get_all_rates_is_cached(self):
        rates = await get_all_rates()
        request_count = sum(len(calls) for calls in self.mock.requests.values())
        cached_rates = await get_all_rates()

        self.assertEqual(rates, self.resp)
        self.assertEqual(cached_rates, rates)
        self.assertEqual(sum(len(calls) for calls in self.mock.requests.values()), request_count)


class CurrencyRateFailureTestCase(CurrencyTestClass):
    resp = {'success': False}

    async def test_get_all_rates_rejects_unsuccessful_response(self):
        with self.assertRaises(LookupError):
            await get_all_rates()


class CurrencyRateHttpErrorTestCase(CurrencyTestClass):
    status = 503

    async def test_get_all_rates_raises_for_http_errors(self):
        with self.assertRaises(aiohttp.ClientResponseError):
            await get_all_rates()
