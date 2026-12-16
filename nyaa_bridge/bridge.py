#!/usr/bin/env python3
"""Private manga companion for Nyaa Manga. Only use content you may access."""
import argparse
import concurrent.futures
import email.utils
import getpass
import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import shutil
import stat
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from collections import OrderedDict
from pathlib import Path, PurePosixPath
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

NYAA = 'https://nyaa.si'
RD = 'https://api.real-debrid.com/rest/1.0'
KITSU = 'https://kitsu.io/api/edge'
IMAGES = {'.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.png': 'image/png', '.webp': 'image/webp', '.gif': 'image/gif', '.avif': 'image/avif', '.bmp': 'image/bmp'}
ARCHIVES = {'.zip', '.cbz'}
MAX_DOWNLOAD = 384 * 1024 * 1024
MAX_PAGE = 32 * 1024 * 1024
MAX_PAGES = 1200
MAX_TORRENT = 12 * 1024 * 1024
MAX_SESSIONS = 4
SESSION_TTL = 2 * 3600

class BridgeError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def natural(text):
    return tuple((1, int(p)) if p.isdigit() else (0, p.casefold()) for p in re.split(r'(\d+)', str(text)))


def safe_path(path):
    if not isinstance(path, str) or not path or '\x00' in path or '\\' in path:
        raise BridgeError('Torrent contains an invalid file path.')
    path = path.lstrip('/')
    components = path.split('/')
    if any(p in ('', '.', '..') for p in components):
        raise BridgeError('Torrent contains an invalid file path.')
    return '/'.join(components)


def is_page(name):
    return PurePosixPath(name).suffix.lower() in IMAGES and not any(p.startswith('.') or p == '__MACOSX' for p in name.split('/'))


def allowed_host(url, hosts):
    try:
        u = urllib.parse.urlsplit(url)
        port = u.port
    except (TypeError, ValueError):
        return False
    return u.scheme == 'https' and not u.username and not u.password and port in (None, 443) and any(u.hostname == h or (h.startswith('.') and u.hostname and u.hostname.endswith(h)) for h in hosts)


class SafeRedirect(urllib.request.HTTPRedirectHandler):
    def __init__(self, hosts, authorization=False):
        self.hosts, self.authorization = hosts, authorization

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not allowed_host(newurl, self.hosts) or self.authorization:
            raise BridgeError('Upstream attempted an unexpected redirect.', 502)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def request(url, hosts, data=None, headers=None, max_bytes=4*1024*1024, output=None, timeout=25):
    if not allowed_host(url, hosts):
        raise BridgeError('Unexpected upstream address.', 502)
    h = {'User-Agent': 'NyaaMangaCompanion/0.1', 'Accept': '*/*', **(headers or {})}
    opener = urllib.request.build_opener(SafeRedirect(hosts, 'Authorization' in h))
    req = urllib.request.Request(url, data=data, headers=h)
    try:
        with opener.open(req, timeout=timeout) as response:
            size = response.headers.get('Content-Length')
            if size and size.isdigit() and int(size) > max_bytes:
                raise BridgeError('File exceeds the companion size limit.', 413)
            if output is None:
                body = response.read(max_bytes + 1)
                if len(body) > max_bytes:
                    raise BridgeError('Upstream response exceeds the size limit.', 413)
                return body
            with open(output, 'wb') as f:
                count = 0
                while True:
                    chunk = response.read(128 * 1024)
                    if not chunk:
                        break
                    count += len(chunk)
                    if count > max_bytes:
                        raise BridgeError('Download exceeds the companion size limit.', 413)
                    f.write(chunk)
            return count
    except urllib.error.HTTPError as e:
        if 'Authorization' in h and e.code in (401, 403):
            raise BridgeError('Real-Debrid rejected the request. Check your API token and account eligibility.', 502) from None
        raise BridgeError(f'Upstream returned HTTP {e.code}. Try again later or choose another authorized release.', 502) from None
    except (urllib.error.URLError, TimeoutError, OSError):
        raise BridgeError('Could not contact upstream service. Check your connection.', 502) from None


def json_data(raw):
    try:
        return json.loads(raw) if raw else {}
    except (ValueError, UnicodeError):
        raise BridgeError('Upstream returned invalid data.', 502) from None


def parse_rss(raw):
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        raise BridgeError('Nyaa returned an invalid feed or access was blocked.', 502) from None
    if root.tag != 'rss':
        raise BridgeError('Nyaa returned an unexpected feed.', 502)
    out, seen = [], set()
    for item in root.findall('./channel/item'):
        fields = {c.tag.rsplit('}', 1)[-1]: c.text or '' for c in item}
        guid = re.fullmatch(r'https://nyaa\.si/view/(\d+)', fields.get('guid', ''))
        if not guid or fields.get('categoryId') != '3_1' or guid[1] in seen:
            continue
        seen.add(guid[1])
        try:
            ts = int(email.utils.parsedate_to_datetime(fields.get('pubDate', '')).timestamp() * 1000)
        except (ValueError, TypeError, OverflowError):
            ts = 0
        seed = fields.get('seeders', '0')
        out.append({'id': guid[1], 'title': fields.get('title', 'Manga release')[:500], 'date': ts,
                    'seeds': int(seed) if seed.isdigit() else 0, 'size': fields.get('size', '')[:40],
                    'hash': fields.get('infoHash', '').lower(), 'cover': ''})
    return out


def parse_torrent(data):
    # Strict bounded bencode parser. Capture the raw INFO span for its BTIH.
    i = 0
    info_span = None
    nodes = 0
    def parse(depth=0):
        nonlocal i, info_span, nodes
        nodes += 1
        if depth > 30 or nodes > 250000 or i >= len(data):
            raise ValueError()
        token = data[i:i+1]
        if token == b'i':
            end = data.index(b'e', i+1)
            if end-i > 22:
                raise ValueError()
            result = int(data[i+1:end]); i = end+1
            return result
        if token in (b'd', b'l'):
            i += 1
            result = {} if token == b'd' else []
            while data[i:i+1] != b'e':
                if token == b'l':
                    result.append(parse(depth+1))
                else:
                    key = parse(depth+1)
                    if not isinstance(key, bytes) or key in result:
                        raise ValueError()
                    start = i
                    result[key] = parse(depth+1)
                    if depth == 0 and key == b'info':
                        info_span = (start, i)
            i += 1
            return result
        if token.isdigit():
            end = data.index(b':', i)
            if end-i > 10:
                raise ValueError()
            size = int(data[i:end]); i = end+1
            if size < 0 or i+size > len(data):
                raise ValueError()
            val = data[i:i+size]; i += size
            return val
        raise ValueError()
    try:
        root = parse()
        if i != len(data) or not info_span or not isinstance(root, dict):
            raise ValueError()
        info = root[b'info']
        if b'pieces' not in info:
            raise ValueError('Only BitTorrent v1/hybrid descriptors supported')
        name = safe_path(info.get(b'name.utf-8', info[b'name']).decode('utf-8'))
        files = []
        if b'files' in info:
            for file in info[b'files']:
                path = safe_path(name + '/' + '/'.join(x.decode('utf-8') for x in file.get(b'path.utf-8', file[b'path'])))
                size = file[b'length']
                if not isinstance(size, int) or size < 0:
                    raise ValueError()
                files.append((path, size))
        else:
            files = [(name, info[b'length'])]
            if not isinstance(files[0][1], int) or files[0][1] < 0:
                raise ValueError()
        if len(files) > 30000 or len({p for p, _ in files}) != len(files):
            raise ValueError()
        trackers = []
        candidates = [root.get(b'announce')] + [track for tier in root.get(b'announce-list', []) if isinstance(tier, list) for track in tier]
        for entry in candidates[:32]:
            if isinstance(entry, bytes):
                tracker = entry.decode('utf-8', errors='ignore')
                if re.fullmatch(r'(?:udp|https?)://[^\s]{1,500}', tracker) and tracker not in trackers:
                    trackers.append(tracker)
        return name, hashlib.sha1(data[info_span[0]:info_span[1]]).hexdigest(), files, trackers
    except (ValueError, TypeError, KeyError, AttributeError, IndexError, UnicodeError):
        raise BridgeError('Nyaa torrent descriptor is invalid or unsupported.', 502) from None


# Chapter labels are explicit: never divide an unlabelled volume by page count.
CH_MARK = r'(?<![A-Za-z0-9])(?:chapters?|chaps?|chs?|c)[\s._-]*'
CH_NUM = r'\d{1,5}(?:\.\d{1,3})?'
CH_RANGE = re.compile(CH_MARK + '(' + CH_NUM + r')\s*(?:[-–—~]|\bto\b)\s*(?:(?:chapters?|chaps?|chs?|c)[\s._-]*)?(' + CH_NUM + r')(?!\d|\.\d)', re.I)
CH_SINGLE = re.compile(CH_MARK + '(' + CH_NUM + r')(?![\d]|\.\d)', re.I)
MAX_RANGE = 250


def normal_chapter(value):
    left, _, right = str(value).partition('.')
    right = right.rstrip('0')
    return str(int(left)) + ('.'+right if right else '')


def named_range(name):
    matches = list(CH_RANGE.finditer(name))
    if len(matches) != 1: return None
    if any('.' in n for n in matches[0].groups()): return None
    lo, hi = map(int, matches[0].groups())
    if 0 <= lo < hi and hi-lo+1 <= MAX_RANGE: return lo, hi
    return None


def named_chapter(name):
    # Even unsupported or oversized ranges must not accidentally become single chapters.
    if CH_RANGE.search(name): return None
    values = {normal_chapter(match[1]) for match in CH_SINGLE.finditer(name)}
    return next(iter(values)) if len(values)==1 else None


def virtual_key(group_key, number):
    return hashlib.sha256((group_key+':chapter:'+number).encode()).hexdigest()[:16]


def chapter_index(names, group_name):
    """Index naturally sorted page names using explicit chapter markers in paths.

    For an explicitly named integer range, accept purely numeric *folders* only
    if they cover the entire range, unambiguously, with multiple pages each.
    Page filenames such as 001.jpg alone never identify a chapter.
    """
    declared = named_range(group_name)
    expected = {str(n) for n in range(declared[0],declared[1]+1)} if declared else set()
    found, numeric = {}, {}
    ambiguous = set()
    for i, name in enumerate(names):
        parts = PurePosixPath(name).parts
        labels = {v for part in parts[1:] for v in [named_chapter(PurePosixPath(part).stem if part==parts[-1] else part)] if v is not None}
        if declared and any(not declared[0] <= float(v) <= declared[1] for v in labels):
            ambiguous.add(i)
            continue
        if len(labels)==1:
            found.setdefault(next(iter(labels)),[]).append(i)
        elif labels:
            ambiguous.add(i)
        elif expected:
            # Only folders, or nested numbered archive names, never image basenames.
            candidates = set()
            for part in parts[1:-1]:
                stem = PurePosixPath(part).stem if PurePosixPath(part).suffix.lower() in ARCHIVES else part
                if re.fullmatch(r'\d{1,5}',stem): candidates.add(normal_chapter(stem))
            if len(candidates)==1 and next(iter(candidates)) in expected:
                numeric.setdefault(next(iter(candidates)),[]).append(i)
    if numeric and not ambiguous and set(found)|set(numeric)==expected and not set(found)&set(numeric) and all(len(v)>=2 for v in numeric.values()) and sum(map(len,found.values()))+sum(map(len,numeric.values()))==len(names):
        found.update(numeric)
    complete = bool(found) and sum(map(len,found.values()))==len(names) and (not expected or expected.issubset(found))
    return {'chapters':found, 'complete':complete}


def reading_entries(groups, indexed=None):
    indexed = indexed or {}
    entries = {}
    by_number = {}
    # Prefer separately packaged chapters over speculative range entries.
    def add(key, group_key, name, number=None, direct=False):
        if number is not None:
            previous = by_number.get(number)
            if previous and (previous[1] or not direct): return
            if previous: entries.pop(previous[0],None)
            by_number[number]=(key,direct)
        entries[key]={'name':name,'group':group_key,'chapter':None if direct else number}
    for key, group in groups.items():
        label=group['name']
        single=named_chapter(label)
        declared=named_range(label)
        if single is not None:
            add(key,key,'Chapter '+single,single,True)
            continue
        record=indexed.get(key)
        numbers=record['chapters'] if record is not None else ([str(n) for n in range(declared[0],declared[1]+1)] if declared else [])
        for number in numbers:
            add(virtual_key(key,number),key,'Chapter '+number,number)
        # Unknown volume contents stay accessible, and unsplittable or partial
        # bundles become accessible as a full archive after the first inspection.
        if (record is None and not declared) or (record is not None and not record['complete']):
            add(key,key,('Full archive: ' if record is not None else '')+label)
    return dict(sorted(entries.items(),key=lambda item:natural(item[1]['name'])))


def chapter_groups(files):
    groups = []
    loose = {}
    for name, size in files:
        path = PurePosixPath(name)
        if path.suffix.lower() in ARCHIVES:
            groups.append((path.stem, [(name, size)]))
        elif is_page(name):
            folder=path.parent
            for ancestor in path.parents:
                if named_chapter(ancestor.name) is not None:
                    folder=ancestor
                    break
            loose.setdefault(str(folder), []).append((name, size))
    for folder, paths in loose.items():
        groups.append((PurePosixPath(folder).name or 'Pages', sorted(paths, key=lambda a: natural(a[0]))))
    groups.sort(key=lambda a: natural(a[0]))
    out = {}
    for name, paths in groups:
        key = hashlib.sha256(json.dumps(paths, ensure_ascii=False).encode()).hexdigest()[:16]
        out[key] = {'name': name, 'files': paths, 'size': sum(s for _, s in paths)}
    return out


def rd_files(info, wanted):
    # Use exact full paths where possible, then a unique suffix for root-folder differences.
    files = [(safe_path(f['path']), f) for f in info.get('files', [])]
    chosen = []
    for path, size in wanted:
        hits = [f for p, f in files if p == path and f.get('bytes') == size]
        if not hits:
            hits = [f for p, f in files if (path.endswith('/'+p) or p.endswith('/'+path)) and f.get('bytes') == size]
        if len(hits) != 1 or not isinstance(hits[0].get('id'), int):
            raise BridgeError('Real-Debrid file listing did not uniquely match this chapter.')
        chosen.append(hits[0]['id'])
    if len(set(chosen)) != len(chosen):
        raise BridgeError('Ambiguous Real-Debrid file listing.')
    return chosen


def image_magic(path, ext):
    with open(path, 'rb') as f:
        h = f.read(16)
    if ext in ('.jpg', '.jpeg'): return h.startswith(b'\xff\xd8')
    if ext == '.png': return h.startswith(b'\x89PNG\r\n\x1a\n')
    if ext == '.gif': return h.startswith((b'GIF87a', b'GIF89a'))
    if ext == '.webp': return h.startswith(b'RIFF') and h[8:12] == b'WEBP'
    if ext == '.avif': return h[4:8] == b'ftyp' and h[8:12] in (b'avif', b'avis', b'mif1')
    if ext == '.bmp': return h.startswith(b'BM')
    return False


class Extractor:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.pages = []
        self.extracted = 0

    def copy(self, reader, target, limit):
        count = 0
        with open(target, 'wb') as f:
            while True:
                data = reader.read(128*1024)
                if not data: break
                count += len(data)
                self.extracted += len(data)
                if count > limit or self.extracted > MAX_DOWNLOAD * 2:
                    raise BridgeError('Archive exceeds the extraction limit.', 413)
                f.write(data)

    def add_page(self, source, name):
        ext = PurePosixPath(name).suffix.lower()
        if len(self.pages) >= MAX_PAGES or Path(source).stat().st_size > MAX_PAGE:
            raise BridgeError('Chapter exceeds the page limit.', 413)
        if not image_magic(source, ext):
            raise BridgeError('The downloaded file is not a supported manga image.')
        dest = self.directory / (str(len(self.pages)) + ext)
        shutil.move(source, dest)
        self.pages.append((name, dest))

    def extract(self, path, label, depth=0):
        if zipfile.is_zipfile(path):
            if depth > 2: raise BridgeError('Archive nesting exceeds the supported limit.')
            try:
                with zipfile.ZipFile(path) as z:
                    members = z.infolist()
                    if len(members) > 15000: raise BridgeError('Archive has too many entries.', 413)
                    for entry in sorted(members, key=lambda e: natural(e.filename)):
                        if entry.is_dir(): continue
                        # No archive member paths are used as filesystem targets.
                        name = safe_path(entry.filename)
                        if stat.S_ISLNK(entry.external_attr >> 16) or entry.flag_bits & 1: continue
                        ext = PurePosixPath(name).suffix.lower()
                        if not is_page(name) and ext not in ARCHIVES: continue
                        limit = MAX_PAGE if ext in IMAGES else MAX_DOWNLOAD
                        if entry.file_size > limit: raise BridgeError('Archive member exceeds the size limit.', 413)
                        temp = self.directory / ('part-' + secrets.token_hex(8))
                        try:
                            with z.open(entry) as f: self.copy(f, temp, limit)
                            if ext in IMAGES: self.add_page(temp, label+'/'+name)
                            else: self.extract(temp, label+'/'+name, depth+1)
                        finally:
                            temp.unlink(missing_ok=True)
            except (zipfile.BadZipFile, RuntimeError, NotImplementedError, OSError):
                raise BridgeError('ZIP/CBZ archive could not be read.') from None
        elif is_page(label):
            self.add_page(path, label)
        else:
            raise BridgeError('Unsupported archive. First release supports ZIP/CBZ and loose images only.')

    def named_result(self):
        if not self.pages: raise BridgeError('No readable manga images in the selected files.')
        return sorted(self.pages, key=lambda a: natural(a[0]))

    def result(self):
        return [file for _, file in self.named_result()]


# Windows/Android peer addresses are intentionally restricted to a local subnet
# or a private Tailscale/CGNAT peer. Never listen on all interfaces or a public IP.
def allowed_listen_ip(value):
    try: address=ipaddress.IPv4Address(value)
    except ipaddress.AddressValueError: return False
    return address==ipaddress.IPv4Address('127.0.0.1') or any(address in ipaddress.IPv4Network(network) for network in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16','100.64.0.0/10'))


def normalized_title(value):
    return re.sub(r'[^\w]+',' ',value.casefold().replace('_',' ')).strip()


def same_series(release_title, titles):
    # Strip front release-group tags only; require a title prefix followed by
    # chapter/volume/release syntax, not a sequel/spin-off subtitle.
    name=re.sub(r'^(?:\s*\[[^\]]{1,100}\])+\s*','',release_title)
    full=normalized_title(name)
    for title in titles:
        base=normalized_title(title)
        if not base or (len(base)<2): continue
        if full==base: return True
        if not full.startswith(base+' '): continue
        rest=full[len(base)+1:]
        if re.match(r'^(?:(?:chapters?|chaps?|chs?|c|volumes?|vols?|v)\s*\d|(?:complete|completed|digital|official|english|manga|cbz|zip|collection)\b)',rest): return True
    return False


def candidate_priority(item):
    match=CH_RANGE.search(item['title'])
    coverage=1
    if match:
        try: coverage=min(500,max(1,int(float(match[2]))-int(float(match[1]))+1))
        except ValueError: pass
    return (coverage,item.get('seeds',0),item.get('date',0))


def merge_series(records, indexes):
    """Keep one candidate per labeled chapter; prefer explicit single files.

    Only metadata is inspected here. Opening a chapter retains its original
    release ID and only then starts a Real-Debrid job.
    """
    winners={}
    for rid, meta in records:
        groups=meta['groups']
        entries=reading_entries(groups,{key:indexes[(rid,key)] for key in groups if (rid,key) in indexes})
        for key, entry in entries.items():
            if not re.fullmatch(r'Chapter \d+(?:\.\d+)?',entry['name']): continue
            number=entry['name'].split(' ',1)[1]
            group=groups[entry['group']]
            if not 0<group['size']<=MAX_DOWNLOAD: continue
            release=meta['release']
            verified=entry['chapter'] is None or (rid,entry['group']) in indexes
            rank=(entry['chapter'] is None,verified,-group['size'],release.get('seeds',0),release.get('date',0))
            current=winners.get(number)
            if current is None or rank>current[0]:
                winners[number]=(rank,{'name':'Chapter '+number,'url':f'nyaa:{rid}:{key}','dateUpload':str(release.get('date',0))})
    return [v[1] for n,v in sorted(winners.items(),key=lambda item:float(item[0]),reverse=True)]


class Companion:
    def __init__(self, token, cache):
        self.token, self.cache = token, Path(cache)
        self.metadata = OrderedDict()
        self.releases = OrderedDict()
        self.jobs = {}
        self.sessions = OrderedDict()
        self.indexes = OrderedDict()
        self.torrents = {}
        self.lock = threading.RLock()
        self.pool = concurrent.futures.ThreadPoolExecutor(max_workers=2)
        self.series_pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        self.series_jobs = OrderedDict()
        self.stop = threading.Event()

    def rd(self, path, fields=None):
        body = urllib.parse.urlencode(fields).encode() if fields is not None else None
        return json_data(request(RD+path, {'api.real-debrid.com'}, data=body, headers={'Authorization': 'Bearer '+self.token, 'Content-Type':'application/x-www-form-urlencoded'}))

    def nyaa_search(self, q, sort):
        params = {'page':'rss','c':'3_1','f':'0','q':q,'s':'seeders' if sort=='seeds' else 'id','o':'desc'}
        return parse_rss(request(NYAA+'/?'+urllib.parse.urlencode(params), {'nyaa.si'}))

    def kitsu_aliases(self, q):
        # Only use exact normalized title hits, not the first approximate API result.
        norm = lambda title: re.sub(r'[^\w]+', '', title.casefold())
        data = json_data(request(KITSU+'/manga?'+urllib.parse.urlencode({'filter[text]':q,'page[limit]':5}), {'kitsu.io'}))
        for record in data.get('data', []):
            attr = record.get('attributes', {})
            titles = [attr.get('canonicalTitle'), *attr.get('titles', {}).values(), *attr.get('abbreviatedTitles', [])]
            titles = list(dict.fromkeys(x for x in titles if isinstance(x,str) and x.strip()))
            if norm(q) in [norm(t) for t in titles]: return titles[:5], (attr.get('posterImage') or {}).get('medium', '')
        return [], ''

    def search(self, q, sort, aliases):
        entries = self.nyaa_search(q, sort)
        if not entries and q and aliases:
            try:
                titles, cover = self.kitsu_aliases(q)
                for title in titles:
                    if title.casefold() == q.casefold(): continue
                    entries = self.nyaa_search(title, sort)
                    if entries:
                        for r in entries: r['cover'] = cover if isinstance(cover,str) and cover.startswith('https://') else ''
                        break
            except BridgeError:
                pass  # Kitsu fallback is optional; direct lookup still works.
        entries.sort(key=lambda r: (r['seeds'],r['date']) if sort=='seeds' else (r['date'],), reverse=True)
        with self.lock:
            for r in entries:
                self.releases[r['id']] = r
            while len(self.releases)>500: self.releases.popitem(last=False)
        results=[{'name':r['title'],'link':'nyaa:'+r['id'],'imageUrl':r['cover'],'description':f"{r['size']} • {r['seeds']} seeders"} for r in entries]
        if q and entries:
            results.insert(0,{'name':q+' (Combined releases)','link':'series:'+urllib.parse.quote(q,safe=''),'imageUrl':'','description':'Combine identifiable chapters from matching release metadata.'})
        return {'list':results, 'hasNextPage':False}

    def index_series(self,q,aliases):
        titles=[q]; cover=''
        if aliases:
            try:
                alternates, cover=self.kitsu_aliases(q)
                titles=list(dict.fromkeys([q]+alternates))[:3]
            except BridgeError: pass
        feeds={}; failed=0
        for title in titles:
            if self.stop.is_set(): raise BridgeError('Companion stopped.')
            for sort in ('seeds','latest'):
                try:
                    for release in self.nyaa_search(title,sort):
                        if same_series(release['title'],titles): feeds[release['id']]=release
                except BridgeError: failed+=1
        if not feeds: raise BridgeError('No confident same-title matches found. Open an individual release from search instead.')
        choices=[]; seen=set()
        # Inspect broad chapter packs as well as recent and well-seeded results.
        for ordered,limit in [(sorted(feeds.values(),key=candidate_priority,reverse=True),18),(sorted(feeds.values(),key=lambda x:x['date'],reverse=True),10),(sorted(feeds.values(),key=lambda x:x['seeds'],reverse=True),8)]:
            count=0
            for release in ordered:
                if release['id'] in seen: continue
                seen.add(release['id']);choices.append(release);count+=1
                if count>=limit: break
        with self.lock:
            for release in choices: self.releases[release['id']]=release
            while len(self.releases)>500: self.releases.popitem(last=False)
        def inspect(release):
            if self.stop.is_set(): return None
            try:return release['id'],self.metadata_for(release['id'])
            except BridgeError:return None
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            records=list(pool.map(inspect,choices))
        good=[record for record in records if record is not None]
        if not good: raise BridgeError('Could not load matching release metadata. Try an individual release.')
        return {'records':good,'total':len(feeds),'inspected':len(choices),'failed':failed+len(records)-len(good),'cover':cover if isinstance(cover,str) and cover.startswith('https://') else ''}

    def series(self,q,aliases=True):
        if not q or len(q)>200: raise BridgeError('Invalid series title.')
        key=(q.casefold(),aliases)
        with self.lock:
            now=time.monotonic()
            record=self.series_jobs.get(key)
            if record and record[1].done() and now-record[0]>300:
                self.series_jobs.pop(key,None);record=None
            if record is None:
                if any(not job.done() for _,job in self.series_jobs.values()): raise BridgeError('Another chapter list is being indexed. Wait briefly and retry.',429)
                record=(now,self.series_pool.submit(self.index_series,q,aliases))
                self.series_jobs[key]=record
                while len(self.series_jobs)>8: self.series_jobs.popitem(last=False)
            job=record[1]
        try: result=job.result(timeout=7)
        except concurrent.futures.TimeoutError: return {'status':'pending'}
        except BridgeError:
            with self.lock: self.series_jobs.pop(key,None)
            raise
        except Exception:
            with self.lock: self.series_jobs.pop(key,None)
            raise BridgeError('Could not index releases. Try an individual release.',502) from None
        with self.lock: chapters=merge_series(result['records'],self.indexes)
        if not chapters: raise BridgeError('No individually identifiable chapters found. Choose a volume release and refresh it after indexing.')
        return {'status':'ready','name':q+' (Combined releases)','imageUrl':result['cover'],'description':f"Found {len(chapters)} identifiable chapters from {len(result['records'])} matching releases ({result['total']} candidates). Missing or unlabelled chapters are not fabricated; the search is bounded and not guaranteed complete. Open a chapter to prepare its selected archive.",'chapters':chapters}

    def metadata_for(self, rid):
        with self.lock:
            cached = self.metadata.get(rid)
        if cached: return cached
        name, digest, files, trackers = parse_torrent(request(NYAA+'/download/'+rid+'.torrent', {'nyaa.si'}, max_bytes=MAX_TORRENT))
        with self.lock:
            release = self.releases.get(rid, {})
            if release.get('hash') and digest != release['hash']:
                raise BridgeError('Torrent descriptor did not match the search result.')
            info = {'name':release.get('title',name), 'hash':digest,'trackers':trackers,'groups':chapter_groups(files),'release':release}
            self.metadata[rid]=info
            while len(self.metadata)>80: self.metadata.popitem(last=False)
        return info

    def details(self,rid):
        info = self.metadata_for(rid)
        groups=info['groups']
        if not groups:
            raise BridgeError('No ZIP/CBZ archives or loose images found. RAR/CBR/PDF are unsupported in 0.1.')
        release=info['release']
        with self.lock:
            indexed={key:self.indexes[(rid,key)] for key in groups if (rid,key) in self.indexes}
        entries=reading_entries(groups,indexed)
        return {'name':info['name'],'description':'Chapter-first release. Named chapter ranges are expanded; the companion verifies page boundaries when the archive is opened. Unlabelled volumes stay available as full archives. Refresh after an archive is prepared to see discovered chapters. Authorized content only.', 'imageUrl':release.get('cover',''),
                'chapters':[{'name':entry['name'],'url':f'nyaa:{rid}:{key}','dateUpload':str(release.get('date',0))} for key,entry in reversed(list(entries.items()))]}

    def cleanup(self):
        now=time.monotonic()
        for session, record in list(self.sessions.items()):
            if now-record['time']>SESSION_TTL or len(self.sessions)>MAX_SESSIONS:
                self.sessions.pop(session,None)
                shutil.rmtree(record['folder'],ignore_errors=True)
        for key, job in list(self.jobs.items()):
            if job.done() and job.exception() is None and job.result() not in self.sessions:
                self.jobs.pop(key,None)
        # Keep failed jobs until the reader receives the actual error. Bound stale failures.
        failures=[key for key, job in self.jobs.items() if job.done() and job.exception() is not None]
        for key in failures[:-32]: self.jobs.pop(key,None)

    def start(self,rid,key):
        meta=self.metadata_for(rid)
        with self.lock:
            indexed={g:self.indexes[(rid,g)] for g in meta['groups'] if (rid,g) in self.indexes}
            entry=reading_entries(meta['groups'],indexed).get(key)
            if entry is None: entry=reading_entries(meta['groups']).get(key)
            if entry is None and key in meta['groups']: entry={'group':key,'chapter':None}
            if entry is None: raise BridgeError('Chapter no longer exists. Refresh release details.')
            group_key=entry['group']
            chapter=entry['chapter']
            job_key=(rid,group_key)
            self.cleanup()
            job=self.jobs.get(job_key)
            if not job:
                if sum(not f.done() for f in self.jobs.values())>=2: raise BridgeError('Companion is busy preparing other chapters. Try again shortly.',429)
                job=self.pool.submit(self.prepare,rid,group_key)
                self.jobs[job_key]=job
        try: session=job.result(timeout=7)
        except concurrent.futures.TimeoutError: return {'status':'pending'}
        except BridgeError:
            with self.lock: self.jobs.pop(job_key,None)
            raise
        except Exception:
            with self.lock: self.jobs.pop(job_key,None)
            raise BridgeError('Companion could not prepare the chapter. Check the archive and try again.',502) from None
        with self.lock:
            rec=self.sessions.get(session)
            if not rec: raise BridgeError('Reader session expired. Reopen the chapter.')
            if chapter is None:
                indices=range(len(rec['pages']))
            else:
                indices=rec['index']['chapters'].get(chapter)
                if not indices:
                    raise BridgeError('This archive does not have verified pages for Chapter '+chapter+'. Refresh the chapter list to see identified chapters or the full archive.')
            rec['time']=time.monotonic()
            self.sessions.move_to_end(session)
            return {'status':'ready','pages':[f'/v1/page/{session}/{i}' for i in indices]}

    def prepare(self,rid,key):
        meta = self.metadata_for(rid)
        group = meta['groups'].get(key)
        if not group: raise BridgeError('Chapter no longer exists. Refresh release details.')
        if group['size']>MAX_DOWNLOAD: raise BridgeError('This volume exceeds the 384 MiB download limit. Choose a smaller release.',413)
        # Keep pending RD IDs for retries during this companion run. Never delete other user torrents.
        lookup=(meta['hash'],key)
        with self.lock: tid=self.torrents.get(lookup)
        if not tid:
            magnet='magnet:?xt=urn:btih:'+meta['hash']+''.join('&tr='+urllib.parse.quote(t,safe='') for t in meta['trackers'])
            added=self.rd('/torrents/addMagnet',{'magnet':magnet})
            tid=added.get('id')
            if not isinstance(tid,str) or not re.fullmatch(r'[A-Za-z0-9]+',tid): raise BridgeError('Real-Debrid did not return a torrent ID.',502)
            with self.lock: self.torrents[lookup]=tid
        selected=None
        deadline=time.monotonic()+15*60
        while time.monotonic()<deadline:
            info=self.rd('/torrents/info/'+tid)
            status=info.get('status')
            if status in ('magnet_error','error','virus','dead'):
                with self.lock: self.torrents.pop(lookup,None)
                raise BridgeError('Real-Debrid could not retrieve this torrent. Try a different authorized release.',502)
            if status=='waiting_files_selection' and selected is None:
                selected=rd_files(info,group['files'])
                self.rd('/torrents/selectFiles/'+tid,{'files':','.join(map(str,selected))})
            if status=='downloaded':
                expected=set(rd_files(info,group['files']))
                actual={f['id'] for f in info.get('files',[]) if f.get('selected') in (1,True)}
                if expected!=actual: raise BridgeError('Real-Debrid selected different files; refusing to show the wrong volume.')
                break
            if self.stop.wait(3): raise BridgeError('Companion stopped.')
        else: raise BridgeError('Real-Debrid is still downloading. Reopen later to retry the same transfer.',504)
        links=info.get('links',[])
        if not links or len(links)>MAX_PAGES: raise BridgeError('No supported file links returned by Real-Debrid.',502)
        session=secrets.token_hex(16)
        folder=self.cache/session
        folder.mkdir(mode=0o700)
        extractor=Extractor(folder)
        transferred=0
        try:
            for index, link in enumerate(links):
                if not isinstance(link,str) or not link.startswith('https://'): raise BridgeError('Unexpected Real-Debrid link.',502)
                unlocked=self.rd('/unrestrict/link',{'link':link})
                url=unlocked.get('download','')
                label=str(unlocked.get('filename') or 'download.zip').split('/')[-1]
                temp=folder/('download-'+str(index))
                transferred+=request(url,{'real-debrid.com','.real-debrid.com'},max_bytes=MAX_DOWNLOAD-transferred,output=temp,timeout=40)
                try: extractor.extract(temp,label)
                finally: temp.unlink(missing_ok=True)
            named=extractor.named_result()
            pages=[file for _,file in named]
            index=chapter_index([name for name,_ in named],group['name'])
            with self.lock:
                self.indexes[(rid,key)]=index
                self.indexes.move_to_end((rid,key))
                while len(self.indexes)>500: self.indexes.popitem(last=False)
                self.sessions[session]={'folder':folder,'pages':pages,'index':index,'time':time.monotonic()}
                self.cleanup()
            return session
        except Exception:
            shutil.rmtree(folder,ignore_errors=True)
            raise


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        # Do not log queries, credentials, or page access paths.
        pass

    def reply(self,data,status=200):
        raw=json.dumps(data,ensure_ascii=False).encode('utf-8')
        self.send_response(status); self.send_header('Content-Type','application/json; charset=utf-8')
        self.send_header('Content-Length',str(len(raw))); self.send_header('Cache-Control','no-store'); self.end_headers()
        self.wfile.write(raw)

    def auth(self):
        if self.headers.get('Origin') or self.headers.get('Host') not in self.server.allowed_hosts:
            raise BridgeError('This companion only accepts local application requests.',403)
        key=self.headers.get('X-Companion-Key','')
        if not key.isascii() or not hmac.compare_digest(key,self.server.key): raise BridgeError('Invalid companion access key.',401)

    def do_GET(self): self.handle_request('GET')
    def do_POST(self): self.handle_request('POST')

    def handle_request(self,method):
        try:
            self.auth()
            u=urllib.parse.urlsplit(self.path)
            if len(self.path)>4096: raise BridgeError('Request too long.',414)
            app=self.server.app
            if method=='GET' and u.path=='/v1/search':
                q=urllib.parse.parse_qs(u.query,keep_blank_values=True)
                query=q.get('q',[''])[0].strip()
                if len(query)>200: raise BridgeError('Search title is too long.')
                return self.reply(app.search(query,q.get('sort',['seeds'])[0],q.get('aliases',['yes'])[0]=='yes'))
            if method=='GET' and u.path=='/v1/series':
                q=urllib.parse.parse_qs(u.query,keep_blank_values=True)
                return self.reply(app.series(q.get('q',[''])[0].strip(),q.get('aliases',['yes'])[0]=='yes'))
            m=re.fullmatch(r'/v1/release/(\d{1,12})',u.path)
            if method=='GET' and m: return self.reply(app.details(m[1]))
            m=re.fullmatch(r'/v1/read/(\d{1,12})/([a-f0-9]{16})',u.path)
            if method=='POST' and m:
                length=int(self.headers.get('Content-Length','0'))
                if length<0 or length>1024: raise BridgeError('Invalid request body length.',413)
                self.rfile.read(length)
                return self.reply(app.start(m[1],m[2]))
            m=re.fullmatch(r'/v1/page/([a-f0-9]{32})/(\d{1,5})',u.path)
            if method=='GET' and m:
                with app.lock:
                    app.cleanup()
                    rec=app.sessions.get(m[1]); index=int(m[2])
                    if not rec or index>=len(rec['pages']): raise BridgeError('Reader session expired. Reopen the chapter.',404)
                    rec['time']=time.monotonic(); app.sessions.move_to_end(m[1]); file=rec['pages'][index]
                    raw=file.read_bytes()
                self.send_response(200); self.send_header('Content-Type',IMAGES[file.suffix]); self.send_header('Content-Length',str(len(raw))); self.send_header('Cache-Control','private, max-age=300'); self.end_headers(); self.wfile.write(raw); return
            if method=='GET' and u.path=='/v1/health': return self.reply({'status':'ok','version':'0.3.0'})
            raise BridgeError('Unknown route.',404)
        except BridgeError as e: self.reply({'error':str(e)},e.status)
        except (BrokenPipeError,ConnectionResetError): pass
        except Exception: self.reply({'error':'Companion request failed. Check input and try again.'},500)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port',type=int,default=8765)
    parser.add_argument('--listen',default='127.0.0.1',help='Bind to a specific private IPv4 address (loopback by default). Only use a trusted LAN or encrypted private VPN.')
    args=parser.parse_args()
    if not 1<=args.port<=65535: parser.error('Port must be between 1 and 65535.')
    if not allowed_listen_ip(args.listen): parser.error('Listen address must be 127.0.0.1 or a specific private IPv4 address. Do not expose this service publicly.')
    token=os.environ.get('RD_TOKEN') or getpass.getpass('Real-Debrid API token (private): ').strip()
    if not token or any(c.isspace() for c in token): parser.error('A valid nonempty API token is required.')
    key=os.environ.get('NYAA_COMPANION_KEY') or secrets.token_urlsafe(32)
    if not re.fullmatch(r'[A-Za-z0-9_-]{24,128}',key): parser.error('Companion access key must be 24–128 URL-safe characters.')
    with tempfile.TemporaryDirectory(prefix='nyaa-manga-') as cache:
        app=Companion(token,cache)
        server=ThreadingHTTPServer((args.listen,args.port),Handler)
        server.app=app; server.key=key
        server.allowed_hosts={f'{args.listen}:{args.port}'}
        if args.listen=='127.0.0.1': server.allowed_hosts.add(f'localhost:{args.port}')
        else: print('Private network mode: use a trusted Wi-Fi or encrypted VPN only. Do not forward this port publicly.',flush=True)
        print('Nyaa Manga companion is running. Keep this terminal open.',flush=True)
        print(f'Companion address: http://{args.listen}:{args.port}\nCompanion access key: {key}',flush=True)
        try: server.serve_forever()
        except KeyboardInterrupt: pass
        finally:
            server.server_close()
            # No persistent background process on stop; current RD transfers remain in the account.
            app.stop.set()
            app.pool.shutdown(wait=True,cancel_futures=True)
            app.series_pool.shutdown(wait=True,cancel_futures=True)

if __name__=='__main__': main()
