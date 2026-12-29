# -*- coding: utf-8; -*-
#
# This file is part of Superdesk.
#
# Copyright 2013, 2014 Sourcefabric z.u. and contributors.
#
# For the full copyright and license information, please see the
# AUTHORS and LICENSE files distributed with this source code, or
# at https://www.sourcefabric.org/superdesk/license

import superdesk
from superdesk.metadata.item import Priority


def map_priority(priority):
    """
    Map the IPTC NewsML Priority to Legacy
    :param int priority:
    :return: one character legacy priority
    """
    mapping = {
        Priority.Flash.value: 'f',
        Priority.Urgent.value: 'u',
        Priority.Three_Paragraph.value: 'b'
    }

    return mapping.get(priority, 'r')


async def get_subject_reference(category, article):
    """Return the best subject reference for a category and article."""
    if not article.get('subject') or 'qcode' not in article['subject'][0]:
        return None

    subject_reference = article['subject'][0].get('qcode')
    if len(article['subject']) > 1 and category:
        all_categories = await superdesk.get_resource_service('vocabularies').find_one_async(
            req=None, _id='categories'
        )
        ref_cat = [
            cat for cat in (all_categories or {}).get('items', [])
            if cat['qcode'].upper() == category['qcode'].upper()
        ]
        if len(ref_cat) == 1 and 'subject' in ref_cat[0]:
            ref = 0
            for subject in article['subject']:
                if subject['qcode'][:2] == ref_cat[0]['subject'][:2]:
                    if int(subject['qcode']) > ref:
                        ref = int(subject['qcode'])
            if ref > 0:
                subject_reference = '{0:0>8}'.format(ref)

    return subject_reference


def get_service_level(category, article):
    """
    If the Genre of the article is sport result then the service level returned will be the same as the category qcode
    :param category:
    :param article:
    :return:
    """
    if [x for x in article.get('genre', []) if x['qcode'] == 'Results (sport)']:
        return category.get('qcode', 'a').lower()

    return 'a'


def get_first_anpa_category_code(article, default_value='A'):
    """Get the first anpa categpoy code from the list
    :param dict article: article to format
    """
    return (get_first_anpa_category(article) or {}).get('qcode') or default_value


def get_first_anpa_category(article):
    """Get the first anpa categpoy from the list
    :param dict article: article to format
    """
    return article.get('anpa_category')[0] or {} if article.get('anpa_category') else {}


def get_copyrights_info(article, copyrights):
    """Get the copyrights

    :param dict article:
    :param list copyrights:
    :return dict:
    """
    source = (article.get('source') or '').lower()
    copyright_info = next((c for c in (copyrights or []) if source == (c.get('name') or '').lower()), {})
    if not copyright_info:
        return next((c for c in (copyrights or []) if c.get('name') == 'default'), {})
    return copyright_info
