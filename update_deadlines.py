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

NAMES = ['OSDI', 'SOSP', 'ATC', 'FAST', 'EuroSys', 'HPDC']

MONTH = r'Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?'

DATE = rf'(?:\b(?:{MONTH})\.?\s+\d{{1,2}}(?:st|nd|rd|th)?[,]?\s+20\d{{2}}\b|\b\d{{1,2}}\s+(?:{MONTH})\.?[,]?\s+20\d{{2}}\b|\b20\d{{2}}-\d{{2}}-\d{{2}}\b)'

FLAGS = re.I


def urls(name, year):
    yy = str(year)[-2:]

    if name in ('OSDI', 'FAST'):
        return [
            f'https://www.usenix.org/conference/{name.lower()}{yy}/call-for-papers'
        ]

    if name == 'EuroSys':
        return [
            f'https://{year}.eurosys.org/cfp',
            f'https://{year}.eurosys.org/cfp.html'
        ]

    if name == 'ATC':
        return [
            f'https://atc.sigops.org/{year}/call-for-papers/',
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
        return ['Spring - Paper', 'Fall - Paper']

    if name == 'EuroSys':
        return [
            'Spring - Abstract',
            'Spring - Full Paper',
            'Fall - Abstract',
            'Fall - Full Paper'
        ]

    if name == 'ATC':
        return ['Submission']

    return ['Abstract', 'Full Paper']


def parse_date(value):
    value = re.sub(
        r'(?<=\d)(?:st|nd|rd|th)\b',
        '',
        value,
        flags=FLAGS
    )

    value = value.replace(',', '').replace('.', '')

    if re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
        return date.fromisoformat(value)

    parts = value.split()

    if parts[0].isdigit():
        parts[0], parts[1] = parts[1], parts[0]

    return datetime.strptime(
        f'{parts[0][:3]} {parts[1]} {parts[2]}',
        '%b %d %Y'
    ).date()


def record(name, year, cycle, day, clock, zone, url, verified):
    tz = {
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
    }.get(zone)

    original = ' '.join(
        filter(None, [day.isoformat(), clock, zone])
    )

    note = ''
    deadline = None

    if tz and (clock or zone == 'AOE'):
        if not clock:
            hour, minute = 23, 59
            note = 'AoE 날짜만 명시: 23:59 기준 추정'

        else:
            m = re.fullmatch(
                r'(\d{1,2}):(\d{2})\s*(am|pm)?',
                clock,
                FLAGS
            )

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

    else:
        note = '정확한 마감 시각 또는 시간대 미확인'

    return dict(
        name=name,
        year=year,
        cycle=cycle,
        original=original,
        day=day.isoformat(),
        deadline=deadline,
        note=note,
        url=url,
        verified=verified
    )


def extract(
    name,
    year,
    cycle,
    text,
    label,
    url,
    checked,
    global_aoe=False,
    date_first=False
):
    if date_first:
        m = re.search(
            rf'(?P<date>{DATE})\s*{label}',
            text,
            FLAGS
        )
    else:
        m = re.search(
            rf'{label}\s*[:\-–—]?\s*(?:(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday),?\s*)?(?P<date>{DATE})',
            text,
            FLAGS
        )

    if not m:
        return None

    day = parse_date(m['date'])

    if not year - 2 <= day.year <= year:
        return None

    tail = text[m.end('date'):m.end('date') + 100]

    next_date = re.search(DATE, tail, FLAGS)

    if next_date:
        tail = tail[:next_date.start()]

    if not date_first:
        tail = re.split(
            r'\b(?:author responses?|reviews? available|notification|camera.ready|final papers?|full paper submissions? due|complete paper submissions? due|submission deadline)\b',
            tail,
            maxsplit=1,
            flags=FLAGS
        )[0]

    tm = re.match(
        r'\s*[,;\-–—(]?\s*(?:at\s+)?(\d{1,2}:\d{2}\s*(?:am|pm)?)',
        tail,
        FLAGS
    )

    clock = tm[1].strip() if tm else None

    if clock:
        zone_text = tail[tm.end():tm.end() + 30]
    elif date_first:
        zone_text = tail[:85]
    else:
        zone_text = tail[:28]

    zm = re.search(
        r'\b(AoE|Anywhere\s+on\s+Earth|UTC|GMT|EST|EDT|PST|PDT|ET|PT|CEST|CET|KST)\b',
        zone_text,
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

    return record(
        name,
        year,
        cycle,
        day,
        clock,
        zone,
        url,
        checked
    )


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
        rf"\b{re.escape(name)}\s*['-]?(?:{year}|{year % 100:02})\b",
        text[:1800],
        FLAGS
    ):
        return []

    section = re.search(
        r'\bimportant dates\b',
        text,
        FLAGS
    )

    text = text[section.end():] if section else text

    text = re.split(
        r'\b(?:Overview|Submission Instructions|Submission Criteria|Anonymity|New for \w+)\b',
        text,
        maxsplit=1,
        flags=FLAGS
    )[0]

    aoe_match = re.search(
        r'\ball (?:submission times|(?:submission )?deadlines)\s+(?:are|will be)\s+(?:anywhere on earth|aoe)',
        text,
        FLAGS
    )

    aoe = bool(
        aoe_match and not re.search(
            r'where indicated',
            text[aoe_match.end():aoe_match.end() + 35],
            FLAGS
        )
    )

    abstract = r'(?:abstract registrations? due|deadline to register abstracts?|abstract(?: registration| submission)? deadline|paper titles? and abstracts? due|abstracts? due)'

    paper = r'(?:complete paper submissions? due|full paper submissions? due|paper submissions? due|full paper(?: submission)? deadline|paper submission deadline|submission deadline)'

    rows = []

    def add(cycle, part, label, first=False):
        try:
            row = extract(
                name,
                year,
                cycle,
                part,
                label,
                url,
                checked,
                aoe,
                first
            )

            if row:
                rows.append(row)

        except (ValueError, IndexError) as error:
            print(
                f'Invalid date: {name} {year} '
                f'{cycle}: {error}'
            )

    if name in ('FAST', 'EuroSys'):
        markers = list(re.finditer(
            r'\b(Spring|Fall)\s+(?:submission\s+)?(?:deadline|cycle)\s*:?\s*',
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
                    paper
                )
            else:
                add(
                    f'{season} - Abstract',
                    part,
                    abstract
                )

                add(
                    f'{season} - Full Paper',
                    part,
                    paper
                )

    elif name == 'ATC':
        add('Submission', text, paper)

        if not rows:
            add(
                'Submission',
                text,
                r'Submission deadline',
                True
            )

    elif name == 'HPDC':
        # HPDC Important Dates section uses AoE.
        aoe = aoe or bool(
            re.match(
                r'\s*(?:AoE|Anywhere on Earth)\b',
                text,
                FLAGS
            )
        )

        # Example:
        # January 11, 2027. Abstract registration
        add(
            'Abstract',
            text,
            r'\.?\s*Abstract registration\b',
            True
        )

        # Supports both 2026 and 2027 CFP formats.
        add(
            'Full Paper',
            text,
            r'\.?\s*(?:\(firm\)\s*)?Paper submission\b',
            True
        )

        # Fallback for label-first CFP formats.
        if not any(
            r['cycle'] == 'Abstract'
            for r in rows
        ):
            add(
                'Abstract',
                text,
                r'Abstract registration(?: deadline)?'
            )

        if not any(
            r['cycle'] == 'Full Paper'
            for r in rows
        ):
            add(
                'Full Paper',
                text,
                r'(?:Full )?Paper submission(?: deadline)?'
            )

    else:
        add('Abstract', text, abstract)
        add('Full Paper', text, paper)

    return list(
        {r['cycle']: r for r in rows}.values()
    )


def collect(name, year, checked):
    for url in urls(name, year):
        try:
            req = Request(
                url,
                headers={
                    'User-Agent':
                        'ConferenceDeadlineTracker/1.0 (public CFP reader)'
                }
            )

            with urlopen(req, timeout=10) as response:
                soup = BeautifulSoup(
                    response.read(3_000_000),
                    'html.parser'
                )

            for node in soup.select(
                'script, style, noscript, nav, footer, del, s, strike'
            ):
                # Keep completed deadlines.
                if node.name not in ('del', 's', 'strike'):
                    node.decompose()

            text = soup.get_text(' ', strip=True)

            rows = parse(
                name,
                year,
                text,
                url,
                checked
            )

            if rows:
                print(
                    f'{name} {year}: '
                    f'{len(rows)} deadlines from {url}'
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


# Verified fallback deadlines.
# Existing conferences: 2026-11-27
# HPDC: 2026-12-10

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
     '2027-01-18', None, 'AOE'),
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


def main():
    now = datetime.now(KST)
    checked = now.date().isoformat()

    rows = {
        key(r): r
        for r in seed_rows()
    }

    if FILE.exists():
        existing = json.loads(
            FILE.read_text(encoding='utf-8')
        )

        for row in existing['deadlines']:
            if row.get('day'):
                rows[key(row)] = row

    jobs = [
        (n, y)
        for n in NAMES
        for y in range(now.year, now.year + 3)
    ]

    results = {}

    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = {
            pool.submit(collect, n, y, checked): (n, y)
            for n, y in jobs
        }

        for future, job in futures.items():
            results[job] = future.result()

    success = set()

    for found in results.values():
        for row in found:
            k = key(row)
            previous = rows.get(k)

            # Preserve a known deadline if the timezone
            # cannot be determined during a later crawl.
            if (
                previous
                and previous.get('deadline')
                and not row.get('deadline')
                and previous['day'] == row['day']
            ):
                continue

            rows[k] = row
            success.add(k)

    for k, row in rows.items():
        row['cached'] = (
            k[:2] in results
            and k not in success
        )

    # Display unannounced deadlines for the next edition.

    for n in NAMES:
        y = max(now.year, 2027)

        if (
            (n, y) in results
            or any(k[:2] == (n, y) for k in rows)
        ):
            known = [
                r for r in rows.values()
                if r['name'] == n
                and r['year'] == y
            ]

            if (
                known
                and all(
                    r['day'] < checked
                    and (
                        not r['deadline']
                        or datetime.fromisoformat(
                            r['deadline']
                        ) < now
                    )
                    for r in known
                )
                and len(known) >= len(cycles(n))
            ):
                y += 1

            for c in cycles(n):
                if (n, y, c) not in rows:
                    rows[(n, y, c)] = dict(
                        name=n,
                        year=y,
                        cycle=c,
                        day=None,
                        deadline=None,
                        original='일정 미확인',
                        note='CFP 미공개 또는 자동 수집 불가',
                        url=landing(n),
                        verified=None,
                        cached=False
                    )

    data = dict(
        updated_at=now.isoformat(
            timespec='seconds'
        ),
        checked_editions=len(jobs),
        parsed_editions=sum(
            bool(r) for r in results.values()
        ),
        deadlines=sorted(
            rows.values(),
            key=key
        )
    )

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


if __name__ == '__main__':
    main()
