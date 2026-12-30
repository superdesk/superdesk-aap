# -*- coding: utf-8; -*-
# This file is part of Superdesk.
# For the full copyright and license information, please see the
# AUTHORS and LICENSE files distributed with this source code, or
# at https://www.sourcefabric.org/superdesk/license
#
# Author  : amarwood_aap_com_au
# Creation: 2026-12-15 16:49

from superdesk.commands.data_updates import BaseDataUpdate
from superdesk import get_resource_service
import json
from pathlib import Path


class DataUpdate(BaseDataUpdate):
    resource = "content_types"

    picture_profile = {
        "_id": "picture",
        "type": "picture",
        "label": "Validate Picture Embeds",
        "description": "Picture Content Profile for validation",
        "priority": 0,
        "enabled": True,
        "is_used": False,
        "embeddable": False,
        "icon": "picture",
    }

    video_profile = {
        "_id": "video",
        "type": "video",
        "label": "Validate Video Embeds",
        "description": "Video Content Profile for validation",
        "priority": 0,
        "enabled": True,
        "is_used": False,
        "embeddable": False,
        "icon": "video",
    }

    audio_profile = {
        "_id": "audio",
        "type": "audio",
        "label": "Validate Audio Embeds",
        "description": "Audio Content Profile for validation",
        "priority": 0,
        "enabled": True,
        "is_used": False,
        "embeddable": False,
        "icon": "audio",
    }

    def forwards(self, mongodb_collection, mongodb_database):
        service = get_resource_service(self.resource)

        if not mongodb_database[self.resource].find_one({"_id": "picture"}):
            path = Path("./server/picture-profile.json")
            with path.open("r", encoding="utf-8") as file:
                data = json.load(file)
            orig = self.picture_profile
            service.post([{**orig, **data, "_id": "picture"}])

        video_missing = not mongodb_database[self.resource].find_one({"_id": "video"})
        audio_missing = not mongodb_database[self.resource].find_one({"_id": "audio"})

        if video_missing or audio_missing:
            path = Path("./server/media-profile.json")
            with path.open("r", encoding="utf-8") as file:
                media_data = json.load(file)

            if video_missing:
                orig = self.video_profile
                service.post([{**orig, **media_data, "_id": "video"}])
            if audio_missing:
                orig = self.audio_profile
                service.post([{**orig, **media_data, "_id": "audio"}])

    def backwards(self, mongodb_collection, mongodb_database):
        raise NotImplementedError()
