import html
import json
import re
import unicodedata
import urllib.parse

from yt_dlp.extractor.common import InfoExtractor
from yt_dlp.extractor.jwplatform import JWPlatformIE
from yt_dlp.utils import (
    determine_ext,
    js_to_json,
    unified_timestamp,
    url_or_none,
)


class TV2DKIE(InfoExtractor):
    IE_DESC = 'TV 2 regional stations (articles, episodes and series)'
    _VALID_URL = r'''(?x)
                    https?://
                        (?:www\.)?
                        (?:
                            tvsyd|
                            tv2ostjylland|
                            tvmidtvest|
                            tv2fyn|
                            tv2east|
                            tv2lorry|
                            tv2nord|
                            tv2kosmopol|
                            tv2bornholm
                        )\.dk/
                        (?:[^/?#]+/)*
                        (?P<id>[^/?\#&]+)
                    '''
    _TESTS = [{
        'url': 'https://www.tvsyd.dk/nyheder/28-10-2019/1930/1930-28-okt-2019?autoplay=1#player',
        'info_dict': {
            'id': 'sPp5z21q',
            'ext': 'mp4',
            'title': '19:30 - 28. okt. 2019',
            'description': '',
            'thumbnail': 'https://cdn.jwplayer.com/v2/media/sPp5z21q/poster.jpg?width=720',
            'timestamp': 1572287400,
            'upload_date': '20191028',
        },
    }, {
        'url': 'https://www.tv2lorry.dk/gadekamp/gadekamp-6-hoejhuse-i-koebenhavn',
        'info_dict': {
            'id': 'oD9cyq0m',
            'ext': 'mp4',
            'title': 'Gadekamp #6 - Højhuse i København',
            'description': '',
            'thumbnail': 'https://cdn.jwplayer.com/v2/media/oD9cyq0m/poster.jpg?width=720',
            'timestamp': 1635348600,
            'upload_date': '20211027',
        },
    }, {
        # series page, episodes under the series path
        'url': 'https://www.tvsyd.dk/det-politiet',
        'info_dict': {
            'id': 'det-politiet',
            'title': "Det' Politiet",
        },
        'playlist_mincount': 9,
    }, {
        # series page, season folders per year
        'url': 'https://www.tv2east.dk/nattevagt',
        'info_dict': {
            'id': 'nattevagt',
            'title': 'Nattevagt',
        },
        'playlist_mincount': 8,
    }, {
        # series page, episodes outside the series path + Livewire "Se flere"
        'url': 'https://www.tv2bornholm.dk/serier/rejsen-til-sagalandet',
        'info_dict': {
            'id': 'rejsen-til-sagalandet',
            'title': 'Rejsen til Sagalandet',
        },
        'playlist_mincount': 17,
    }, {
        'url': 'https://www.tv2kosmopol.dk/paa-rottejagt',
        'only_matching': True,
    }, {
        'url': 'https://www.tvmidtvest.dk/historien-om-vltj',
        'only_matching': True,
    }]

    _JWP_MEDIA_URL = 'https://cdn.jwplayer.com/v2/media/{}'
    _BORNHOLM_PLAY_URL = 'http://play.tv2bornholm.dk/?area=specifikTV&id={}'

    # Episode pages some sites link from series pages but host outside the series path
    _OUTSIDE_EPISODE_RES = (r'/area/specifiktv/id/\d+$',)

    _PART_RE = r'\(\s*(\d{1,3})\s*:\s*\d{1,3}\s*\)'                    # "(3:8)" = part 3 of 8
    _BARE_PART_RE = r'(?:^|\s)(\d{1,3})\s*:\s*\d{1,3}\s*(?:\|.*)?$'      # "Rejsen til Sagalandet 17:17"
    _EPISODE_WORD_RE = r'\b(?:Episode|Afsnit|Ep\.?)\s*(\d{1,3})\b'       # "Sæson 2025 · Episode 2 ..."

    _SITE_NAMES = (
        'tv2', 'tv 2', 'tvsyd', 'tv syd', 'tv midtvest', 'tv2 østjylland', 'tv2 fyn', 'tv2 east',
        'tv2 øst', 'tv2 lorry', 'tv2 nord', 'tv2 kosmopol', 'tv2 bornholm', 'tv2 regionerne')

    # Site furniture that must not end up in titles
    _META_RES = (
        r'\bSerie(?:r)?\b',
        r'\bProgram(?:mer)?\b',
        r'\b\d+\s*sæson(?:er)?\b',
        r'\b\d+\s*episode(?:r)?\b',
        r'\b\d+\s*afsnit\b',
        r'\bSæson\s*\d+\b',
        r'\bEpisode\s*\d+\b',
        r'\bAfsnit\s*\d+\b',
        r'\bEp\.?\s*\d+\b',
        r'\b\d+\s*(?:min|minutter|timer)\b\.?',
        r'\b\d{1,2}\.\s*\w+\.?\s*\d{4}\b',
        r'\b\d{1,2}[./-]\d{1,2}[./-]\d{2,4}\b',
        r'\bUdgivet\b(?:\s*d\.)?',
        r'\bVarighed\s*:?\s*(?:\d+\s*(?:t|timer|m|min|minutter|s|sek)\b\.?\s*)+',
        r'\bLæs (?:mere|mindre)\b',
        r'\bEpisode billede\b',
    )

    # ------------------------------------------------------------------ entry point

    def _real_extract(self, url):
        display_id = self._match_id(url)
        webpage = self._download_webpage(url, display_id)
        media_ids = self._find_player_ids(webpage)
        show = self._show_name(webpage) or ''

        if self._is_series_page(webpage) or (
                not media_ids and (self._episode_links(url, webpage)
                                   or (show and self._all_episode_links(url, webpage, show)))):
            return self._extract_series(url, display_id, webpage, show)

        if not media_ids:
            if bornholm_id := self._search_regex(r'/specifiktv/id/(\d+)', url, 'bornholm id', default=None):
                return self.url_result(self._BORNHOLM_PLAY_URL.format(bornholm_id), TV2DKBornholmPlayIE)
            self.raise_no_formats('No video players or episode links found on this page', expected=True)

        if len(media_ids) == 1:
            number, name = self._episode_info(url, webpage)
            info = {}
            if number is not None:
                series = self._series_name_for_episode(url)
                if series:
                    info = {
                        'series': series,
                        'season_number': 1,
                        'episode_number': number,
                        'episode': self._episode_name(name, series),
                    }
            return self.url_result(f'jwplatform:{media_ids[0]}', JWPlatformIE, url_transparent=True, **info)

        return self.playlist_from_matches(
            media_ids, display_id, getter=lambda x: f'jwplatform:{x}', ie=JWPlatformIE)

    # ------------------------------------------------------------------ series

    def _extract_series(self, url, display_id, webpage, show):
        series_url = url.split('?')[0].split('#')[0]
        show = show or display_id.replace('-', ' ').title()

        # Season selector: <a href="...?season=<uuid>">2026</a> / "Campingpladsen - Sæson 1"
        labels, season_ids = {}, []
        for m in re.finditer(
                r'''(?s)<a\b[^>]*href=["'][^"']*[?&](?:amp;)?season=([0-9a-fA-F-]{36})[^>]*>(.*?)</a>''', webpage):
            labels.setdefault(m.group(1), self._text(m.group(2)))
        for sid in re.findall(r'[?&](?:amp;)?season=([0-9a-fA-F-]{36})', webpage):
            if sid not in season_ids:
                season_ids.append(sid)

        year_of = {sid: int(y.group(0)) for sid in season_ids
                   if (y := re.search(r'\b(?:19|20)\d{2}\b', labels.get(sid, '')))}
        years_mode = bool(season_ids) and len(year_of) == len(season_ids)

        # An explicit "Sæson 2" label wins; years come after, oldest first; the rest keep site order
        explicit = {
            sid: int(m.group(1)) for sid in season_ids
            if (m := re.search(r'\b(?:Sæson|Season|Saeson|S)\s*\.?\s*(\d{1,2})\b', labels.get(sid, ''), re.I))}
        season_num = dict(explicit)
        next_no = max(explicit.values(), default=0) + 1
        rest = [sid for sid in season_ids if sid not in explicit]
        for sid in sorted((s for s in rest if s in year_of), key=lambda s: year_of[s]) + [
                s for s in rest if s not in year_of]:
            while next_no in season_num.values():
                next_no += 1
            season_num[sid] = next_no
            next_no += 1
        numbered = sorted(((season_num[sid], sid) for sid in season_ids))
        season_no_of_year = {year_of[sid]: season_num[sid] for sid in season_ids if sid in year_of} if years_mode else {}

        pages = [(0, webpage)]  # 0 = landing page ("Alle")
        for n, sid in numbered:
            pages.append((n, self._download_webpage(
                series_url, display_id, f'Downloading season {n} page', query={'season': sid})))

        # "Se flere" built with Livewire (statamic-endless): load every batch like the button does
        livewire_done = False
        for page_season, sid in (numbered or [(0, None)]):
            base = next(p for n, p in pages if n == page_season)
            page_url = series_url + (f'?season={sid}' if sid else '')
            for fragment in self._livewire_more(page_url, base, display_id):
                pages.append((page_season, fragment))
                livewire_done = True

        # Other "Se flere" lists: try ?page=2,3,... while new episode links keep appearing
        if not livewire_done:
            for page_season, sid in (numbered or [(0, None)]):
                base = next(p for n, p in pages if n == page_season)
                known = set(self._all_episode_links(series_url, base, show))
                for page_no in range(2, 30):
                    more = self._download_webpage(
                        series_url, display_id, f'Downloading page {page_no}', fatal=False,
                        query={'page': page_no, **({'season': sid} if sid else {})})
                    if not more:
                        break
                    new = set(self._all_episode_links(series_url, more, show)) - known
                    if not new:
                        break
                    known |= new
                    pages.append((page_season, more))

        found, cards, card_text = {}, {}, {}
        for page_season, page in pages:
            texts, windows = self._link_texts(series_url, page)
            for link in self._all_episode_links(series_url, page, show):
                if texts.get(link):
                    cards.setdefault(link, texts[link])
                if windows.get(link):
                    card_text.setdefault(link, windows[link])
                # With year seasons the /<year>/ folder decides the season ("Afspil" points elsewhere)
                if years_mode and (y := re.search(r'/((?:19|20)\d{2})/', urllib.parse.urlparse(link).path)):
                    season = season_no_of_year.get(int(y.group(1)))
                    if season is not None:
                        found.setdefault(link, season)
                elif len(season_ids) <= 1:
                    found.setdefault(link, 1)
                elif page_season > 0:
                    found.setdefault(link, page_season)

        by_season = {}
        for link, season in found.items():
            by_season.setdefault(season, []).append(link)

        entries = []
        for season_no in sorted(by_season):
            rows = []
            for link in by_season[season_no]:
                urlh = self._request_webpage(link, display_id, f'Checking {link}', fatal=False, expected_status=404)
                if not urlh or urlh.status == 404:
                    self.report_warning(f'{link} is gone from the site (404), skipping')
                    continue
                ep_page = self._webpage_read_content(urlh, link, display_id, fatal=False) or ''
                media_ids = self._find_player_ids(ep_page)
                target = f'jwplatform:{media_ids[0]}' if media_ids else None
                if not target and (bid := re.search(r'/specifiktv/id/(\d+)', link)):
                    target = self._BORNHOLM_PLAY_URL.format(bid.group(1))
                if not target:
                    self.report_warning(f'No video found for {link}, skipping')
                    continue

                number, name = self._episode_info(link, ep_page, card_text.get(link), cards.get(link))
                name = self._episode_name(name, show) or self._episode_name(self._card_name(cards.get(link)), show)
                rows.append({
                    'link': link, 'target': target, 'media_id': media_ids[0] if media_ids else None,
                    'number': number, 'name': name, 'page': ep_page,
                    'description': self._meta(ep_page, 'og:description'),
                })

            # No reliable numbers (or clashes): number by publish date, oldest first
            numbers = [r['number'] for r in rows]
            if None in numbers or len(set(numbers)) != len(numbers):
                rows.sort(key=lambda r: self._pubdate(r['page'], r['media_id'], display_id))
                for i, r in enumerate(rows, start=1):
                    r['number'] = i

            for r in sorted(rows, key=lambda r: r['number']):
                entries.append(self.url_result(
                    r['target'], JWPlatformIE if r['target'].startswith('jwplatform:') else TV2DKBornholmPlayIE,
                    url_transparent=True,
                    series=show,
                    season_number=season_no,
                    episode_number=r['number'],
                    episode=r['name'],
                    title=f'{show} S{season_no:02d}E{r["number"]:02d}' + (f' {r["name"]}' if r['name'] else ''),
                    **({'description': r['description']} if r['description'] else {})))

        if not entries:
            self.raise_no_formats(f'No episodes with video found on {series_url}', expected=True)
        return self.playlist_result(entries, display_id, show)

    def _livewire_more(self, page_url, page, display_id, max_rounds=30):
        snap = self._search_regex(
            r'wire:snapshot="([^"]*(?:statamic-endless|paginators|has_more_pages)[^"]*)"', page, 'snapshot', default=None)
        csrf = self._search_regex(
            r'livewireScriptConfig\s*=\s*\{[^}]*"csrf"\s*:\s*"([^"]+)"', page, 'csrf', default=None)
        if not snap or not csrf:
            return []
        more = re.search(r'"has_more_pages"\s*:\s*(true|false)', html.unescape(page))
        if more and more.group(1) == 'false':
            return []
        uri = self._search_regex(
            r'livewireScriptConfig\s*=\s*\{[^}]*"uri"\s*:\s*"([^"]+)"', page, 'uri', default='/livewire/update')
        update_url = urllib.parse.urljoin(page_url, uri.replace('\\/', '/'))
        snapshot = html.unescape(snap)

        fragments = []
        for i in range(max_rounds):
            resp = self._download_json(
                update_url, display_id, f'Loading more episodes ("Se flere" {i + 1})', fatal=False,
                data=json.dumps({
                    '_token': csrf,
                    'components': [{
                        'snapshot': snapshot,
                        'updates': {},
                        'calls': [{'path': '', 'method': 'trigger', 'params': []}],
                    }],
                }).encode(),
                headers={
                    'Content-Type': 'application/json',
                    'X-Livewire': '',
                    'X-CSRF-TOKEN': csrf,
                    'Referer': page_url,
                })
            try:
                component = resp['components'][0]
            except (TypeError, KeyError, IndexError):
                break
            snapshot = component.get('snapshot') or snapshot
            returns = (component.get('effects') or {}).get('returns') or []
            result = returns[0] if returns else None
            if not (isinstance(result, list) and len(result) >= 2 and result[0]):
                break
            fragments.append(result[0])
            if not ((result[1] or {}).get('paginate') or {}).get('has_more_pages'):
                break
        return fragments

    # ------------------------------------------------------------------ links and cards

    def _episode_links(self, series_url, page):
        """Links anywhere under the series path (skipping bare /<year> folders)."""
        base = urllib.parse.urlparse(series_url)
        series_path = base.path.rstrip('/')
        links = []
        for href in re.findall(r'''href\s*=\s*["']([^"']+)["']''', page):
            u = urllib.parse.urlparse(urllib.parse.urljoin(series_url, html.unescape(href)))
            if u.netloc.removeprefix('www.') != base.netloc.removeprefix('www.'):
                continue
            path = u.path.rstrip('/')
            if not path.startswith(series_path + '/'):
                continue
            last = path.rsplit('/', 1)[-1]
            if not last or re.fullmatch(r'\d{4}', last):
                continue
            clean = f'{u.scheme}://{u.netloc}{path}'
            if clean not in links:
                links.append(clean)
        return links

    @staticmethod
    def _slug_key(slug):
        """Loose slug comparison: bankroeveren == bankroveren == bankrøveren."""
        slug = unicodedata.normalize('NFKC', urllib.parse.unquote(slug or '')).casefold()
        for a, b in (('ø', 'o'), ('æ', 'ae'), ('å', 'aa'), ('oe', 'o'), ('ae', 'a'), ('aa', 'a')):
            slug = slug.replace(a, b)
        return re.sub(r'[^a-z0-9]+', '', slug)

    def _all_episode_links(self, series_url, page, show):
        """Links under the series path, plus known outside episode URLs whose card names the show."""
        links = self._episode_links(series_url, page)
        base = urllib.parse.urlparse(series_url)
        texts, windows = self._link_texts(series_url, page)

        # Pages whose path has the show's slug as a folder, e.g. /serier/granit-kidz ->
        # /granit-kidz/2026/db9plw5c, or /bankroeveren -> /bankroveren/bankroveren-13
        series_path = base.path.rstrip('/')
        slug = self._slug_key(series_path.rsplit('/', 1)[-1])
        for key in list(texts) + [k for k in windows if k not in texts]:
            u = urllib.parse.urlparse(key)
            path = u.path.rstrip('/')
            if (u.netloc.removeprefix('www.') != base.netloc.removeprefix('www.')
                    or not path or path == series_path or key in links):
                continue
            folders = [f for f in path.split('/')[:-1] if f]
            if slug and any(self._slug_key(f) == slug for f in folders):
                links.append(key)

        for key in list(windows) + [k for k in texts if k not in windows]:
            u = urllib.parse.urlparse(key)
            if u.netloc.removeprefix('www.') != base.netloc.removeprefix('www.') or key in links:
                continue
            if not any(re.search(rx, u.path) for rx in self._OUTSIDE_EPISODE_RES):
                continue
            if self._norm(show) in self._norm(f'{texts.get(key, "")} {windows.get(key, "")}'):
                links.append(key)
        if links or not show:
            return links

        # Last resort: any page on the same site whose card heading names the show
        # (some sites keep episodes under unrelated paths)
        series_path = base.path.rstrip('/')
        for key, title in texts.items():
            u = urllib.parse.urlparse(key)
            path = u.path.rstrip('/')
            if (u.netloc.removeprefix('www.') != base.netloc.removeprefix('www.')
                    or not path or path == series_path or key in links):
                continue
            if self._norm(show) in self._norm(title):
                links.append(key)
        return links

    def _link_texts(self, series_url, page):
        """(card title per URL, card text per URL). Titles prefer the first <h2>-<h4> near the link."""
        headings, texts, windows, inside_keys = {}, {}, {}, set()
        for m in re.finditer(r'''(?s)<a\b[^>]*href\s*=\s*["']([^"']+)["'][^>]*>(.*?)</a>''', page):
            u = urllib.parse.urlparse(urllib.parse.urljoin(series_url, html.unescape(m.group(1))))
            key = f'{u.scheme}://{u.netloc}{u.path.rstrip("/")}'
            text = self._text(m.group(2))
            if len(text) > len(texts.get(key, '')):
                texts[key] = text
            inside = re.search(r'(?s)<h[2-4]\b[^>]*>(.*?)</h[2-4]>', m.group(2))
            inside_title = self._text(inside.group(1)) if inside else ''
            if inside_title and len(inside_title) <= 80 and key not in inside_keys:
                # A heading inside the link is the card's own title: it beats a heading found after
                # an earlier link to the same page (e.g. a "Se seneste episode" button)
                inside_keys.add(key)
                headings[key] = inside_title
            # Text around every link to this page (button + card), for "(3:8)" markers and the show name
            nxt = re.search(
                r'''<a\b[^>]*href\s*=\s*["'](?![^"']*''' + re.escape(u.path.rstrip('/')) + ')', page[m.end():])
            end = m.end() + (nxt.start() if nxt and nxt.start() < 1500 else 1500)
            window = self._text(page[m.start():end])
            if window and window not in windows.get(key, ''):
                windows[key] = f'{windows.get(key, "")} {window}'.strip()
            if key not in headings:
                if h := re.search(r'(?s)<h[2-4]\b[^>]*>(.*?)</h[2-4]>', page[m.start():m.end() + 1500]):
                    if (title := self._text(h.group(1))) and len(title) <= 80:
                        headings[key] = title
        return {k: headings.get(k) or texts.get(k, '') for k in set(texts) | set(headings)}, windows

    # ------------------------------------------------------------------ players

    def _find_player_ids(self, page):
        """yt-dlp's original x-data lookup (inside <article> first), then other common forms."""
        article = re.search(r'(?s)<article\b.*?</article>', page)
        for space in ([article.group(0), page] if article else [page]):
            ids = []

            def add(value):
                if isinstance(value, str) and re.fullmatch(r'[A-Za-z0-9]{8}', value) and value not in ids:
                    ids.append(value)

            for raw in re.findall(r'x-data="(?:video_player|simple_player)\(({[^"]+})', space):
                data = self._parse_json(html.unescape(raw), None, transform_source=js_to_json, fatal=False)
                if isinstance(data, dict):
                    for key in ('jwpMediaId', 'videoId', 'mediaId'):
                        add(data.get(key))

            if not ids:
                text = html.unescape(space)
                for m in re.finditer(
                        r'''["']?(?:jwpMediaId|jwp_media_id|videoId|mediaId|mediaid)["']?\s*[:=]\s*["']([A-Za-z0-9]{8})["']''',
                        text):
                    add(m.group(1))
                for m in re.finditer(
                        r'(?:cdn\.jwplayer\.com|content\.jwplatform\.com)/(?:v2/media|manifests|videos|previews|thumbs)/([A-Za-z0-9]{8})',
                        text):
                    add(m.group(1))
                for m in re.finditer(r'data-(?:media-?id|jwp-?id|video-?id)="([A-Za-z0-9]{8})"', space):
                    add(m.group(1))
            if ids:
                return ids
        return []

    def _pubdate(self, page, media_id, display_id):
        for key in ('article:published_time', 'datePublished', 'og:published_time'):
            if ts := unified_timestamp(self._meta(page, key)):
                return ts
        if ts := unified_timestamp(self._search_regex(
                r'"datePublished"\s*:\s*"([^"]+)"', page, 'date published', default=None)):
            return ts
        if media_id:
            media = self._download_json(
                self._JWP_MEDIA_URL.format(media_id), display_id, 'Downloading JW Player metadata', fatal=False)
            try:
                return float(media['playlist'][0].get('pubdate') or 0)
            except (TypeError, KeyError, IndexError):
                pass
        return 0

    # ------------------------------------------------------------------ names and numbers

    @staticmethod
    def _text(fragment):
        return re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', fragment or ''))).strip()

    @staticmethod
    def _meta(page, name):
        for tag in re.findall(r'<meta\b[^>]*>', page, flags=re.I):
            attrs = {
                k.lower(): html.unescape(v1 or v2)
                for k, v1, v2 in re.findall(r'''([\w:-]+)\s*=\s*(?:"([^"]*)"|'([^']*)')''', tag)}
            if any(attrs.get(k, '').lower() == name.lower() for k in ('name', 'property', 'itemprop', 'id')):
                if attrs.get('content'):
                    return attrs['content']
        return None

    def _is_series_page(self, page):
        return any((self._meta(page, key) or '').lower() == 'series'
                   for key in ('meta-cms-collection', 'cms-collection'))

    @staticmethod
    def _page_title(page):
        m = re.search(r'(?s)<title[^>]*>(.*?)</title>', page)
        parts = [p.strip() for p in (html.unescape(m.group(1)).strip() if m else '').split('|')]
        return ' | '.join(parts[:-1] if len(parts) > 1 else parts)

    def _clean_label(self, text):
        if not text:
            return ''
        for pattern in self._META_RES:
            text = re.sub(pattern, ' ', text, flags=re.I)
        text = re.sub(r'(?:\s*[·•|]\s*)+', ' · ', text)
        return re.sub(r'\s{2,}', ' ', text).strip(' ·•|-–:')

    def _is_site_name(self, text):
        t = text.strip().lower()
        return not t or t in self._SITE_NAMES or (t.startswith(('tv2 ', 'tv 2 ')) and len(t.split()) <= 3)

    def _h1_raw(self, page):
        m = re.search(r'(?s)<h1\b[^>]*>(.*?)</h1>', page)
        return self._text(m.group(1)) or None if m else None

    def _h1(self, page):
        m = re.search(r'(?s)<h1\b[^>]*>(.*?)</h1>', page)
        if not m:
            return None
        chunks = [self._text(c) for c in re.split(r'<[^>]+>', m.group(1))]
        return self._clean_label(' '.join(c for c in chunks if c and self._clean_label(c))) or None

    def _show_name(self, page):
        for candidate in (self._h1(page), self._meta(page, 'og:title'), self._page_title(page)):
            if candidate:
                name = self._clean_label(candidate.split('|')[0])
                if name and not self._is_site_name(name):
                    return name
        return None

    def _strip_part(self, text):
        text = re.sub(self._PART_RE, '', text or '')
        text = re.sub(r'\s+\d{1,3}\s*:\s*\d{1,3}\s*$', '', text)
        return re.sub(r'\s{2,}', ' ', text).strip(' -|·')

    def _episode_info(self, link, page, card_text=None, card_title=None):
        """(episode number or None, raw episode name)."""
        title = self._page_title(page)
        if m := re.match(r'^\s*(\d+)\s*:\s*\d+\s*\|\s*(.+)$', title):  # "1:9 | Name"
            return int(m.group(1)), self._strip_part(m.group(2))

        heads = [h for h in (self._h1(page), self._meta(page, 'og:title'), title) if h]
        raw_heads = [h for h in (self._h1_raw(page), self._meta(page, 'og:title'), title) if h]
        descs = [self._meta(page, 'og:description'), self._meta(page, 'description'), card_text]

        number = None
        for texts, pattern in ((raw_heads, self._PART_RE), (raw_heads, self._EPISODE_WORD_RE),
                               (raw_heads, self._BARE_PART_RE), (descs, self._PART_RE),
                               (descs, r'\bAfsnit\s*(\d{1,3})\b')):
            for text in texts:
                if text and (m := re.search(pattern, text, re.I)):
                    number = int(m.group(1))
                    break
            if number is not None:
                break
        if number is None and card_title and (m := re.match(r'\s*(\d{1,3})\.\s+\S', card_title)):
            number = int(m.group(1))  # card heading "1. Bankrøveren (1)"
        if number is None:
            slug = link.rstrip('/').rsplit('/', 1)[-1].lower()
            if m := re.search(r'(?:^|-)(?:e|ep|afsnit-?)(\d{1,3})(?:-|$)', slug):
                number = int(m.group(1))

        name = next((self._strip_part(h.split('|')[0]) for h in heads
                     if not self._is_site_name(h.split('|')[0])), None)
        return number, name or None

    @staticmethod
    def _norm(text):
        return unicodedata.normalize('NFKC', text or '').casefold()

    def _episode_name(self, name, show):
        """Drop labels, part markers and a leading show name; None when nothing real is left."""
        name = re.sub(r'^\s*\d{1,3}\.\s+', '', self._clean_label(self._strip_part(name or '')))
        name = unicodedata.normalize('NFKC', name)
        if show and self._norm(name).startswith(self._norm(show)):
            name = name[len(unicodedata.normalize('NFKC', show)):].strip(' ·•|-–:')
        name = self._clean_label(self._strip_part(name))
        if not name or re.fullmatch(r'[\d\s:./()-]*', name) or (show and self._norm(name) == self._norm(show)) \
                or self._is_site_name(name):
            return None
        return name

    def _card_name(self, text):
        if not text:
            return None
        text = re.sub(r'\(\s*\d+\s*:\s*\d+\s*\)', '', text)
        text = re.split(
            r'\s(?:\d{1,2}\.\s*\w+\.?\s*\d{4}|\d{1,2}[./-]\d{1,2}[./-]\d{2,4}|\d+\s*min\b|Udgivet\b|Læs mere\b)',
            text)[0]
        text = self._clean_label(re.sub(r'^(?:Episode billede\s*)+', '', text))
        return text if 0 < len(text) <= 80 and text.lower() not in ('afspil', 'play', 'play-fill') else None

    def _series_name_for_episode(self, url):
        """Show name from the first path segment's page, for single episode links."""
        u = urllib.parse.urlparse(url)
        segments = [s for s in u.path.split('/') if s]
        if len(segments) < 2:
            return None
        series_url = f'{u.scheme}://{u.netloc}/{segments[0]}'
        page = self._download_webpage(series_url, segments[0], 'Downloading series page', fatal=False)
        if page and (self._is_series_page(page) or self._episode_links(series_url, page)):
            return self._show_name(page)
        return None


class TV2DKBornholmPlayIE(InfoExtractor):
    _VALID_URL = r'https?://play\.tv2bornholm\.dk/\?.*?\bid=(?P<id>\d+)'
    _TEST = {
        'url': 'http://play.tv2bornholm.dk/?area=specifikTV&id=781021',
        'info_dict': {
            'id': '781021',
            'ext': 'mp4',
            'title': '12Nyheder-27.11.19',
        },
        'params': {
            'skip_download': True,
        },
    }

    def _real_extract(self, url):
        video_id = self._match_id(url)

        video = self._download_json(
            'https://play.tv2bornholm.dk/controls/AJAX.aspx/specifikVideo', video_id,
            data=json.dumps({
                'playlist_id': video_id,
                'serienavn': '',
            }).encode(), headers={
                'X-Requested-With': 'XMLHttpRequest',
                'Content-Type': 'application/json; charset=UTF-8',
            })['d']

        # TODO: generalize flowplayer
        title = self._search_regex(
            r'title\s*:\s*(["\'])(?P<value>(?:(?!\1).)+)\1', video, 'title',
            group='value')
        sources = self._parse_json(self._search_regex(
            r'(?s)sources:\s*(\[.+?\]),', video, 'sources'),
            video_id, js_to_json)

        formats = []
        srcs = set()
        for source in sources:
            src = url_or_none(source.get('src'))
            if not src:
                continue
            if src in srcs:
                continue
            srcs.add(src)
            ext = determine_ext(src)
            src_type = source.get('type')
            if src_type == 'application/x-mpegurl' or ext == 'm3u8':
                formats.extend(self._extract_m3u8_formats(
                    src, video_id, ext='mp4', entry_protocol='m3u8_native',
                    m3u8_id='hls', fatal=False))
            elif src_type == 'application/dash+xml' or ext == 'mpd':
                formats.extend(self._extract_mpd_formats(
                    src, video_id, mpd_id='dash', fatal=False))
            else:
                formats.append({
                    'url': src,
                })

        return {
            'id': video_id,
            'title': title,
            'formats': formats,
        }
