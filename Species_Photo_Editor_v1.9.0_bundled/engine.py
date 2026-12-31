"""iNaturalist observations and gallery entries for Species Photo Editor.

Image selection and field format follow Bjoe60/anki-animals (MIT):
https://github.com/Bjoe60/anki-animals/blob/main/src/images.py
"""
from __future__ import annotations

import html
import json
import re
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import Request, urlopen

DAY = 86400
OBS_URL = 'https://api.inaturalist.org/v1/observations'
CC_LICENSES = {'cc-by', 'cc-by-sa', 'cc-by-nc', 'cc-by-nc-sa', 'cc-by-nd', 'cc-by-nc-nd'}


def request_json(url):
    headers = {'Accept': 'application/json', 'User-Agent': 'SpeciesPhotoEditor/1.9'}
    with urlopen(Request(url, headers=headers), timeout=30) as response:
        return json.load(response)


def plain(value: str) -> str:
    return ' '.join(html.unescape(re.sub(r'<[^>]*>', '', value)).split())


class RequestLimit(RuntimeError):
    pass


class Cache:
    def __init__(self, db):
        self.db = db
        db.executescript("""
            CREATE TABLE IF NOT EXISTS api_requests (ts REAL NOT NULL);
            CREATE INDEX IF NOT EXISTS api_requests_ts ON api_requests(ts);
        """)

    def reserve_request(self, limit):
        # Reserve before sending, so retries and interrupted requests count too.
        self.db.execute('BEGIN IMMEDIATE')
        try:
            now = time.time()
            self.db.execute('DELETE FROM api_requests WHERE ts < ?', (now - DAY,))
            count, last = self.db.execute('SELECT COUNT(*), MAX(ts) FROM api_requests').fetchone()
            if count >= limit:
                raise RequestLimit(f'{limit:,} API requests in the last 24 hours; resume later.')
            if last is not None and now - last < 1.1:
                self.db.rollback()
                return 1.1 - (now - last)
            self.db.execute('INSERT INTO api_requests VALUES (?)', (now,))
            self.db.commit()
            return 0
        except BaseException:
            self.db.rollback()
            raise


class RateLimited:
    def __init__(self, cache, limit):
        self.cache = cache
        self.limit = limit
        self.requests = 0
        self.on_request = None
        self.stage = "Retrieving iNaturalist data"

    def get(self, url):
        for attempt in range(3):
            while delay := self.cache.reserve_request(self.limit):
                time.sleep(delay)
            self.requests += 1
            if self.on_request is not None:
                self.on_request(self.stage)
            try:
                return request_json(url)
            except HTTPError as error:
                if error.code == 429:
                    raise RequestLimit('iNaturalist HTTP 429; stop and resume later.') from error
                if error.code not in (500, 502, 503, 504) or attempt == 2:
                    raise
            except (URLError, TimeoutError):
                if attempt == 2:
                    raise
            time.sleep(2 ** (attempt + 1))


def normalize_observation_photo(photo: dict) -> dict | None:
    url = photo.get('url') or photo.get('large_url') or ''
    if not isinstance(url, str):
        return None
    parts = urlsplit(url)
    path, count = re.subn(
        r'/(?:original|large|medium|small|thumb|square)(?=\.[^/]+$)',
        '/large', parts.path
    )
    if not count:
        return None
    return {**photo, 'large_url': parts._replace(path=path).geturl()}


def observation_page(ids, page, client, page_size, sex_value=None):
    client.stage = f"Observations: {len(ids)} taxa, page {page}"
    params = {
        'taxon_id': ','.join(ids), 'quality_grade': 'research', 'photos': 'true',
        'photo_license': ','.join(sorted(CC_LICENSES | {'cc0'})),
        'order_by': 'votes', 'order': 'desc', 'per_page': page_size, 'page': page,
    }
    if sex_value:
        params.update(term_id=9, term_value_id=sex_value)
    result = client.get(OBS_URL + '?' + urlencode(params))
    if not isinstance(result.get('results'), list):
        raise RuntimeError('Invalid observations response')
    return result


def contributor_key(observation: dict) -> str | None:
    """Use the observation uploader, not the potentially ambiguous credit string."""
    user = observation.get('user') or {}
    if user.get('id') is not None:
        return f"id:{user['id']}"
    if user.get('login'):
        return f"login:{str(user['login']).casefold()}"
    return None


def photo_area(photo):
    """Original image pixel count; missing or invalid dimensions rank last."""
    dimensions = photo.get('original_dimensions') or {}
    if not isinstance(dimensions, dict):
        return 0
    try:
        width = int(dimensions.get('width', 0))
        height = int(dimensions.get('height', 0))
    except (TypeError, ValueError, OverflowError):
        return 0
    return width * height if width > 0 and height > 0 else 0


def photo_url(photo: dict, size: str) -> str:
    url = photo.get('large_url') or ''
    if size == 'large' or not url:
        return url
    parts = urlsplit(url)
    path, count = re.subn(r'/large(?=\.[^/]+$)', '/' + size, parts.path)
    if count != 1:
        raise RuntimeError(f'Cannot select {size} resolution for photo URL: {url}')
    return parts._replace(path=path).geturl()


def image_entry(photo: dict, size: str) -> str | None:
    license_code = str(photo.get('license_code') or '').lower()
    if license_code not in CC_LICENSES | {'cc0', 'pd'}:
        return None
    url = photo_url(photo, size)
    if urlsplit(url).scheme != 'https' or not urlsplit(url).netloc or any(x in url for x in ('|', ';;')):
        return None
    attribution = ''
    if license_code in CC_LICENSES:
        raw = str(photo.get('attribution') or '').strip()
        if not raw:
            return None
        # Keep the photographer name when iNaturalist's standard credit is present.
        match = re.search(r'\([c©]\)\s*(.+?)(?:[,，،]\s*|\s+)\s*(?:some rights reserved.*?CC BY|CC BY)', raw, re.I | re.S)
        attribution = (match.group(1).strip() if match else raw)
    credit = quote(html.escape(attribution, quote=True).replace('\xa0', '&nbsp;'), safe='')
    return f'<img src="{html.escape(url, quote=True)}">|{credit}|{quote(license_code, safe="")}'
