from unittest.mock import AsyncMock, Mock, patch

from superdesk.resource_fields import ID_FIELD
from superdesk.tests import TestCase

from .service import SubscriberTransmitReferenceService


class SubscriberTransmitReferenceServiceTestCase(TestCase):
    def setUp(self):
        super().setUp()
        self.service = SubscriberTransmitReferenceService(
            "subscriber_transmit_references", backend=Mock()
        )

    async def test_insert_update_reference_async_inserts_missing_reference(self):
        with (
            patch.object(
                self.service, "find_one_async", new_callable=AsyncMock, return_value=None
            ) as find_one,
            patch.object(self.service, "post_async", new_callable=AsyncMock) as post,
        ):
            await self.service.insert_update_reference_async(
                "item-id", "subscriber-id", {"key": "value"}, "reference-id"
            )

        find_one.assert_awaited_once_with(req=None, reference_id="reference-id")
        post.assert_awaited_once_with(
            [
                {
                    "item_id": "item-id",
                    "reference_id": "reference-id",
                    "subscriber_id": "subscriber-id",
                    "extra": {"key": "value"},
                }
            ]
        )

    async def test_insert_update_reference_async_updates_existing_reference(self):
        reference = {ID_FIELD: "reference-document-id"}
        with (
            patch.object(self.service, "find_one_async", new_callable=AsyncMock, return_value=reference) as find_one,
            patch.object(self.service, "patch_async", new_callable=AsyncMock) as patch_reference,
            patch.object(self.service, "post_async", new_callable=AsyncMock) as post,
        ):
            await self.service.insert_update_reference_async(
                "item-id", "subscriber-id", {"key": "updated"}, "reference-id"
            )

        find_one.assert_awaited_once_with(req=None, reference_id="reference-id")
        patch_reference.assert_awaited_once_with(
            "reference-document-id", {"extra": {"key": "updated"}}
        )
        post.assert_not_awaited()
