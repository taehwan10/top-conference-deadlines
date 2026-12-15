
import json
import re

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup


FILE = Path(__file__).with_name('deadlines.json')

KST = ZoneInfo('Asia/Seoul')
AOE = timezone(timedelta(hours=-12))

NAMES = [
    'OSDI',
    'SOSP',
    'ATC',
    'FAST',
    'EuroSys',
    'HPDC'
]

FLAGS = re.I

MONTH = (
    r'Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|'
    r'Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|'
    r'Aug(?:ust)?|Sep(?:t(?:ember)?)?|'
    r'Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?'
)

DATE = (
    rf'(?:'
    rf'\b(?:{MONTH})\.?\s+\d{{1,2}}'
    rf'(?:st|nd|rd|th)?[,]?\s+20\d{{2}}\b'
    rf'|\b\d{{1,2}}\s+(?:{MONTH})\.?[,]?\s+20\d{{2}}\b'
    rf'|\b20\d{{2}}-\d{{2}}-\d{{2}}\b'
    rf')'
)

WEEKDAY = (
    r'(?:(?:Monday|Tuesday|Wednesday|Thursday|'
    r'Friday|Saturday|Sunday),?\s*)?'
)

ZONE = (
    r'AoE|Anywhere\s+on\s+Earth|UTC|GMT|'
    r'EST|EDT|PST|PDT|ET|PT|CET|CEST|KST'
)

TIMEZONES = {
    'AOE': AOE,
    'UTC': timezone.utc,
    'GMT': timezone.utc,
    'EST': timezone(timedelta(hours=-5)),
    'EDT': timezone(timedelta(hours=-4)),
    'PST': timezone(timedelta(hours=-8)),
    'PDT': timezone(timedelta(hours=-7)),
    'ET': ZoneInfo('America/New_York'),
    'PT': ZoneInfo('America/Los_Angeles'),
    'CET': timezone(timedelta(hours=1)),
    'CEST': timezone(timedelta(hours=2)),
    'KST': KST
}


# ==================================================
# Official CFP URLs
# ==================================================

def urls(name, year):
    yy = str(year)[-2:]

    if name in ('OSDI', 'FAST'):
        return [
            f'https://www.usenix.org/conference/'
            f'{name.lower()}{yy}/call-for-papers'
        ]

    if name == 'EuroSys':
        return [
            f'https://{year}.eurosys.org/cfp',
            f'https://{year}.eurosys.org/cfp.html'
        ]

    if name == 'ATC':
        return [
            f'https://atc.sigops.org/{year}/call-for-papers/',
            f'https://atc.sigops.org/{year}/cfp.html',
            f'https://sigops.org/s/conferences/atc/{year}/cfp.html'
        ]

    if name == 'HPDC':
        return [
            f'https://hpdc.sci.utah.edu/{year}/calls-cfp.html',
            f'https://hpdc.sci.utah.edu/{year}/'
        ]

    return [
        f'https://sigops.org/s/conferences/sosp/{year}/cfp.html',
        f'https://sosp.org/{year}/cfp.html',
        f'https://sosp.sigops.org/{year}/call-for-papers/'
    ]


def landing(name):
    return {
        'OSDI': 'https://www.usenix.org/conferences',
        'FAST': 'https://www.usenix.org/conferences',
        'EuroSys': 'https://www.eurosys.org/',
        'ATC': 'https://atc.sigops.org/',
        'SOSP': 'https://sosp.org/',
        'HPDC': 'https://hpdc.sci.utah.edu/'
    }[name]


def cycles(name):
    if name == 'FAST':
        return [
            'Spring - Paper',
            'Fall - Paper'
        ]

    if name == 'EuroSys':
        return [
            'Spring - Abstract',
            'Spring - Full Paper',
            'Fall - Abstract',
            'Fall - Full Paper'
        ]

    if name == 'ATC':
        return ['Submission']

    return [
        'Abstract',
        'Full Paper'
    ]


# ==================================================
# Date and timezone parsing
# ==================================================

def parse_date(value):
    value = re.sub(
        r'(?<=\d)(?:st|nd|rd|th)\b',
        '',
        value,
        flags=FLAGS
    )

    value = value.replace(',', '').replace('.', '')
    value = re.sub(r'\s+', ' ', value).strip()

    if re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
        return date.fromisoformat(value)

    parts = value.split()

    if parts[0].isdigit():
        parts[0], parts[1] = parts[1], parts[0]

    return datetime.strptime(
        f'{parts[0][:3]} {parts[1]} {parts[2]}',
        '%b %d %Y'
    ).date()


def make_event(
    day,
    clock,
    zone,
    url,
    checked,
    is_deadline=False
):
    tz = TIMEZONES.get(zone)

    original = ' '.join(
        filter(None, [
            day.isoformat(),
            clock,
            zone
        ])
    )

    deadline = None
    note = ''

    if tz and (clock or (is_deadline and zone == 'AOE')):

        if not clock:
            hour, minute = 23, 59
            note = 'AoE 날짜만 명시: 23:59 기준 추정'

        else:
            m = re.fullmatch(
                r'(\d{1,2}):(\d{2})\s*(am|pm)?',
                clock,
                FLAGS
            )

            if not m:
                raise ValueError('Invalid clock')

            hour = int(m[1])
            minute = int(m[2])

            if m[3]:
                if not 1 <= hour <= 12:
                    raise ValueError('Invalid 12-hour clock')

                hour = hour % 12 + (
                    12 if m[3].lower() == 'pm' else 0
                )

        deadline = datetime(
            day.year,
            day.month,
            day.day,
            hour,
            minute,
            tzinfo=tz
        ).astimezone(KST).isoformat()

    elif is_deadline:
        note = '정확한 마감 시각 또는 시간대 미확인'

    else:
        note = '공식 날짜 (정확한 시각 미확인)'

    return {
        'day': day.isoformat(),
        'original': original,
        'deadline': deadline,
        'note': note,
        'url': url,
        'verified': checked
    }


def record(
    name,
    year,
    cycle,
    day,
    clock,
    zone,
    url,
    checked
):
    return {
        'name': name,
        'year': year,
        'cycle': cycle,
        **make_event(
            day,
            clock,
            zone,
            url,
            checked,
            is_deadline=True
        )
    }


# ==================================================
# CFP labels
# ==================================================

ABSTRACT_LABEL = (
    r'(?:'
    r'abstract registrations? due|'
    r'deadline to register abstracts?|'
    r'abstract(?: registration| submission)? deadline|'
    r'paper titles? and abstracts? due|'
    r'abstracts? due|'
    r'abstract registration'
    r')'
)

PAPER_LABEL = (
    r'(?:'
    r'complete paper submissions? due|'
    r'full paper submissions? due|'
    r'paper submissions? due|'
    r'full paper(?: submission)? deadline|'
    r'paper submission deadline|'
    r'submission deadline|'
    r'(?:full )?paper submission'
    r')'
)

REVIEW_START_LABEL = (
    r'(?:'
    r'author responses? (?:period )?(?:begins|starts|opens)|'
    r'(?:beginning|start) of (?:the )?author response period|'
    r'reviews? available(?: for author response)?|'
    r'reviews? released|'
    r'review release date|'
    r'rebuttal(?: period)? (?:begins|starts|opens)|'
    r'author response start|'
    r'rebuttal start(?: date)?'
    r')'
)

REVIEW_END_LABEL = (
    r'(?:'
    r'author responses? (?:period )?(?:due|ends|deadline|closes)|'
    r'end of (?:the )?author response period|'
    r'rebuttal(?: period)? (?:due|ends|deadline|closes)|'
    r'author response deadline|'
    r'rebuttal end(?: date)?'
    r')'
)

DECISION_LABEL = (
    r'(?:'
    r'final decision notification|'
    r'notification of final decisions?|'
    r'notification to authors|'
    r'notification of acceptance(?:/rejection)?|'
    r'author notification|'
    r'acceptance notification|'
    r'notification of (?:paper )?decisions?|'
    r'paper acceptance notification|'
    r'paper notification|'
    r'notification of (?:paper )?acceptance/rejection|'
    r'acceptance decisions? announced|'
    r'final notification|'
    r'final decisions?'
    r')'
)


# ==================================================
# Extract dates from CFP
# ==================================================

def extract_event(
    text,
    label,
    year,
    url,
    checked,
    global_aoe=False,
    date_first=False,
    is_deadline=False
):
    if date_first:
        pattern = (
            rf'(?P<date>{DATE})'
            rf'\s*[.,:\-–—]?\s*'
            rf'(?:\(firm\)\s*)?'
            rf'\b{label}\b'
        )
    else:
        pattern = (
            rf'\b{label}\b'
            rf'\s*[:\-–—]?\s*'
            rf'{WEEKDAY}'
            rf'(?P<date>{DATE})'
        )

    match = re.search(pattern, text, FLAGS)

    if not match:
        return None

    day = parse_date(match['date'])

    if not year - 2 <= day.year <= year:
        return None

    tail = text[match.end():match.end() + 120]

    next_date = re.search(DATE, tail, FLAGS)

    if next_date:
        tail = tail[:next_date.start()]

    # Stop before a different event to avoid borrowing
    # its timezone or timestamp.
    tail = re.split(
        r'\b(?:'
        r'author responses?|'
        r'reviews? available|'
        r'rebuttal|'
        r'notification|'
        r'author notification|'
        r'camera.ready|'
        r'final papers?|'
        r'full paper submissions? due|'
        r'complete paper submissions? due|'
        r'artifact submission'
        r')\b',
        tail,
        maxsplit=1,
        flags=FLAGS
    )[0]

    tm = re.match(
        r'\s*[,;\-–—(]?\s*(?:at\s+)?'
        r'(\d{1,2}:\d{2}\s*(?:am|pm)?)',
        tail,
        FLAGS
    )

    clock = tm[1].strip() if tm else None
    zone_tail = tail[tm.end():] if tm else tail

    if date_first:
        zm = re.search(
            rf'\b({ZONE})\b',
            zone_tail[:80],
            FLAGS
        )
    else:
        zm = re.match(
            rf'\s*[,;(]?\s*({ZONE})\b',
            zone_tail,
            FLAGS
        )

    if zm:
        zone = (
            'AOE'
            if 'anywhere' in zm[1].lower()
            else zm[1].upper()
        )
    else:
        zone = 'AOE' if global_aoe else None

    if (
        is_deadline
        and zone == 'AOE'
        and re.search(r'\bend of day\b', tail, FLAGS)
    ):
        clock = clock or '23:59'

    return make_event(
        day,
        clock,
        zone,
        url,
        checked,
        is_deadline=is_deadline
    )


def find_event(
    text,
    label,
    year,
    url,
    checked,
    global_aoe=False,
    prefer_date_first=False,
    is_deadline=False
):
    modes = (
        [True, False]
        if prefer_date_first
        else [False, True]
    )

    for date_first in modes:
        try:
            event = extract_event(
                text,
                label,
                year,
                url,
                checked,
                global_aoe,
                date_first,
                is_deadline
            )

            if event:
                return event

        except (ValueError, IndexError) as error:
            print(f'Invalid date: {error}')

    return None


# ==================================================
# Rebuttal and acceptance notification
# ==================================================

def extract_review(
    name,
    year,
    part,
    submission_day,
    url,
    checked,
    global_aoe=False,
    prefer_date_first=False,
    no_rebuttal=False
):
    review = {}

    for kind, label in [
        ('start', REVIEW_START_LABEL),
        ('end', REVIEW_END_LABEL),
        ('decision', DECISION_LABEL)
    ]:
        event = find_event(
            part,
            label,
            year,
            url,
            checked,
            global_aoe,
            prefer_date_first,
            is_deadline=(kind == 'end')
        )

        if event and event['day'] >= submission_day:
            review[kind] = event

    # Support a rebuttal period written as a date range.
    if not review.get('start') or not review.get('end'):
        range_match = re.search(
            rf'\b(?:rebuttal|author response)'
            rf'\s+period\s*[:\-–—]?\s*'
            rf'{WEEKDAY}(?P<start>{DATE})'
            rf'\s*(?:to|through|[-–—])\s*'
            rf'{WEEKDAY}(?P<end>{DATE})',
            part,
            FLAGS
        )

        if range_match:
            try:
                start_day = parse_date(range_match['start'])
                end_day = parse_date(range_match['end'])

                if (
                    year - 2 <= start_day.year <= year
                    and year - 2 <= end_day.year <= year
                    and submission_day <= start_day.isoformat()
                    and start_day <= end_day
                ):
                    if not review.get('start'):
                        review['start'] = make_event(
                            start_day,
                            None,
                            'AOE' if global_aoe else None,
                            url,
                            checked
                        )

                    if not review.get('end'):
                        review['end'] = make_event(
                            end_day,
                            None,
                            'AOE' if global_aoe else None,
                            url,
                            checked,
                            is_deadline=True
                        )

            except ValueError:
                pass

    if no_rebuttal and not (
        review.get('start') or review.get('end')
    ):
        review['not_offered'] = True

    # Reject inconsistent chronology.
    ordered = [
        review[k]['day']
        for k in ('start', 'end', 'decision')
        if k in review
    ]

    if ordered != sorted(ordered):
        print(
            f'Invalid review chronology: '
            f'{name} {year}'
        )
        return {}

    return review


# ==================================================
# Parse conference CFP
# ==================================================

def parse(name, year, text, url, checked):
    text = re.sub(r'\s+', ' ', text).strip()
    text = text.replace('’', "'")

    text = re.sub(
        r'\b([ap])\.\s*m\.',
        r'\1m',
        text,
        flags=FLAGS
    )

    if not re.search(
        rf"\b{re.escape(name)}\s*['-]?"
        rf"(?:{year}|{year % 100:02})\b",
        text[:1800],
        FLAGS
    ):
        return []

    # Detect an explicitly absent rebuttal phase.
    no_rebuttal = bool(re.search(
        r'\b(?:'
        r'does not employ a review rebuttal phase|'
        r'there will be no rebuttal(?: period| phase)?|'
        r'no author response period|'
        r'removes the author response period|'
        r'no rebuttal phase'
        r')\b',
        text,
        FLAGS
    ))

    section = re.search(
        r'\bimportant dates\b',
        text,
        FLAGS
    )

    if section:
        text = text[section.end():].strip()

    text = re.split(
        r'\b(?:'
        r'Overview|'
        r'Submission Instructions|'
        r'Submission Criteria|'
        r'Paper Submission Categories|'
        r'Submission Guidelines|'
        r'Anonymity|'
        r'New for ATC'
        r')\b',
        text,
        maxsplit=1,
        flags=FLAGS
    )[0]

    aoe_match = re.search(
        r'\ball (?:submission times|(?:submission )?deadlines)'
        r'\s+(?:are|will be)\s+'
        r'(?:anywhere on earth|aoe)',
        text,
        FLAGS
    )

    aoe = bool(
        aoe_match and not re.search(
            r'where indicated',
            text[aoe_match.end():aoe_match.end() + 40],
            FLAGS
        )
    )

    if name == 'HPDC':
        aoe = aoe or bool(re.match(
            r'\s*(?:AoE|Anywhere on Earth)\b',
            text,
            FLAGS
        ))

    rows = []

    def add(cycle, part, label, date_first=False):
        event = find_event(
            part,
            label,
            year,
            url,
            checked,
            aoe,
            date_first,
            is_deadline=True
        )

        if not event:
            return

        row = {
            'name': name,
            'year': year,
            'cycle': cycle,
            **event
        }

        # Review dates belong to the full-paper row,
        # not the abstract registration row.
        if not cycle.endswith('Abstract'):
            row['review'] = extract_review(
                name,
                year,
                part,
                row['day'],
                url,
                checked,
                aoe,
                date_first,
                no_rebuttal
            )

        rows.append(row)

    # FAST and EuroSys have separate submission cycles.
    if name in ('FAST', 'EuroSys'):

        markers = list(re.finditer(
            r'\b(Spring|Fall)\s+'
            r'(?:submission\s+)?'
            r'(?:deadline|cycle)\s*:?\s*',
            text,
            FLAGS
        ))

        for i, marker in enumerate(markers):
            part = text[
                marker.end():
                markers[i + 1].start()
                if i + 1 < len(markers)
                else len(text)
            ]

            season = marker[1].title()

            if name == 'FAST':
                add(
                    f'{season} - Paper',
                    part,
                    PAPER_LABEL
                )

            else:
                add(
                    f'{season} - Abstract',
                    part,
                    ABSTRACT_LABEL
                )

                add(
                    f'{season} - Full Paper',
                    part,
                    PAPER_LABEL
                )

    elif name == 'ATC':
        add(
            'Submission',
            text,
            PAPER_LABEL,
            date_first=True
        )

    elif name == 'HPDC':
        add(
            'Abstract',
            text,
            ABSTRACT_LABEL,
            date_first=True
        )

        add(
            'Full Paper',
            text,
            PAPER_LABEL,
            date_first=True
        )

    else:
        add(
            'Abstract',
            text,
            ABSTRACT_LABEL
        )

        add(
            'Full Paper',
            text,
            PAPER_LABEL
        )

    return list({
        row['cycle']: row
        for row in rows
    }.values())


# ==================================================
# Collect official conference webpages
# ==================================================

def collect(name, year, checked):
    for url in urls(name, year):
        try:
            req = Request(
                url,
                headers={
                    'User-Agent':
                        'ConferenceDeadlineTracker/2.0 '
                        '(public CFP reader)'
                }
            )

            with urlopen(req, timeout=15) as response:
                soup = BeautifulSoup(
                    response.read(3_000_000),
                    'html.parser'
                )

            for node in soup.select(
                'script, style, noscript, nav, footer'
            ):
                node.decompose()

            # Keep crossed-out dates so that completed
            # submission and review schedules remain visible.
            text = soup.get_text(' ', strip=True)

            rows = parse(
                name,
                year,
                text,
                url,
                checked
            )

            if rows:
                review_count = sum(
                    bool(row.get('review'))
                    for row in rows
                )

                print(
                    f'{name} {year}: '
                    f'{len(rows)} submission dates, '
                    f'{review_count} review schedules '
                    f'from {url}'
                )

                return rows

        except Exception as error:
            print(
                f'{name} {year}: {url}: {error}'
            )

    print(
        f'{name} {year}: no parseable CFP; '
        'retaining prior records'
    )

    return []


# ==================================================
# Existing verified submission fallback dates
# ==================================================

SEED = [
    ('OSDI', 2027, 'Abstract',
     '2026-12-01', '17:59', 'EST'),

    ('OSDI', 2027, 'Full Paper',
     '2026-12-08', '17:59', 'EST'),

    ('FAST', 2027, 'Spring - Paper',
     '2026-03-17', '23:59', 'AOE'),

    ('FAST', 2027, 'Fall - Paper',
     '2026-09-15', '23:59', 'AOE'),

    ('EuroSys', 2027, 'Spring - Abstract',
     '2026-05-07', None, 'AOE'),

    ('EuroSys', 2027, 'Spring - Full Paper',
     '2026-05-14', None, 'AOE'),

    ('EuroSys', 2027, 'Fall - Abstract',
     '2026-09-17', None, 'AOE'),

    ('EuroSys', 2027, 'Fall - Full Paper',
     '2026-09-24', None, 'AOE'),

    ('SOSP', 2026, 'Abstract',
     '2026-03-26', None, 'AOE'),

    ('SOSP', 2026, 'Full Paper',
     '2026-04-01', None, 'AOE'),

    ('ATC', 2026, 'Submission',
     '2026-06-10', None, None),

    ('ATC', 2027, 'Submission',
     '2027-01-19', None, 'AOE'),

    ('HPDC', 2026, 'Abstract',
     '2026-01-29', None, 'AOE'),

    ('HPDC', 2026, 'Full Paper',
     '2026-02-05', None, 'AOE'),

    ('HPDC', 2027, 'Abstract',
     '2027-01-11', None, 'AOE'),

    ('HPDC', 2027, 'Full Paper',
     '2027-01-18', None, 'AOE')
]


def key(row):
    return (
        row['name'],
        row['year'],
        row['cycle']
    )


def seed_rows():
    return [
        record(
            n,
            y,
            c,
            date.fromisoformat(d),
            t,
            z,
            urls(n, y)[-1]
            if n == 'ATC' and y == 2026
            else urls(n, y)[0],
            '2026-12-10'
            if n == 'HPDC'
            else '2026-11-27'
        )
        for n, y, c, d, t, z in SEED
    ]


# ==================================================
# Preserve previously verified review schedules
# ==================================================

def merge_review(previous, current):
    previous = previous or {}

    old = previous.get('review', {})
    new = current.get('review', {})

    # Avoid reusing a previous review schedule
    # when the submission date has changed.
    if previous.get('day') != current.get('day'):
        return new

    merged = {}

    for kind in ('start', 'end', 'decision'):

        if kind in ('start', 'end') and new.get('not_offered'):
            continue

        if kind in new:
            event = new[kind]

            old_event = old.get(kind)

            if (
                old_event
                and old_event.get('day') == event.get('day')
                and old_event.get('deadline')
                and not event.get('deadline')
            ):
                merged[kind] = {
                    **old_event,
                    'cached': True
                }
            else:
                merged[kind] = event

        elif kind in old:
            merged[kind] = {
                **old[kind],
                'cached': True
            }

    if not (
        merged.get('start')
        or merged.get('end')
    ):
        if new.get('not_offered') or old.get('not_offered'):
            merged['not_offered'] = True

    ordered = [
        merged[k]['day']
        for k in ('start', 'end', 'decision')
        if k in merged
    ]

    if ordered != sorted(ordered):
        return new

    return merged


# ==================================================
# Main update
# ==================================================

def main():
    now = datetime.now(KST)
    checked = now.date().isoformat()

    rows = {
        key(row): row
        for row in seed_rows()
    }

    # Load previously verified submission/review dates.
    if FILE.exists():
        existing = json.loads(
            FILE.read_text(encoding='utf-8')
        )

        for row in existing.get('deadlines', []):
            if row.get('day'):
                rows[key(row)] = row

    jobs = [
        (name, year)
        for name in NAMES
        for year in range(now.year, now.year + 3)
    ]

    results = {}

    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = {
            pool.submit(
                collect,
                name,
                year,
                checked
            ): (name, year)
            for name, year in jobs
        }

        for future, job in futures.items():
            try:
                results[job] = future.result()

            except Exception as error:
                print(f'{job}: {error}')
                results[job] = []

    success = set()

    for found in results.values():
        for row in found:
            k = key(row)
            previous = rows.get(k)

            if not row['cycle'].endswith('Abstract'):
                row['review'] = merge_review(
                    previous,
                    row
                )

            # Retain the previous exact submission
            # timestamp if a new crawl loses the timezone.
            if (
                previous
                and previous.get('deadline')
                and not row.get('deadline')
                and previous['day'] == row['day']
            ):
                if not row['cycle'].endswith('Abstract'):
                    previous['review'] = row.get('review', {})

                continue

            rows[k] = row
            success.add(k)

    for k, row in rows.items():
        row['cached'] = (
            k[:2] in results
            and k not in success
        )

        if row['cached']:
            for event in row.get('review', {}).values():
                if (
                    isinstance(event, dict)
                    and event.get('verified') != checked
                ):
                    event['cached'] = True

    # Add placeholders for unpublished future CFPs.
    for name in NAMES:
        year = max(now.year, 2027)

        if (
            (name, year) in results
            or any(
                k[:2] == (name, year)
                for k in rows
            )
        ):
            known = [
                row
                for row in rows.values()
                if row['name'] == name
                and row['year'] == year
            ]

            if (
                known
                and len(known) >= len(cycles(name))
                and all(
                    row['day'] < checked
                    and (
                        not row['deadline']
                        or datetime.fromisoformat(
                            row['deadline']
                        ) < now
                    )
                    for row in known
                )
            ):
                year += 1

            for cycle in cycles(name):
                k = (name, year, cycle)

                if k not in rows:
                    rows[k] = {
                        'name': name,
                        'year': year,
                        'cycle': cycle,
                        'day': None,
                        'deadline': None,
                        'original': '일정 미확인',
                        'note': 'CFP 미공개 또는 자동 수집 불가',
                        'url': landing(name),
                        'verified': None,
                        'cached': False,
                        'review': {}
                    }

    data = {
        'updated_at': now.isoformat(
            timespec='seconds'
        ),
        'checked_editions': len(jobs),
        'parsed_editions': sum(
            bool(found)
            for found in results.values()
        ),
        'deadlines': sorted(
            rows.values(),
            key=key
        )
    }

    temporary = FILE.with_suffix('.tmp')

    temporary.write_text(
        json.dumps(
            data,
            ensure_ascii=False,
            indent=2
        ) + '\n',
        encoding='utf-8'
    )

    temporary.replace(FILE)

    print(
        f'Updated {len(data["deadlines"])} rows'
    )


if __name__ == '__main__':
    main()
