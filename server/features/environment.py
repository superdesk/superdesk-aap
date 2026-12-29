# -*- coding: utf-8; -*-
#
# This file is part of Superdesk.
#
# Copyright 2013, 2014 Sourcefabric z.u. and contributors.
#
# For the full copyright and license information, please see the
# AUTHORS and LICENSE files distributed with this source code, or
# at https://www.sourcefabric.org/superdesk/license


from superdesk.tests.environment import setup_before_all, before_scenario as base_before_scenario, before_feature  # noqa
from app import get_app
from settings import INSTALLED_APPS, MACROS_MODULE


def before_all(context):
    config = {
        "INSTALLED_APPS": INSTALLED_APPS,
        "ELASTICSEARCH_FORCE_REFRESH": True,
        "MACROS_MODULE": MACROS_MODULE,
        "STATISTICS_MONGO_DBNAME": "sptests",
        "STATISTICS_ELASTIC_INDEX": "sptest_statistics",
    }
    setup_before_all(context, config, app_factory=get_app)


def before_scenario(context, scenario):
    if "local" in scenario.effective_tags and not context.config.userdata.getbool(
        "local"
    ):
        scenario.skip("Skipped unless -D local=true is passed")
    else:
        base_before_scenario(context, scenario)
