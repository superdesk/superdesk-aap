# -*- coding: utf-8; -*-
#
# This file is part of Superdesk.
#
# Copyright 2013, 2014, 2015, 2016, 2017 Sourcefabric z.u. and contributors.
#
# For the full copyright and license information, please see the
# AUTHORS and LICENSE files distributed with this source code, or
# at https://www.sourcefabric.org/superdesk/license

from bson.objectid import ObjectId
from unittest import mock
from superdesk import get_resource_service
from unittests import AAPTestCase
from .fulfill_image_assignments import FullfillImageAssignments
from superdesk.utc import utcnow


class FullfillImageAssignmentsTest(AAPTestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        id_prefix = "urn:newsml:localhost:2020-01-09T13:38:55.038020"
        await get_resource_service("assignments").create_async(
            [
                {
                    "_id": ObjectId("5e1692406bb0d58d639f6996"),
                    "original_creator": "57bcfc5d1d41c82e8401dcc0",
                    "priority": 2,
                    "planning": {
                        "scheduled": utcnow(),
                        "slugline": "Thursday test 2",
                        "genre": None,
                        "g2_content_type": "picture",
                    },
                    "type": "assignment",
                    "description_text": None,
                    "planning_item": f"{id_prefix}:74bd445f-fb28-4135-b4a1-2143b5308a1c",
                    "coverage_item": f"{id_prefix}:a275ef88-b67c-44f8-a850-775b6e8c6bc5",
                    "assigned_to": {
                        "assignor_desk": "57bcfc5d1d41c82e8401dcc0",
                        "assigned_date_desk": "2020-01-09T02:38:56.000Z",
                        "contact": None,
                        "user": None,
                        "desk": "54e68fcd1024542de76d6643",
                        "state": "assigned",
                        "coverage_provider": {"qcode": "stringer", "name": "Stringer", "contact_type": "stringer"},
                    },
                }
            ]
        )
        await get_resource_service("search_providers").create_async(
            [
                {
                    "_id": ObjectId("57439f8b78b25422601f89c4"),
                    "search_provider": "aapmm",
                    "source": "aapmm",
                    "is_default": False,
                    "is_closed": False,
                    "config": {"username": "", "password": ""},
                }
            ]
        )
        await get_resource_service("users").create_async(
            [
                {
                    "_id": ObjectId("57bcfc5d1d41c82e8401dcc0"),
                    "name": "user1",
                    "username": "user1",
                    "user_type": "administrator",
                    "email": "user1@a.com.au",
                    "byline": "User 1",
                }
            ]
        )

        self.script = FullfillImageAssignments()

    async def test_get_outstanding_photo_assignments(self):
        assignments = await self.script._get_outstanding_photo_assignments()
        self.assertEqual(len(assignments), 1)

    async def test_check_complete_uses_async_search_results(self):
        assignment = {"_id": ObjectId("5e1692406bb0d58d639f6996")}
        image = {"_id": "20200108001362610429"}
        cursor = mock.Mock()
        cursor.count = mock.AsyncMock(return_value=1)
        cursor.to_list = mock.AsyncMock(return_value=[image])
        service = mock.Mock()
        service.get_async = mock.AsyncMock(return_value=cursor)

        with mock.patch(
            "aap.commands.fulfill_image_assignments.superdesk.get_resource_service", return_value=service
        ), mock.patch("aap.commands.fulfill_image_assignments.get_config", side_effect=["UTC", "slugline"]):
            complete_assignments = await self.script._check_complete([assignment])

        self.assertEqual(complete_assignments, [{"assignment": assignment, "image": image}])
        service.get_async.assert_awaited_once()
        cursor.count.assert_awaited_once()
        cursor.to_list.assert_awaited_once_with(length=1)

    async def test_run_updates_completed_assignment(self):
        assignment = {
            "_id": ObjectId("5e1692406bb0d58d639f6996"),
            "assigned_to": {"assignor_desk": "57bcfc5d1d41c82e8401dcc0"},
        }
        image = {"_id": "20200108001362610429"}

        def make_cursor(docs):
            cursor = mock.Mock()
            cursor.count = mock.AsyncMock(return_value=len(docs))
            cursor.to_list = mock.AsyncMock(return_value=docs)
            return cursor

        assignments_service = mock.Mock()
        assignments_service.get_async = mock.AsyncMock(return_value=make_cursor([assignment]))
        aapmm_service = mock.Mock()
        aapmm_service.get_async = mock.AsyncMock(return_value=make_cursor([image]))
        complete_service = mock.Mock()
        complete_service.patch_async = mock.AsyncMock()
        services = {
            "assignments": assignments_service,
            "aapmm": aapmm_service,
            "assignments_complete": complete_service,
        }

        with mock.patch(
            "aap.commands.fulfill_image_assignments.superdesk.get_resource_service",
            side_effect=lambda name: services[name],
        ), mock.patch("aap.commands.fulfill_image_assignments.get_config", side_effect=["UTC", "slugline"]), mock.patch(
            "aap.commands.fulfill_image_assignments.lock", return_value=True
        ), mock.patch(
            "aap.commands.fulfill_image_assignments.unlock"
        ) as unlock:
            await self.script.run()

        complete_service.patch_async.assert_awaited_once_with(
            assignment["_id"], {"proxy_user": "57bcfc5d1d41c82e8401dcc0"}
        )
        unlock.assert_called_once()

    async def test_run_releases_lock_after_error(self):
        self.script._get_outstanding_photo_assignments = mock.AsyncMock(side_effect=RuntimeError("search failed"))

        with mock.patch("aap.commands.fulfill_image_assignments.lock", return_value=True), mock.patch(
            "aap.commands.fulfill_image_assignments.unlock"
        ) as unlock:
            with self.assertRaisesRegex(RuntimeError, "search failed"):
                await self.script.run()

        unlock.assert_called_once()
