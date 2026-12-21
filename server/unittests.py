# -*- coding: utf-8; -*-
#
# This file is part of Superdesk.
#
# Copyright 2013, 2014 Sourcefabric z.u. and contributors.
#
# For the full copyright and license information, please see the
# AUTHORS and LICENSE files distributed with this source code, or
# at https://www.sourcefabric.org/superdesk/license

from settings import INSTALLED_APPS, MIN_BROADCAST_TEXT_WORD_COUNT
from superdesk.tests import TestCase


class AAPTestCase(TestCase):
    app_config = {
        'INSTALLED_APPS': INSTALLED_APPS,
        'ELASTICSEARCH_FORCE_REFRESH': True,
        'DEFAULT_TIMEZONE': 'Australia/Sydney',
        'MIN_BROADCAST_TEXT_WORD_COUNT': MIN_BROADCAST_TEXT_WORD_COUNT,
    }
