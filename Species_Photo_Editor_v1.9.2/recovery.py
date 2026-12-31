"""Resolve blacklisted iNaturalist photo IDs without storing image data or metadata."""
from contextlib import closing
from dataclasses import dataclass, replace
from pathlib import Path
from urllib.parse import urlencode
from urllib.error import HTTPError
import sqlite3

from . import core, engine
from .rejections import STATE_PATH, entry_ids, photo_id

PAGE_SIZE = 200
PAGES_PER_SEARCH = 5
RANKED_LIMIT = 10_000


@dataclass(frozen=True)
class Cursor:
    curated: bool = False
    page: int = 1
    after: int | None = None
    exhausted: bool = False


@dataclass(frozen=True)
class SearchResult:
    photos: dict
    cursor: Cursor
    scanned: int = 0
    error: str = ''


def recovery_photo(raw, wanted):
    if not isinstance(raw, dict):
        return None
    try:
        photo = engine.normalize_observation_photo(raw)
        if not photo:
            return None
        identity = photo_id(photo['large_url'])
        if (not identity or identity not in wanted or
                (photo.get('id') is not None and str(photo['id']) != identity) or
                not engine.image_entry(photo, 'large')):
            return None
        return {**photo, 'id': identity}
    except (ValueError, TypeError, RuntimeError, AttributeError):
        return None


def recover_entry(photo, identity, size):
    photo = recovery_photo(photo, {identity})
    if photo:
        entry = engine.image_entry(photo, size)
        if entry and entry_ids(entry) == {identity}:
            return entry
    return None


def _collect_curated(taxon, wanted, client):
    client.stage = 'Recovering curated taxon photographs'
    try:
        result = client.get(f'https://api.inaturalist.org/v1/taxa/{taxon}')
    except HTTPError as error:
        if error.code == 404:
            return {}
        raise
    rows = result.get('results')
    if not isinstance(rows, list):
        raise RuntimeError('Invalid taxon response.')
    found = {}
    for row in rows:
        if str(row.get('id')) != taxon:
            continue
        for item in row.get('taxon_photos') or []:
            photo = recovery_photo(item.get('photo'), wanted)
            if photo:
                found[photo['id']] = photo
    return found


def _observations(taxon, cursor, client):
    if cursor.after is None:
        return engine.observation_page([taxon], cursor.page, client, PAGE_SIZE)
    client.stage = 'Searching observations by ID'
    params = {
        'taxon_id': taxon, 'quality_grade': 'research', 'photos': 'true',
        'photo_license': ','.join(sorted(engine.CC_LICENSES | {'cc0'})),
        'order_by': 'id', 'order': 'asc', 'per_page': PAGE_SIZE,
        'id_above': cursor.after,
    }
    return client.get(engine.OBS_URL + '?' + urlencode(params))


def search_batch(taxon, ids, cursor, cache_path=''):
    """Find exact IDs in curated photos and research-grade observation records.

    Search a bounded number of pages per request, resuming from the cursor.
    The rate-limit ledger is the only data written to disk.
    """
    taxon = str(taxon)
    wanted = {str(identity) for identity in ids if str(identity).isascii() and str(identity).isdigit()}
    found = {}
    scanned = 0
    if not wanted or cursor.exhausted:
        return SearchResult(found, cursor)
    path = Path(cache_path).expanduser() if cache_path else STATE_PATH
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path, timeout=30)) as db:
            client = engine.RateLimited(engine.Cache(db), 10000)
            if not cursor.curated:
                found.update(_collect_curated(taxon, wanted, client))
                cursor = replace(cursor, curated=True)
            for _ in range(PAGES_PER_SEARCH):
                if found.keys() >= wanted or cursor.exhausted:
                    break
                response = _observations(taxon, cursor, client)
                rows = response.get('results')
                if not isinstance(rows, list):
                    raise RuntimeError('Invalid observation response.')
                if cursor.after is not None:
                    identities = [row.get('id') for row in rows]
                    last = cursor.after
                    for identity in identities:
                        if not isinstance(identity, int) or identity <= last:
                            raise RuntimeError('iNaturalist did not honour observation ID pagination.')
                        last = identity
                    next_cursor = replace(cursor, after=last, exhausted=len(rows) < PAGE_SIZE)
                else:
                    total = response.get('total_results')
                    done = len(rows) < PAGE_SIZE or (
                        isinstance(total, int) and cursor.page * PAGE_SIZE >= total)
                    if not done and cursor.page * PAGE_SIZE >= RANKED_LIMIT:
                        next_cursor = replace(cursor, after=0)
                    else:
                        next_cursor = replace(cursor, page=cursor.page + 1, exhausted=done)
                # Explicit recovery ignores annotation/sex filters but keeps taxon,
                # research-grade and licence checks, matching exact photo IDs only.
                for photo in core.matching_observations(rows, taxon, frozenset(), 'Both'):
                    if photo['id'] in wanted:
                        found[photo['id']] = photo
                scanned += len(rows)
                cursor = next_cursor
    except Exception as error:
        return SearchResult(found, cursor, scanned, str(error))
    return SearchResult(found, cursor, scanned)
