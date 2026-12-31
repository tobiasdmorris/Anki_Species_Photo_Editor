"""Pure gallery operations and research-grade candidate retrieval."""
from collections import Counter, defaultdict, deque
from heapq import heappop, heappush
from pathlib import Path
from dataclasses import dataclass
import re
import sqlite3
from urllib.parse import unquote, urlsplit
from urllib.request import Request, urlopen

from . import engine, filters
from .rejections import STATE_PATH, entry_sources, entry_ids, photo_id, rejected_ids

PAGE_SIZE = 50
QUICK_SEARCH_PAGES = 20
DISPLAY_SIZES = ('large', 'medium', 'small', 'original', 'thumb', 'square')
DEFAULT_REPLACEMENT_SIZES = DISPLAY_SIZES[:3]
SIZE_RE = re.compile(r'/(original|large|medium|small|thumb|square)(?=\.[^/?#]+(?:[?#]|$))')

def split_gallery(value):
    # The species template uses one image and attribution per ;; entry.
    if not value.strip():
        return []
    entries = value.split(';;')
    if any(len(entry_sources(entry)) != 1 for entry in entries):
        raise ValueError('Unsupported Images format: expected one image per ;; entry.')
    return entries

def entry_size(entry):
    sources = entry_sources(entry)
    match = SIZE_RE.search(sources[0]) if sources else None
    return match.group(1) if match else 'large'

def enabled_sizes(values):
    if not isinstance(values, (list, tuple)):
        return DEFAULT_REPLACEMENT_SIZES
    selected = tuple(size for size in DISPLAY_SIZES if size in values)
    return selected or DEFAULT_REPLACEMENT_SIZES


def replacement_size(entries, index, sizes):
    sizes = enabled_sizes(sizes)
    if index is not None:
        original = entry_size(entries[index])
        if original in sizes:
            return original
    position = len(entries) if index is None else index
    return sizes[position % len(sizes)]


def contributor_label(photo):
    return str(photo.get('attribution') or photo.get('contributor') or 'Unknown photographer')

def entry_credit(entry):
    parts = entry.split('|')
    return unquote(parts[1]) if len(parts) > 1 else ''

def make_replacement(entries, index, photo, size):
    entry = engine.image_entry(photo, size)
    if not entry:
        raise ValueError('Candidate does not have an eligible licence or attribution.')
    ids = entry_ids(entry)
    if not ids or ids & entry_ids(';;'.join(entries)):
        raise ValueError('Photograph is already in the gallery or has no usable photo ID.')
    result = list(entries)
    if index is None:
        result.append(entry)
    else:
        result[index] = entry
    return result

def matching_observations(rows, taxon, blocked=filters.DEFAULT, sex='Both'):
    for obs in rows:
        if obs.get('quality_grade') != 'research' or filters.excludes(obs, blocked, sex):
            continue
        info = obs.get('taxon') or {}
        lineage = {str(info.get('id')), *map(str, info.get('ancestor_ids') or [])}
        lineage.update(str(info.get('ancestry') or '').split('/'))
        if str(taxon) not in lineage:
            continue
        for raw in obs.get('photos') or []:
            photo = engine.normalize_observation_photo(raw)
            if not photo or not engine.image_entry(photo, 'large'):
                continue
            identity = photo_id(photo['large_url'])
            if not identity or (photo.get('id') is not None and str(photo['id']) != identity):
                continue
            photo.update(id=identity, contributor=engine.contributor_key(obs), observation_id=obs.get('id'))
            yield photo

def fetch_candidates(taxon, start_page, pages, cache_path, blocked=filters.DEFAULT, sex='Both'):
    path = Path(cache_path).expanduser() if cache_path else STATE_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=30)
    try:
        client = engine.RateLimited(engine.Cache(db), 10000)
        results = {}
        page = start_page
        exhausted = False
        for _ in range(pages):
            response = engine.observation_page([str(taxon)], page, client, PAGE_SIZE, filters.SEX.get(sex))
            rows = response['results']
            for photo in matching_observations(rows, taxon, blocked, sex):
                results.setdefault(photo['id'], photo)
            total = response.get('total_results')
            page += 1
            if len(rows) < PAGE_SIZE or isinstance(total, int) and (page - 1) * PAGE_SIZE >= total:
                exhausted = True
                break
        return results, page, exhausted
    finally:
        db.close()

def gallery_index(entries, url):
    if not url:
        return None
    exact = [i for i, entry in enumerate(entries) if url in entry_sources(entry)]
    if exact:
        return exact[0] if len(exact) == 1 else None
    identity = photo_id(url)
    matches = [i for i, entry in enumerate(entries) if identity and identity in entry_ids(entry)]
    return matches[0] if len(matches) == 1 else None


def top_ranked_candidate(taxon, entries, cache_path, blocked=filters.DEFAULT):
    """Use the same ranking as the gallery's first eligible observation page."""
    photos = {}
    page = 1
    for _ in range(QUICK_SEARCH_PAGES):
        found, page, exhausted = fetch_candidates(taxon, page, 1, cache_path, blocked)
        photos.update(found)
        ordered = rank_candidates(photos, entries, taxon)
        if ordered:
            return ordered[0]
        if exhausted:
            return None
    raise RuntimeError(
        f'No eligible alternative in the first {QUICK_SEARCH_PAGES * PAGE_SIZE:,} observations. '
        'Open Manage photographs to continue searching.'
    )


def rank_candidates(photos, entries, taxon, pending_rejections=(), pending_unblocks=()):
    existing = entry_ids(';;'.join(entries))
    blocked = (rejected_ids(taxon) - set(pending_unblocks)) | set(pending_rejections)
    counts = Counter(p.get('contributor') for key, p in photos.items() if key in existing)
    groups = defaultdict(list)
    for key, photo in photos.items():
        if key not in existing and key not in blocked:
            groups[photo.get('contributor')].append(photo)

    queues = {}
    heap = []
    for contributor, group in groups.items():
        queues[contributor] = deque(sorted(group, key=lambda p: (-engine.photo_area(p), str(p['id']))))
        photo = queues[contributor][0]
        heappush(heap, (contributor is None, counts[contributor],
                        -engine.photo_area(photo), str(photo['id']), contributor))
    ordered = []
    while heap:
        _, count, _, _, contributor = heappop(heap)
        queue = queues[contributor]
        ordered.append(queue.popleft())
        if queue:
            photo = queue[0]
            heappush(heap, (contributor is None, count + 1,
                            -engine.photo_area(photo), str(photo['id']), contributor))
    return ordered


def gallery_url(url, size):
    if not photo_id(url):
        return url
    parts = urlsplit(url)
    path = SIZE_RE.sub('/' + size, parts.path)
    return parts._replace(path=path).geturl()


def gallery_media_path(url, media_dir):
    if not media_dir:
        return None
    try:
        parts = urlsplit(url)
        if parts.scheme or parts.netloc or not parts.path:
            return None
        root = Path(media_dir).resolve()
        path = (root / unquote(parts.path)).resolve()
        if path.is_relative_to(root) and path.is_file():
            return path
    except (OSError, ValueError):
        pass
    return None


@dataclass(frozen=True)
class GalleryThumbnail:
    data: bytes
    area: int = 0
    basis: str = ''


def variant_area(photo, variant):
    dimensions = photo.get('original_dimensions') or {}
    try:
        width = int(dimensions.get('width'))
        height = int(dimensions.get('height'))
    except (AttributeError, TypeError, ValueError, OverflowError):
        return 0

    if width <= 0 or height <= 0:
        return 0

    limits = {
        'thumb': 100,
        'small': 240,
        'medium': 500,
        'large': 1024,
        'original': 2048,
    }

    if variant == 'square':
        return min(75, width, height) ** 2

    limit = limits.get(variant)
    if limit is None:
        return 0

    scale = min(1.0, limit / max(width, height))
    return round(width * scale) * round(height * scale)


def resolution_label(area):
    if not area:
        return 'Size unknown'
    return f'{area / 1_000_000:.2f} MP'


def image_dimensions(data):
    """Read image dimensions from a bounded header, without decoding pixels."""
    if len(data) >= 24 and data[:8] == b'\x89PNG\r\n\x1a\n':
        return int.from_bytes(data[16:20], 'big'), int.from_bytes(data[20:24], 'big')
    if len(data) >= 10 and data[:6] in (b'GIF87a', b'GIF89a'):
        return int.from_bytes(data[6:8], 'little'), int.from_bytes(data[8:10], 'little')
    if len(data) >= 30 and data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        kind = data[12:16]
        if kind == b'VP8X':
            return 1 + int.from_bytes(data[24:27], 'little'), 1 + int.from_bytes(data[27:30], 'little')
        if kind == b'VP8L' and data[20] == 0x2f:
            bits = int.from_bytes(data[21:25], 'little')
            return 1 + (bits & 0x3fff), 1 + ((bits >> 14) & 0x3fff)
        if kind == b'VP8 ' and data[23:26] == b'\x9d\x01\x2a':
            return int.from_bytes(data[26:28], 'little') & 0x3fff, int.from_bytes(data[28:30], 'little') & 0x3fff
    if data[:2] == b'\xff\xd8':
        i = 2
        while i + 4 <= len(data):
            if data[i] != 0xff:
                break
            while i < len(data) and data[i] == 0xff:
                i += 1
            if i == len(data):
                break
            marker = data[i]
            i += 1
            if marker in (0xd9, 0xda):
                break
            if marker == 0x01 or 0xd0 <= marker <= 0xd8:
                continue
            if i + 2 > len(data):
                break
            length = int.from_bytes(data[i:i + 2], 'big')
            if length < 2 or i + length > len(data):
                break
            if marker in (0xc0, 0xc1, 0xc2, 0xc3, 0xc5, 0xc6, 0xc7, 0xc9, 0xca, 0xcb, 0xcd, 0xce, 0xcf) and length >= 7:
                return int.from_bytes(data[i + 5:i + 7], 'big'), int.from_bytes(data[i + 3:i + 5], 'big')
            i += length
    return 0, 0


def pixel_area(data):
    width, height = image_dimensions(data)
    return width * height if width > 0 and height > 0 else 0


def cornell_url(url):
    try:
        parsed = urlsplit(url)
        return parsed if parsed.scheme == 'https' and parsed.hostname == 'cdn.download.ams.birds.cornell.edu' and re.fullmatch(r'/api/v[12]/asset/\d+/\d+', parsed.path) else None
    except ValueError:
        return None


def gallery_thumbnail_urls(url):
    if photo_id(url):
        return tuple(dict.fromkeys(gallery_url(url, size) for size in ('small', 'thumb')
                                   if SIZE_RE.search(urlsplit(url).path)))
    parsed = cornell_url(url)
    if parsed:
        size = min(320, int(parsed.path.rsplit('/', 1)[1]))
        return (parsed._replace(path=re.sub(r'/\d+$', f'/{size}', parsed.path)).geturl(),)
    try:
        parts = urlsplit(url)
        match = SIZE_RE.search(parts.path)
        if parts.scheme in ('http', 'https') and match and match.group(1) in ('small', 'thumb', 'square'):
            return (url,)
    except ValueError:
        pass
    return ()


def header_area(url):
    """Do not download the original image: read at most a 64 KiB HTTP range."""
    if not photo_id(url) and not cornell_url(url):
        return 0
    try:
        request = Request(url, headers={'User-Agent': 'SpeciesPhotoEditor/1.9',
                                       'Range': 'bytes=0-65535',
                                       'Accept-Encoding': 'identity'})
        with urlopen(request, timeout=5) as response:
            if response.status != 206 or not response.headers.get('Content-Type', '').startswith('image/'):
                return 0
            return pixel_area(response.read(65_536))
    except (OSError, ValueError):
        return 0


def gallery_thumbnail(url, media_dir):
    local = gallery_media_path(url, media_dir)
    if local is not None:
        try:
            with local.open('rb') as file:
                data = file.read(12_000_001)
                return GalleryThumbnail(data if len(data) <= 12_000_000 else b'', pixel_area(data), 'local')
        except OSError:
            return GalleryThumbnail(b'')
    data = b''
    for thumb in gallery_thumbnail_urls(url):
        data = image_bytes(thumb, existing_gallery=True)
        if data:
            break
    if photo_id(url) or cornell_url(url):
        area = header_area(url)
        return GalleryThumbnail(data, area, 'card' if area else '')
    return GalleryThumbnail(data)


def gallery_image_bytes(url, media_dir):
    return gallery_thumbnail(url, media_dir).data


def image_bytes(url, existing_gallery=False):
    try:
        parsed = urlsplit(url)
        remote = parsed.scheme in ('http', 'https') and bool(parsed.hostname)
    except ValueError:
        return b''
    if not remote or not (existing_gallery or photo_id(url) or cornell_url(url)):
        return b''
    try:
        with urlopen(Request(url, headers={'User-Agent': 'SpeciesPhotoEditor/1.9'}), timeout=10) as response:
            if not response.headers.get('Content-Type', '').startswith('image/'):
                return b''
            data = response.read(1_000_001)
            return data if len(data) <= 1_000_000 else b''
    except (OSError, ValueError):
        return b''


def candidate_thumbnail(photo):
    for size in ('small', 'thumb'):
        data = image_bytes(engine.photo_url(photo, size))
        if data:
            return data
    return b''
