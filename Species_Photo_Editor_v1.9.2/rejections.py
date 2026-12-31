"""Shared, per-taxon rejected iNaturalist photo IDs."""
from pathlib import Path
from sqlite3 import connect
import re
from html.parser import HTMLParser
from urllib.parse import urlsplit

STATE_PATH = Path.home() / '.anki-species-photos' / 'state.sqlite3'

class ImageParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.sources = []
    def handle_starttag(self, tag, attrs):
        if tag.lower() == 'img':
            src = dict(attrs).get('src')
            if src:
                self.sources.append(src)

def entry_sources(value):
    parser = ImageParser()
    parser.feed(value)
    return parser.sources

def photo_id(url):
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    host = (parts.hostname or '').lower()
    if not (host.endswith('.inaturalist.org') or host == 'inaturalist.org' or
            re.fullmatch(r'inaturalist-open-data\.s3(?:[.-][a-z0-9-]+)?\.amazonaws\.com', host) or
            host == 'static.inaturalist.org' or
            (host == 's3.amazonaws.com' and parts.path.startswith('/inaturalist-open-data/'))):
        return None
    match = re.search(r'/photos/(\d+)/', parts.path)
    return match.group(1) if match else None

def entry_ids(value):
    return {identity for src in entry_sources(value) if (identity := photo_id(src))}

def open_state():
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    db = connect(STATE_PATH, timeout=30)
    db.execute('CREATE TABLE IF NOT EXISTS rejected_photos (taxon TEXT, photo TEXT, PRIMARY KEY(taxon, photo))')
    db.commit()
    return db

def rejected_ids(taxon):
    db = open_state()
    try:
        return {row[0] for row in db.execute('SELECT photo FROM rejected_photos WHERE taxon=?', (str(taxon),))}
    finally:
        db.close()

def update_rejections(taxon, added=(), removed=()):
    db = open_state()
    try:
        with db:
            db.executemany('INSERT OR IGNORE INTO rejected_photos VALUES (?,?)',
                           [(str(taxon), str(p)) for p in added])
            db.executemany('DELETE FROM rejected_photos WHERE taxon=? AND photo=?',
                           [(str(taxon), str(p)) for p in removed])
    finally:
        db.close()


def record_rejections(taxon, ids):
    update_rejections(taxon, added=ids)


def clear_rejections(taxon):
    db = open_state()
    try:
        with db:
            db.execute('DELETE FROM rejected_photos WHERE taxon=?', (str(taxon),))
    finally:
        db.close()
