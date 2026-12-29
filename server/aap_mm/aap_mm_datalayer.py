# -*- coding: utf-8; -*-
#
# This file is part of Superdesk.
#
# Copyright 2013, 2014 Sourcefabric z.u. and contributors.
#
# For the full copyright and license information, please see the
# AUTHORS and LICENSE files distributed with this source code, or
# at https://www.sourcefabric.org/superdesk/license

import datetime
import json
import logging
from io import BytesIO
from urllib.parse import urlencode

from eve.io.base import DataLayer
from superdesk.eve_async.cursors import ElasticAsyncEveCursor
from superdesk.core.web import AsyncHttpClientSessionMixin
from quart import url_for
import pytz
from PIL import Image, ImageOps

from superdesk.errors import SuperdeskApiError
from superdesk.io.iptc import subject_codes
from superdesk.media.media_operations import process_file_from_stream
from superdesk.media.renditions import (
    create_renditions_in_celery,
    get_renditions_spec_async,
)
from superdesk.metadata.item import ITEM_TYPE, CONTENT_TYPE, PUB_STATUS
from superdesk.utc import utcnow
from titlecase import titlecase
from superdesk.core import get_config
from superdesk import get_resource_service
from typing import Any

logger = logging.getLogger(__name__)


class AAPMMDatalayer(AsyncHttpClientSessionMixin, DataLayer):
    async def __set_auth_cookie_async(self, app: Any) -> bool:
        try:
            session = await self.http_session()
            if self._username is not None and self._password is not None:
                url = get_config(str, "AAP_MM_SEARCH_URL") + "/Users/login"
                values = {"username": self._username, "password": self._password}
                async with session.post(url, json=values) as response:
                    if response.status // 100 not in {4, 5}:
                        self._headers = {
                            "cookie": response.headers.get("set-cookie"),
                            "Content-Type": "application/json",
                        }
                        self._login_tries = 0
                        return True
            else:
                url = get_config(str, "AAP_MM_SEARCH_URL") + "/Users/AnonymousToken"
                async with session.get(url, allow_redirects=False) as response:
                    if response.status // 100 not in {4, 5}:
                        self._headers = {
                            "cookie": response.headers.get("set-cookie"),
                            "Content-Type": "application/json",
                        }
                        self._login_tries = 0
                        return True
        except Exception as ex:
            logger.exception(ex)
        self._headers = None
        self._login_tries += 1
        return False

    async def set_credentials_async(self, username: str, password: str) -> None:
        username = username or None
        password = password or None
        if (username, password) == (self._username, self._password):
            return

        self._username = username
        self._password = password
        self._headers = None
        self._login_tries = 0
        if username is not None and password is not None:
            await self.__set_auth_cookie_async(self._app)

    def init_app(self, app: Any) -> None:
        self._app = app
        self._headers = None
        self._login_tries = 0
        self._username = None
        self._password = None

    def _set_byline(self, out_doc: dict, in_doc: dict) -> None:
        """
        Set the byline for the image as follows :-
        Photos that are credit AAP get the byline set to that real byline suffixed with AAP PHOTOS, for photos from
        other sources just get the credit suffixed with PHOTO

        :param out_doc:
        :param in_doc:
        :return:
        """
        if in_doc.get("Credit", "").upper().startswith("AAP"):
            type_str = "AAP VIDEO" if in_doc["AssetType"] == "VIDEO" else "AAP PHOTOS"
            out_doc["byline"] = (
                titlecase(in_doc.get("Byline", "")) + "/" + type_str
                if in_doc.get("Byline")
                else type_str
            )
            if (
                in_doc.get("Source", "").upper().startswith("SUPPLIED")
                and in_doc["AssetType"] == "VIDEO"
            ):
                out_doc["byline"] = "SUPPLIED/" + in_doc.get("Byline", "")
        elif in_doc.get("Credit", "").upper().startswith("PR HANDOUT"):
            out_doc["byline"] = "HANDOUT/" + in_doc.get("Source", "")
        elif (
            in_doc.get("Credit", "").upper().startswith("SUPPLIED")
            and in_doc["AssetType"] == "VIDEO"
        ):
            out_doc["byline"] = "SUPPLIED/" + in_doc.get("Byline", "")
        else:
            out_doc["byline"] = in_doc.get("Credit", "").upper() + " PHOTO"

    async def find_async(self, resource, req, lookup):
        """
        Called to execute a search against the AAP Mulitmedia API. It attempts to translate the search request
        passed in req to a suitable form for a search request against the API. It parses the response into a
        suitable ElasticCursor, the front end will never know.
        :param resource:
        :param req:
        :param lookup:
        :return:
        """
        if self._headers is None:
            if not await self.__set_auth_cookie_async(self._app):
                raise SuperdeskApiError.internalError(
                    "Unable to log into the image archive"
                )

        url = get_config(str, "AAP_MM_SEARCH_URL") + "/Assets/search"
        query_keywords = "*"
        if "query" in req.get("query", {}).get("filtered", ""):
            query_keywords = req["query"]["filtered"]["query"]["query_string"]["query"]
            query_keywords = query_keywords.replace("slugline:", "objectname:")
            query_keywords = query_keywords.replace(
                "description_text:", "captionabstract:"
            )

        fields = {}
        query_filter = req.get("query", {}).get("bool", {}).get("filter", [])
        for criterion in query_filter:
            term = criterion.get("term")
            if term:
                if "type" in term:
                    fields["MediaTypes"] = [
                        self.map_types(key, False) for key in json.loads(term["type"])
                    ]
                elif "creditqcode" in term:
                    credits = json.loads(term["creditqcode"])
                    credit_values = [
                        k.get("value") for k in credits if k and "value" in k
                    ]
                    if credit_values:
                        fields["Credits"] = credit_values
                elif "category" in term:
                    categories = json.loads(term["category"])
                    cat_list = []
                    for cat in categories:
                        q_codes = [
                            code
                            for code, value in subject_codes.items()
                            if value == cat
                        ]
                        cat_list.extend(q_codes or [cat])
                    fields["Categories"] = cat_list

        for criterion in req.get("post_filter", {}).get("and", {}):
            # parse out the date range if possible
            if "range" in criterion:
                start = None
                end = None
                daterange = None
                if "firstcreated" in criterion.get("range", {}):
                    if "gte" in criterion["range"]["firstcreated"]:
                        start = criterion["range"]["firstcreated"]["gte"][0:10]
                    if "lte" in criterion["range"]["firstcreated"]:
                        end = criterion["range"]["firstcreated"]["lte"][0:10]
                # if there is a special start and no end it's one of the date buttons
                if start and not end:
                    if start == "now-24H":
                        daterange = {"Dates": ["[NOW/HOUR-24HOURS TO NOW]"]}
                    if start == "now-1w" or start == "now-7d":
                        daterange = {"Dates": ["[NOW/DAY-7DAYS TO NOW/DAY]"]}
                    if start == "now-30d":
                        daterange = {"Dates": ["[NOW/DAY-1MONTH TO NOW/DAY]"]}
                # we've got something but no daterange set above
                if (start or end) and not daterange:
                    daterange = {
                        "DateRange": [{"Start": start, "End": end}],
                        "DateCreatedFilter": "true",
                    }
                if daterange:
                    fields.update(daterange)

            if "terms" in criterion:
                if "type" in criterion.get("terms", {}):
                    fields.update(
                        {
                            "MediaTypes": [
                                self.map_types(key, False)
                                for key in criterion["terms"]["type"]
                            ]
                        }
                    )
                if "credit" in criterion.get("terms", {}):
                    fields.update({"Credits": criterion["terms"]["credit"]})
                if "anpa_category.name" in criterion.get("terms", {}):
                    cat_list = []
                    for cat in criterion["terms"]["anpa_category.name"]:
                        qcode = [
                            key for key, value in subject_codes.items() if value == cat
                        ]
                        if qcode:
                            for code in qcode:
                                cat_list.append(code)
                        else:
                            cat_list.append(cat)
                    fields.update({"Categories": cat_list})

        if (
            req.get("sort")
            and len(req.get("sort"))
            and list(req.get("sort")[0].items())[0][0] == "firstcreated"
        ):
            fields.update({"SortBy": list(req.get("sort")[0].items())[0][1]})

        size = int(req.get("size", "25")) if int(req.get("size", "25")) > 0 else 25
        query = {
            "Query": query_keywords,
            "pageSize": str(size),
            "pageNumber": str(int(req.get("from", "0")) // size + 1),
        }
        session = await self.http_session()
        response_data = None
        for _ in range(3):
            if self._headers is None and not await self.__set_auth_cookie_async(self._app):
                continue
            try:
                async with session.post(
                    url + "?" + urlencode(query),
                    data=json.dumps(fields),
                    headers=self._headers,
                ) as response:
                    if response.status // 100 not in {4, 5}:
                        response_data = await response.text()
                        break
            except Exception as ex:
                logger.exception(ex)
            self._headers = None
        else:
            raise SuperdeskApiError.internalError(
                "Unable to access the image archive"
            )

        hits = await self._parse_hits(json.loads(response_data))
        aggregations = self._parse_aggregations(hits)
        return ElasticAsyncEveCursor(
            docs=hits["docs"],
            hits={"hits": hits, "aggregations": aggregations},
        )

    def _get_dimension(self, value):
        try:
            return int(value)
        except (TypeError, ValueError):
            return None

    async def _parse_doc(self, doc: dict):
        new_doc = {
            "_id": doc["AssetId"],
            "guid": doc["AssetId"],
            "headline": doc["Title"],
            "description_text": doc["Description"],
            "archive_description": doc["Description"],
            "source": doc["Credit"],
        }
        if "Source" in doc:
            new_doc["original_source"] = (
                doc["Credit"] + "/" + str(doc.get("Source", ""))
            )
        else:
            new_doc["original_source"] = doc["Credit"]
        new_doc["versioncreated"] = self._datetime(doc["CreationDate"])
        new_doc["firstcreated"] = self._datetime(doc["CreationDate"])
        new_doc["pubstatus"] = "usable"
        # This must match the action
        new_doc["_type"] = "externalsource"
        # entry that the client can use to identify the fetch endpoint
        new_doc["fetch_endpoint"] = "search_providers_proxy"
        new_doc[ITEM_TYPE] = self.map_types(doc["AssetType"].lower())
        if doc["AssetType"] == "VIDEO":
            new_doc["state"] = "draft"
            try:
                purl = doc.get("Preview", {})[0].get("Href", "")
            except IndexError:
                logger.info(f"Missing preview for {doc['AssetId']}")
                new_doc["pubstatus"] = PUB_STATUS.HOLD
                new_doc["_fetchable"] = False
                purl = ""
            new_doc["renditions"] = {
                "original": {"href": purl, "mimetype": "video/mp4"},
                "thumbnail": {"href": doc.get("Layout", {}).get("Href")},
            }
        else:
            height = self._get_dimension(doc.get("OriginalImageHeight"))
            width = self._get_dimension(doc.get("OriginalImageWidth"))

            new_doc["renditions"] = {
                "viewImage": {"href": doc.get("Preview", doc.get("Layout"))["Href"]},
                "thumbnail": {"href": doc.get("Thumbnail", doc.get("Layout"))["Href"]},
                "original": {"href": doc.get("Preview", doc.get("Layout"))["Href"]},
                "baseImage": {"href": doc.get("Preview", doc.get("Layout"))["Href"]},
            }
            new_doc["pubstatus"] = PUB_STATUS.USABLE
            new_doc["state"] = "draft"
            if height and width:
                new_doc["renditions"]["original"]["height"] = height
                new_doc["renditions"]["original"]["width"] = width
                # The resolution of the image needs to be at least as large as the biggest crop
                crops = await get_resource_service("vocabularies").find_one_async(
                    req=None, _id="crop_sizes"
                )
                if crops:
                    for crop in crops.get("items"):
                        if height < crop.get("height") or width < crop.get("width"):
                            new_doc["pubstatus"] = PUB_STATUS.HOLD
                            new_doc["_fetchable"] = False
                            break
        new_doc["slugline"] = doc["Title"]
        self._set_byline(new_doc, doc)
        new_doc["ednote"] = doc["SpecialInstructions"]
        doc.clear()
        doc.update(new_doc)

    async def _parse_hits(self, hits):
        hits["docs"] = hits.pop("Assets")
        hits["total"] = hits.pop("Total")
        for doc in hits["docs"]:
            await self._parse_doc(doc)
        return hits

    def _parse_aggregation(self, aggregations, facet, aggregation, hits):
        """
        Converts the "facet" to the "aggregate" based on the FacetResults in hits returns the equivalent
        aggregation in aggregations
        :param aggregations:
        :param facet:
        :param aggregation:
        :param hits:
        :return:
        """
        if "FacetResults" in hits and facet in hits.get("FacetResults", {}):
            buckets = []
            name_set = set()
            for cat in hits.get("FacetResults", {}).get(facet, {}):
                if cat["DisplayName"] in name_set:
                    buckets.append(
                        {
                            "doc_count": cat["Count"],
                            "key": cat["DisplayName"] + "/" + cat["Name"],
                            "qcode": cat["Name"],
                        }
                    )

                elif facet == "MediaTypes":
                    buckets.append(
                        {
                            "doc_count": cat["Count"],
                            "key": self.map_types(cat["DisplayName"].lower()),
                            "qcode": cat["Name"],
                        }
                    )
                    name_set.add(cat["DisplayName"])
                else:
                    buckets.append(
                        {
                            "doc_count": cat["Count"],
                            "key": cat["DisplayName"],
                            "qcode": cat["Name"],
                        }
                    )
                    name_set.add(cat["DisplayName"])
            aggregations[aggregation] = {"buckets": buckets}

    def _parse_aggregation_dates(self, aggregations, hits):
        """
        Extract the date related facets and convert into aggregations
        :param aggregations:
        :param hits:
        :return:
        """
        if "FacetResults" in hits and "Dates" in hits.get("FacetResults", {}):
            for date in hits.get("FacetResults", {}).get("Dates", {}):
                if date["Name"] == "[NOW/HOUR-24HOURS TO NOW/HOUR]":
                    aggregations["day"] = {
                        "buckets": [{"doc_count": date["Count"], "key": date["Name"]}]
                    }
                if date["Name"] == "[NOW/DAY-7DAYS TO NOW/DAY]":
                    aggregations["week"] = {
                        "buckets": [{"doc_count": date["Count"], "key": date["Name"]}]
                    }
                if date["Name"] == "[NOW/DAY-1MONTH TO NOW/DAY]":
                    aggregations["month"] = {
                        "buckets": [{"doc_count": date["Count"], "key": date["Name"]}]
                    }

    def _parse_aggregations(self, hits):
        """
        Given the hits returned from the AAP Mulitmedia API it will convert them to the same format as the
        Aggregations returned from the superdesk search against Elastic
        :param hits:
        :return: The converted aggregations
        """
        aggregations = {}
        self._parse_aggregation(aggregations, "Categories", "category", hits)
        self._parse_aggregation(aggregations, "MediaTypes", "type", hits)
        self._parse_aggregation(aggregations, "Credits", "credit", hits)
        self._parse_aggregation_dates(aggregations, hits)
        hits.pop("FacetResults")
        return aggregations

    def _datetime(self, string):
        try:
            dt = datetime.datetime.strptime(
                string[0:19] + string[19:25].replace(":", ""), "%Y-%m-%dT%H:%M:%S%z"
            ).astimezone(pytz.utc)
        except Exception:
            dt = utcnow()
        return dt

    async def _get_resolutions_async(self, id):
        url = get_config(str, "AAP_MM_SEARCH_URL") + "/Assets/Resolutions"
        values = [id]
        headers = dict(self._headers)
        headers["Content-Type"] = "application/json"
        session = await self.http_session()
        async with session.post(url, headers=headers, json=values) as response:
            return json.loads(await response.text())

    def find_all(self, resource, max_results=1000):
        raise NotImplementedError

    def find_one(self, resource, req, **lookup):
        raise NotImplementedError

    async def find_one_raw_async(self, resource, _id):
        if self._headers is None:
            if not await self.__set_auth_cookie_async(self._app):
                raise SuperdeskApiError.internalError(
                    "Unable to log into the image archive"
                )

        search_url = get_config(str, "AAP_MM_SEARCH_URL")
        session = await self.http_session()
        url = search_url + "/Assets/{}".format(_id)
        async with session.get(url, headers=self._headers) as response:
            doc = json.loads(await response.text())
        await self._parse_doc(doc)
        if "fetch_endpoint" in doc:
            del doc["fetch_endpoint"]

        # Only if we have credentials can we download the original if the account has that privilege
        if self._username is not None and self._password is not None:
            resolutions = await self._get_resolutions_async(_id)
            if doc[ITEM_TYPE] == CONTENT_TYPE.PICTURE:
                if any(i["Name"] == "Original" for i in resolutions["Image"]):
                    url = search_url + "/Assets/{}/Original/download".format(_id)
                    mime_type = "image/jpeg"
                else:
                    raise FileNotFoundError
            elif doc[ITEM_TYPE] == CONTENT_TYPE.VIDEO:
                if any(v["Name"] == "Original" for v in resolutions["Video"]):
                    url = search_url + "/Assets/{}/Original/download".format(_id)
                    mime_type = doc.get("renditions").get("original").get("mimetype")
                else:
                    raise FileNotFoundError
            else:
                raise NotImplementedError
        else:
            if doc[ITEM_TYPE] == CONTENT_TYPE.VIDEO:
                mime_type = doc.get("renditions").get("original").get("mimetype")
            else:
                mime_type = "image/jpeg"
            url = doc["renditions"]["original"]["href"]

        async with session.get(url, headers=self._headers) as response:
            out = BytesIO(await response.read())

        file_name, content_type, metadata = process_file_from_stream(out, mime_type)

        # fix the orientation if the image is rotated
        if doc[ITEM_TYPE] == CONTENT_TYPE.PICTURE and metadata.get("orientation") in [
            "3",
            "6",
            "8",
        ]:
            out = self._fixorientation(out, content_type)

        file_id = None
        thumb_id = None

        # Save the url of the thubnail for the video
        video_thumbnail_url = (
            doc["renditions"]["thumbnail"]["href"]
            if doc[ITEM_TYPE] == CONTENT_TYPE.VIDEO
            else False
        )

        try:
            logger.debug("Going to save media file with %s " % file_name)
            out.seek(0)
            file_id = await self._app.media.put_async(
                out, filename=file_name, content_type=content_type, metadata=None
            )
            doc["mimetype"] = content_type
            # set the version created to now to bring it to the top of the desk, images can be quite old
            doc["versioncreated"] = utcnow()
            file_type = content_type.split("/")[0]
            rendition_spec = await get_renditions_spec_async(no_custom_crops=True)
            renditions = await create_renditions_in_celery(
                file_id,
                rendition_spec,
                file_type,
                delete_all_on_error=True,
                insert_metadata=False,
                content_type=content_type,
            )
            doc["renditions"] = renditions

            if video_thumbnail_url:
                async with session.get(video_thumbnail_url) as thumbnail_response:
                    thumb_out = BytesIO(await thumbnail_response.read())
                thumb_name, thumb_type, thumb_metadata = process_file_from_stream(
                    thumb_out, "image/jpeg"
                )
                thumb_out.seek(0)
                thumb_id = await self._app.media.put_async(
                    thumb_out,
                    filename=thumb_name,
                    content_type=thumb_type,
                    metadata=None,
                )
                thumb_url = self.url_for_media(thumb_id, thumb_type)

                doc["renditions"].update(
                    {
                        "thumbnail": {
                            "href": thumb_url,
                            "media": thumb_id,
                            "mimetype": thumb_type,
                        }
                    }
                )
        except Exception as io:
            logger.exception(io)
            if file_id:
                await self._app.media.delete_async(file_id)
            if thumb_id:
                await self._app.media.delete_async(thumb_id)

            raise SuperdeskApiError.internalError("Generating renditions failed")

        return doc

    async def fetch_file_async(self, href):
        if self._headers is None and not await self.__set_auth_cookie_async(self._app):
            raise SuperdeskApiError.internalError(
                "Unable to log into the image archive"
            )
        session = await self.http_session()
        async with session.get(href, headers=self._headers) as response:
            return BytesIO(await response.read())

    def url_for_media(self, media_id, mimetype=None):
        return url_for(
            "upload_raw.get_upload_as_data_uri",
            media_id=media_id,
            _external=True,
            _scheme=get_config(str, "URL_PROTOCOL"),
        )

    def _fixorientation(self, file_stream: BytesIO, content_type: str) -> BytesIO:
        """
        Given an image filestream with a none up-right orientation transpose it to correct the orientation
        :param file_stream:
        :return: stream
        """
        file_stream.seek(0)
        try:
            file_type, ext = content_type.split("/")
            img = Image.open(file_stream)
            img2 = ImageOps.exif_transpose(img)
            out_stream = BytesIO()
            img2.save(out_stream, ext)
            out_stream.seek(0)
            return out_stream
        except Exception as e:
            logger.exception(e)
            file_stream.seek(0)
            return file_stream

    def map_types(self, key, to_superdesk=True):
        """

        :param key:
        :param to_superdesk:
        :return:
        """
        aap_to_superdesk = {
            "image": "picture",
            "video": "video",
            "audio": "audio",
            "graphics": "graphic",
            "interactive": "interactive",
        }

        superdesk_to_aap = dict(reversed(item) for item in aap_to_superdesk.items())

        return (
            aap_to_superdesk.get(key, "Unknown")
            if to_superdesk
            else superdesk_to_aap.get(key, "Unknown")
        )
