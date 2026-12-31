"""Ultimate Birds preparation for Anki Desktop. Paste in the Debug Console.
Add an iNaturalist ID field to the original Birds note type, then run this script.
Converts Images to the Species gallery format, updates the Birds templates to render it,
and fills blank iNaturalist IDs. The Birds note type and scheduling are retained.
"""
from __future__ import annotations

from contextlib import closing
from copy import deepcopy
from html.parser import HTMLParser
import re
import sqlite3
import time
from pathlib import Path
from urllib.parse import urlencode, quote, unquote

from html import unescape
import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

DAY = 86400


def request_json(url):
    headers = {'Accept':'application/json', 'User-Agent':'SpeciesPhotoEditor-BirdSetup/1.3'}
    with urlopen(Request(url, headers=headers), timeout=30) as response:
        return json.load(response)


def progress(message):
    if 'mw' in globals():
        mw.taskman.run_on_main(lambda: mw.progress.update(label=message))


class RequestLimit(RuntimeError):
    pass


class Cache:
    def __init__(self, db, days):
        self.db = db
        self.ttl = days * DAY
        db.executescript("""
            CREATE TABLE IF NOT EXISTS bird_names (name TEXT PRIMARY KEY, taxon TEXT NOT NULL, saved REAL NOT NULL);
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


def resolve_bird_name(name, client, cache):
    """Only accept a unique, active, exact scientific name within Aves."""
    key = name.casefold()
    row = cache.db.execute('SELECT taxon, saved FROM bird_names WHERE name=?', (key,)).fetchone()
    if row and cache.ttl > 0 and time.time() - row[1] <= cache.ttl:
        return row[0]
    client.stage = f'Matching bird: {name}'
    result = client.get('https://api.inaturalist.org/v1/taxa?' + urlencode({
        'q': name, 'taxon_id': 3, 'is_active': 'true', 'per_page': 100,
    }))
    rows = result.get('results')
    if not isinstance(rows, list):
        raise RuntimeError('Invalid bird taxon search response')
    # Never silently choose from a truncated set of possible matches.
    total = result.get('total_results')
    if isinstance(total, int) and total > len(rows):
        raise ValueError(f'Taxon search returned too many results for {name}')
    matches = set()
    for taxon in rows:
        ancestry = {str(x) for x in (taxon.get('ancestor_ids') or [])}
        ancestry.update(str(taxon.get('ancestry') or '').split('/'))
        if (str(taxon.get('name') or '').casefold() == key
                and taxon.get('rank') in ('species', 'subspecies')
                and taxon.get('is_active') is True
                and (taxon.get('iconic_taxon_name') == 'Aves' or '3' in ancestry)
                and re.fullmatch(r'[1-9][0-9]*', str(taxon.get('id')))):
            matches.add(str(taxon['id']))
    if len(matches) != 1:
        raise ValueError(f'No unique active exact iNaturalist bird match for {name}')
    taxon_id = matches.pop()
    with cache.db:
        cache.db.execute('INSERT OR REPLACE INTO bird_names VALUES (?,?,?)', (key, taxon_id, time.time()))
    return taxon_id


RANKS = ('species', 'subspecies')
PAGE_SIZE = 200
API = 'https://api.inaturalist.org/v1/taxa'


class BirdIndex:
    def __init__(self, cache):
        self.cache = cache
        self.db = cache.db
        self.db.executescript('''
            CREATE TABLE IF NOT EXISTS bird_index_v5 (
                id INTEGER PRIMARY KEY, name TEXT NOT NULL, rank TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS bird_index_v5_name ON bird_index_v5(name);
            CREATE TABLE IF NOT EXISTS bird_index_state_v5 (
                rank TEXT PRIMARY KEY, started REAL NOT NULL, cursor INTEGER NOT NULL,
                expected INTEGER, done INTEGER NOT NULL);
        ''')

    def reset(self, rank):
        with self.db:
            self.db.execute('DELETE FROM bird_index_v5 WHERE rank=?', (rank,))
            self.db.execute('INSERT OR REPLACE INTO bird_index_state_v5 VALUES (?,?,0,NULL,0)',
                            (rank, time.time()))

    def state(self, rank):
        return self.db.execute('SELECT started,cursor,expected,done FROM bird_index_state_v5 WHERE rank=?',
                               (rank,)).fetchone()

    def fresh(self, rank):
        state = self.state(rank)
        return bool(state and self.cache.ttl > 0 and time.time()-state[0] <= self.cache.ttl)

    def ready(self):
        return all(self.fresh(rank) and self.state(rank)[3] for rank in RANKS)

    def count(self, rank):
        return self.db.execute('SELECT COUNT(*) FROM bird_index_v5 WHERE rank=?', (rank,)).fetchone()[0]

    def build(self, client, refresh=False):
        for rank in RANKS:
            if refresh or not self.fresh(rank):
                self.reset(rank)
            _, cursor, expected, done = self.state(rank)
            if done:
                progress(f'{rank}: {self.count(rank):,} taxa already indexed.')
                continue
            count = self.count(rank)
            while True:
                client.stage = f'Indexing avian {rank}'
                params = {'taxon_id': 3, 'rank': rank, 'is_active': 'true',
                          'per_page': PAGE_SIZE, 'order_by': 'id', 'order': 'asc'}
                if cursor:
                    params['id_above'] = cursor
                result = client.get(API + '?' + urlencode(params))
                rows = result.get('results')
                total = result.get('total_results')
                if not isinstance(rows, list) or not isinstance(total, int) or total < 0:
                    raise RuntimeError('Invalid taxonomy response; index not marked complete.')
                if expected is None:
                    expected = total
                    if not expected:
                        raise RuntimeError(f'Unexpected empty {rank} taxonomy; index not marked complete.')
                if total != expected - count or len(rows) > total:
                    raise RuntimeError('Taxonomy index count changed or ID pagination was not honoured. '
                                       'Retry using individual name searches.')
                records = []
                last = cursor
                for taxon in rows:
                    identity = taxon.get('id')
                    name = taxon.get('name')
                    ancestry = {str(x) for x in taxon.get('ancestor_ids') or []}
                    ancestry.update(str(taxon.get('ancestry') or '').split('/'))
                    if (not isinstance(identity, int) or identity <= last or
                            not isinstance(name, str) or not name.strip() or
                            taxon.get('rank') != rank or taxon.get('is_active') is not True or
                            not (taxon.get('iconic_taxon_name') == 'Aves' or '3' in ancestry)):
                        raise RuntimeError('Unexpected taxon or sort order; index not marked complete. '
                                           'Retry using individual name searches.')
                    records.append((identity, name.casefold(), rank))
                    last = identity
                if not records and count != expected:
                    raise RuntimeError('Incomplete taxonomy page; index not marked complete.')
                count += len(records)
                done = int(count == expected)
                with self.db:
                    self.db.executemany('INSERT INTO bird_index_v5 VALUES (?,?,?)', records)
                    self.db.execute('UPDATE bird_index_state_v5 SET cursor=?,expected=?,done=? WHERE rank=?',
                                    (last, expected, done, rank))
                cursor = last
                progress(f'Index {rank}: {count:,}/{expected:,} taxa | API {client.requests:,}')
                if done:
                    break

    def lookup(self, name):
        rows = self.db.execute('SELECT id FROM bird_index_v5 WHERE name=?',
                               (name.casefold(),)).fetchall()
        if len(rows) != 1:
            raise ValueError(f'No unique active exact iNaturalist bird match for {name}')
        return str(rows[0][0])


def plain(value):
    return ' '.join(unescape(re.sub(r'<[^>]*>', '', value)).split())


# The original Birds gallery contains one div.img-w-txt per photograph.
# Its credit HTML is kept verbatim (URI-encoded); no licence is inferred.
class Node:
    def __init__(self, tag='', attrs=(), opening=''):
        self.tag, self.attrs, self.opening = tag, dict(attrs), opening
        self.children = []
        self.closing = ''

    def has_class(self, name):
        return name in (self.attrs.get('class') or '').split()

    def inner(self):
        return ''.join(n.render() if isinstance(n, Node) else n for n in self.children)

    def render(self):
        return self.opening + self.inner() + self.closing

    def descendants(self):
        for node in self.children:
            if isinstance(node, Node):
                yield node
                yield from node.descendants()


class GalleryParser(HTMLParser):
    VOID = frozenset('area base br col embed hr img input link meta param source track wbr'.split())

    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.root = Node()
        self.stack = [self.root]

    def handle_starttag(self, tag, attrs):
        node = Node(tag, attrs, self.get_starttag_text())
        self.stack[-1].children.append(node)
        if tag not in self.VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        if tag not in self.VOID:
            raise ValueError(f'Unexpected self-closing element: {tag}')
        self.stack[-1].children.append(Node(tag, attrs, self.get_starttag_text()))

    def handle_endtag(self, tag):
        if tag in self.VOID:
            return
        if len(self.stack) == 1 or self.stack[-1].tag != tag:
            raise ValueError(f'Unbalanced HTML at </{tag}>')
        self.stack.pop().closing = f'</{tag}>'

    def handle_data(self, data):
        self.stack[-1].children.append(data)

    def handle_entityref(self, name):
        self.handle_data(f'&{name};')

    def handle_charref(self, name):
        self.handle_data(f'&#{name};')

    def handle_comment(self, data):
        self.handle_data(f'<!--{data}-->')

    def handle_decl(self, decl):
        raise ValueError('Unexpected HTML declaration')


EMPTY_GALLERY = re.compile(r'(?:\s|<br\s*/?>|&nbsp;)*', re.I)


def species_gallery(value):
    if EMPTY_GALLERY.fullmatch(value):
        return True
    for entry in value.split(';;'):
        parts = entry.split('|')
        if (len(parts) != 3 or len(re.findall(r'<img\b', parts[0], re.I)) != 1
                or not re.fullmatch(r'[\w .-]*', unquote(parts[2]))):
            return False
    return True


def convert_gallery(value):
    if species_gallery(value):
        return value if not EMPTY_GALLERY.fullmatch(value) else ''
    parser = GalleryParser()
    parser.feed(value)
    parser.close()
    if len(parser.stack) != 1:
        raise ValueError('Unclosed gallery HTML')
    entries = []
    for block in parser.root.children:
        if isinstance(block, str) and not unescape(block).strip():
            continue
        if isinstance(block, Node) and block.tag == 'br':
            continue
        if not isinstance(block, Node) or block.tag != 'div' or not block.has_class('img-w-txt'):
            raise ValueError('Expected an img-w-txt wrapper')
        images = [n for n in block.descendants() if n.tag == 'img']
        credits = [n for n in block.descendants() if n.has_class('credit')]
        if len(images) != 1 or not images[0].attrs.get('src') or len(credits) > 1:
            raise ValueError('Expected one image and at most one credit per wrapper')

        def render(node):
            if not isinstance(node, Node):
                return node
            if node in credits:
                return ''
            return node.opening + ''.join(render(child) for child in node.children) + node.closing

        image_html = ''.join(render(child) for child in block.children).strip()
        if any(separator in text for text in (image_html, unescape(image_html))
               for separator in ('|', ';;')):
            raise ValueError('Image markup contains a gallery separator')
        credit = credits[0].inner() if credits else ''
        entries.append(f'{image_html}|{quote(credit, safe="")}|')
    if len(entries) != len(re.findall(r'<img\b', value, re.I)):
        raise ValueError('Image count differs after conversion')
    return ';;'.join(entries)


IMAGE_FIELD = re.compile(r'\{\{\s*Images\s*\}\}')
GALLERY_MARKER = '/* species-photo-editor-birds:v1 */'
SPECIES_SPLIT = re.compile(r'\.split\s*\(\s*(["\x27])\s*;;\s*\1\s*\)')


class TemplateLocations(HTMLParser):
    """Only adapt field occurrences in HTML text, never JS strings or attributes."""
    RAW = frozenset(('script', 'style', 'textarea', 'title', 'template', 'select'))

    def __init__(self, value):
        super().__init__(convert_charrefs=False)
        self.line_starts = [0, *(m.end() for m in re.finditer('\n', value))]
        self.raw = []
        self.fields = []
        self.feed(value)
        self.close()

    def handle_starttag(self, tag, attrs):
        if tag in self.RAW:
            self.raw.append(tag)

    def handle_startendtag(self, tag, attrs):
        pass

    def handle_endtag(self, tag):
        if self.raw and self.raw[-1] == tag:
            self.raw.pop()

    def handle_data(self, data):
        if self.raw:
            return
        line, column = self.getpos()
        offset = self.line_starts[line - 1] + column
        self.fields.extend((offset + m.start(), offset + m.end()) for m in IMAGE_FIELD.finditer(data))


# Restore the legacy DOM before the existing Birds scripts read it.
# On unconverted/skipped notes, pass the original HTML through unchanged.
CARD_DECODER = r'''<script id="__ID__-decoder">
/* species-photo-editor-birds:v1 */
(function () {
    var data = document.getElementById("__ID__");
    var decoder = document.getElementById("__ID__-decoder");
    if (!data) return;
    function decode(text) {
        try { return decodeURIComponent(text); }
        catch (_) { return text; }
    }
    var raw = data.innerHTML;
    var entries = raw.trim() ? raw.split(";;") : [];
    var fragment = document.createDocumentFragment();
    var valid = entries.every(function (entry) {
        var parts = entry.split("|");
        if (parts.length !== 3 || !/^[\w .-]*$/.test(decode(parts[2]))) return false;
        var item = document.createElement("div");
        item.className = "img-w-txt";
        item.innerHTML = parts[0];
        if (item.querySelectorAll("img").length !== 1) return false;
        if (!item.querySelector(".type")) {
            var type = document.createElement("div");
            type.className = "type";
            item.insertBefore(type, item.firstChild);
        }
        var credit = document.createElement("div");
        credit.className = "credit";
        var licence = decode(parts[2]).toLowerCase();
        credit.innerHTML = decode(parts[1]);
        if (/^cc-by(?:-(?:nc|nd|sa))*$/.test(licence) && credit.innerHTML) {
            var link = document.createElement("a");
            link.href = "https://creativecommons.org/licenses/" + licence.slice(3) + "/4.0/";
            link.textContent = "©";
            credit.insertBefore(document.createTextNode(" "), credit.firstChild);
            credit.insertBefore(link, credit.firstChild);
        }
        item.appendChild(credit);
        fragment.appendChild(item);
        return true;
    });
    data.replaceWith(valid ? fragment : data.content);
    if (decoder) decoder.remove();
})();
</script>'''


def adapt_template(value, prefix):
    if not IMAGE_FIELD.search(value):
        return value
    if GALLERY_MARKER in value or SPECIES_SPLIT.search(value):
        return value
    positions = TemplateLocations(value).fields
    if positions != [(m.start(), m.end()) for m in IMAGE_FIELD.finditer(value)]:
        raise ValueError(f'Unsupported Images field placement in {prefix}. No changes made.')
    for index, (start, end) in reversed(list(enumerate(positions))):
        identity = f'species-bird-gallery-{prefix}-{index}'
        field = value[start:end]
        replacement = (
            '{{#Images}}'
            + f'<template id="{identity}">{field}</template>'
            + CARD_DECODER.replace('__ID__', identity)
            + '{{/Images}}'
        )
        value = value[:start] + replacement + value[end:]
    return value


def adapt_templates(model):
    result = deepcopy(model)
    has_images = False
    for index, template in enumerate(result['tmpls']):
        for side in ('qfmt', 'afmt', 'bqfmt', 'bafmt'):
            value = template.get(side, '')
            if IMAGE_FIELD.search(value):
                has_images = True
                template[side] = adapt_template(value, f'{index}-{side}')
    if not has_images:
        raise ValueError('No direct Images field found in Birds templates. No changes made.')
    return result


def match_names(names, folder, individual=False):
    if not names:
        return {}
    with closing(sqlite3.connect(folder / 'bird_id_cache.sqlite3', timeout=30)) as db:
        cache = Cache(db, 7)
        client = RateLimited(cache, 10000)
        index = BirdIndex(cache)
        bulk = not individual and len(names) >= 200
        if bulk:
            index.build(client)
        matches = {}
        for i, name in enumerate(sorted(names), 1):
            try:
                matches[name] = index.lookup(name) if bulk else resolve_bird_name(name, client, cache)
            except ValueError as exc:
                if not str(exc).startswith(('No unique active', 'Taxon search returned too many')):
                    raise
                matches[name] = ''
            if i % 25 == 0 or i == len(names):
                progress(f'Matched or checked {i}/{len(names)} names')
    return matches


def prepare_birds(col, summary, individual=False):
    model = col.models.by_name('Birds')
    if model is None:
        raise ValueError('The original Birds note type was not found.')
    required = {'Scientific', 'Images', 'iNaturalist ID'}
    if not required.issubset(field['name'] for field in model['flds']):
        raise ValueError('The Birds note type needs Scientific, Images and iNaturalist ID fields.')

    ids = sorted(col.find_notes(f"mid:{model['id']}"))
    if not ids:
        raise ValueError('No notes use the Birds note type.')
    adapted = adapt_templates(model)
    pending = []
    skipped = []
    for index, nid in enumerate(ids, 1):
        note = col.get_note(nid)
        try:
            images = convert_gallery(note['Images'])
        except ValueError as error:
            skipped.append((nid, str(error)))
            continue
        pending.append((note, images, plain(note['Scientific']), plain(note['iNaturalist ID'])))
        if index % 500 == 0:
            progress(f'Checking galleries: {index:,}/{len(ids):,}')
    if not pending:
        raise ValueError('No supported Birds galleries found. No changes made.')

    names = {name for _, _, name, existing in pending if name and not existing}
    matches = match_names(names, Path(col.path).parent, individual)
    updated = []
    converted = filled = missing = invalid = 0
    for note, images, name, existing in pending:
        changed = False
        if note['Images'] != images:
            note['Images'] = images
            converted += 1
            changed = True
        if not existing:
            taxon = matches.get(name)
            if taxon and re.fullmatch(r'[1-9][0-9]*', taxon):
                note['iNaturalist ID'] = taxon
                filled += 1
                changed = True
            else:
                missing += 1
        elif not re.fullmatch(r'[1-9][0-9]*', existing):
            invalid += 1
        if changed:
            updated.append(note)

    templates_changed = adapted != model
    progress(f'Saving {len(updated):,} Birds notes…')
    if templates_changed or updated:
        undo = col.add_custom_undo_entry('Prepare Ultimate Birds')
        if templates_changed:
            col.models.update_dict(adapted)
        if updated:
            col.update_notes(updated)
        changes = col.merge_undo_entries(undo)
    else:
        changes = col.update_notes([])
    summary.update(converted=converted, filled=filled, missing=missing,
                   invalid=invalid, skipped=skipped, templates_changed=templates_changed)
    return changes


def start(window):
    from aqt.operations import CollectionOp
    from aqt.utils import askUser, showInfo, showWarning

    if not window.col or window.state not in ('deckBrowser', 'overview'):
        showWarning('Return to the deck list and close editing windows first.')
        return
    summary = {}

    def success(_changes):
        window.reset()
        message = (f"Converted {summary['converted']:,} galleries to Species format.\n"
                   f"Filled {summary['filled']:,} iNaturalist IDs.\n"
                   f"{summary['missing']:,} notes remain unmatched.")
        if summary['templates_changed']:
            message += "\nUpdated Birds card templates to render the new gallery format."
        if summary['skipped']:
            rows = summary['skipped']
            message += (f"\n\nSkipped {len(rows):,} unsupported galleries. First {min(20, len(rows))} note IDs:\n"
                        + "nid:" + ",".join(str(nid) for nid, _ in rows[:20]))
        if summary['invalid']:
            message += f"\n{summary['invalid']:,} nonempty invalid IDs were left unchanged."
        if summary['missing']:
            message += '\n\nFind unmatched notes in Browse: note:Birds "iNaturalist ID:"'
        showInfo(message)

    def failed(error):
        if isinstance(error, RuntimeError) and not isinstance(error, RequestLimit) and 'index' in str(error).lower():
            if askUser(f'{error}\n\nRetry using individual name searches? This may take several hours.'):
                run(True)
                return
        showWarning(f'Bird setup stopped.\n\n{error}')

    def run(individual=False):
        CollectionOp(parent=window, op=lambda col: prepare_birds(col, summary, individual)).success(
            success).failure(failed).run_in_background()

    run()


if 'mw' in globals():
    start(mw)
elif __name__ == '__main__':
    raise SystemExit('Paste this script into Anki Desktop’s Debug Console.')
