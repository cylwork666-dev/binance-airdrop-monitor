#!/usr/bin/env python3
"""Binance Airdrop Monitor.

Fetches Binance official announcements and lists airdrop-related items:
Alpha airdrops, Launchpool, Megadrop, HODLer Airdrops and Launchpad.

Monitoring only. This tool never trades, stakes, or claims anything, and it
needs no API key and no login. Alpha airdrops can only be claimed in the
Binance App; this tool only tells you that an airdrop was announced.

Data source
------------
Binance's public announcement CMS endpoint (the same one the announcement
pages on binance.com use):

    GET https://www.binance.com/bapi/composite/v1/public/cms/article/list/query

The request is made as a plain GET with ``type=1`` and a ``catalogId``; if
the server rejects that form, the script falls back to the POST form with a
JSON body, which is the form the website itself uses.

Announcements are read from these catalogs:

    48   New Cryptocurrency Listing
    49   Latest Binance News
    93   Latest Activities
    128  Crypto Airdrop

An item is classified by its title. "Alpha" on its own is not enough: an
Alpha item only counts when the title also mentions an airdrop, a listing,
or a claim (e.g. "Binance Alpha Lists ..."), because Binance also publishes
Alpha feature news and deposit campaigns that are not airdrops. Launchpool
and HODLer items must look like real program announcements ("Introducing ..."
or "Farm ...", "... Airdrop Continues ..."), so that general promotions and
quizzes that merely mention the product names are not listed as airdrops.
Trading competitions ("... Trading Competition ...") are never airdrops and
are always excluded.

Usage
-----
    python binance_airdrop_monitor.py [--type TYPE] [--days DAYS] [--json]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Iterable, Optional

import requests

API_URL = (
    "https://www.binance.com/bapi/composite/v1/public/cms/article/list/query"
)
ARTICLE_URL = "https://www.binance.com/en/support/announcement/detail/{code}"

# Catalogs on binance.com that carry airdrop announcements.
CATALOGS = {
    48: "New Cryptocurrency Listing",
    49: "Latest Binance News",
    93: "Latest Activities",
    128: "Crypto Airdrop",
}

PAGE_SIZE = 50
REQUEST_TIMEOUT = 15  # seconds
REQUEST_PAUSE = 0.15  # seconds between paged requests, to be polite
DEFAULT_DAYS = 7
DEFAULT_MAX_PAGES = 10

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/120.0.0.0 Safari/537.36"
)

ALL_TYPES = ("alpha", "launchpool", "megadrop", "hodler", "launchpad", "airdrop")

# Classification patterns (word boundaries matter: "Alphabet" is not "Alpha").
# Each rule is (kind, product pattern, announcement guard). The guard keeps
# general promotions and quizzes that merely mention a product name out of
# the results; a kind with no guard matches on the product name alone.
_TYPE_RULES = (
    (
        "launchpool",
        re.compile(r"\blaunchpool\b", re.IGNORECASE),
        re.compile(r"\b(introducing|farm)\b", re.IGNORECASE),
    ),
    ("megadrop", re.compile(r"\bmegadrop\b", re.IGNORECASE), None),
    (
        "hodler",
        re.compile(r"\bhodler\b", re.IGNORECASE),
        re.compile(r"\b(introducing|continues)\b", re.IGNORECASE),
    ),
    ("launchpad", re.compile(r"\blaunchpad\b", re.IGNORECASE), None),
)
_ALPHA_RE = re.compile(r"\balpha\b", re.IGNORECASE)
_ALPHA_SIGNAL_RE = re.compile(
    r"\b(airdrop|airdrops|list|lists|listed|listing|claim|claims|claimed|claiming)\b",
    re.IGNORECASE,
)
_AIRDROP_RE = re.compile(r"\bairdrop(s)?\b", re.IGNORECASE)
_EXCLUDE_RE = re.compile(r"trading competition", re.IGNORECASE)


class FetchError(Exception):
    """Raised when the Binance announcement endpoint cannot be used."""


@dataclass(frozen=True)
class Announcement:
    """One airdrop-related announcement."""

    article_id: int
    code: str
    title: str
    kind: str
    catalog_id: int
    catalog_name: str
    released: datetime

    @property
    def url(self) -> str:
        return ARTICLE_URL.format(code=self.code)

    @property
    def date(self) -> str:
        return self.released.strftime("%Y-%m-%d")

    def to_dict(self) -> dict:
        return {
            "id": self.article_id,
            "code": self.code,
            "title": self.title,
            "type": self.kind,
            "catalog": self.catalog_name,
            "date": self.released.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "url": self.url,
        }


def classify(title: str) -> Optional[str]:
    """Return the airdrop type for a title, or None if it is not an airdrop.

    Trading competitions are excluded first: they are not airdrops even
    when they carry an Alpha token name.
    """
    if _EXCLUDE_RE.search(title):
        return None
    for kind, pattern, guard in _TYPE_RULES:
        if pattern.search(title) and (guard is None or guard.search(title)):
            return kind
    if _ALPHA_RE.search(title):
        # "Alpha" alone is not an airdrop (feature news, deposit campaigns).
        if _ALPHA_SIGNAL_RE.search(title):
            return "alpha"
        return None
    if _AIRDROP_RE.search(title):
        return "airdrop"
    return None


def _articles_from_payload(payload: object) -> list[dict]:
    """Extract raw article dicts from a CMS list/query response.

    The response nests articles inside ``data.catalogs[].articles``.
    Anything unexpected raises FetchError instead of crashing later.
    """
    if not isinstance(payload, dict):
        raise FetchError("unexpected response: top level is not a JSON object")
    if payload.get("code") != "000000":
        raise FetchError(
            "Binance API returned code {!r}: {}".format(
                payload.get("code"), payload.get("message") or "no message"
            )
        )
    data = payload.get("data")
    if not isinstance(data, dict):
        raise FetchError("unexpected response: 'data' is missing or not an object")
    catalogs = data.get("catalogs")
    if not isinstance(catalogs, list):
        raise FetchError("unexpected response: 'data.catalogs' is not a list")

    articles: list[dict] = []
    for catalog in catalogs:
        if not isinstance(catalog, dict):
            continue
        items = catalog.get("articles")
        if isinstance(items, list):
            articles.extend(item for item in items if isinstance(item, dict))
    return articles


def _fetch_page(
    session: requests.Session, catalog_id: int, page_no: int
) -> list[dict]:
    """Fetch one page of a catalog, trying GET first and POST as fallback."""
    params = {
        "type": 1,
        "catalogId": catalog_id,
        "pageNo": page_no,
        "pageSize": PAGE_SIZE,
    }
    errors: list[str] = []

    # GET form: works from networks where the POST form is filtered.
    try:
        response = session.get(
            API_URL, params=params, timeout=REQUEST_TIMEOUT
        )
        if response.status_code == 200:
            return _articles_from_payload(response.json())
        errors.append(f"GET returned HTTP {response.status_code}")
    except requests.RequestException as exc:
        errors.append(f"GET failed: {exc}")
    except (ValueError, FetchError) as exc:
        errors.append(f"GET response unusable: {exc}")

    # POST form: the form the Binance website itself uses.
    try:
        response = session.post(
            API_URL,
            json={
                "catalogId": catalog_id,
                "pageNo": page_no,
                "pageSize": PAGE_SIZE,
            },
            timeout=REQUEST_TIMEOUT,
        )
        if response.status_code == 200:
            return _articles_from_payload(response.json())
        errors.append(f"POST returned HTTP {response.status_code}")
    except requests.RequestException as exc:
        errors.append(f"POST failed: {exc}")
    except (ValueError, FetchError) as exc:
        errors.append(f"POST response unusable: {exc}")

    raise FetchError(
        f"catalog {catalog_id} page {page_no}: " + "; ".join(errors)
    )


def _parse_article(
    raw: dict, catalog_id: int, catalog_name: str
) -> Optional[Announcement]:
    """Build an Announcement from one raw article dict, or None if unusable."""
    try:
        article_id = int(raw["id"])
        code = str(raw["code"])
        title = str(raw["title"]).strip()
        released_ms = int(raw["releaseDate"])
    except (KeyError, TypeError, ValueError):
        return None
    if not code or not title or released_ms <= 0:
        return None
    released = datetime.fromtimestamp(released_ms / 1000, tz=timezone.utc)
    kind = classify(title)
    if kind is None:
        return None
    return Announcement(
        article_id=article_id,
        code=code,
        title=title,
        kind=kind,
        catalog_id=catalog_id,
        catalog_name=catalog_name,
        released=released,
    )


def collect(
    days: int,
    kinds: set[str],
    max_pages: int,
    warn: object = sys.stderr,
) -> list[Announcement]:
    """Collect airdrop announcements from all catalogs within the window.

    Pages are read newest-first and stop as soon as a page is older than the
    window, so a short window costs only a few requests. A catalog that
    fails is reported and skipped; the others still contribute.
    """
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    seen: set[str] = set()
    items: list[Announcement] = []
    failed: list[str] = []

    with requests.Session() as session:
        session.headers.update({"User-Agent": USER_AGENT})
        for catalog_id, catalog_name in CATALOGS.items():
            page = 0
            covered = False
            while page < max_pages:
                page += 1
                try:
                    raw_articles = _fetch_page(session, catalog_id, page)
                except FetchError as exc:
                    print(f"warning: {exc}", file=warn)
                    failed.append(catalog_name)
                    break
                if not raw_articles:
                    break
                oldest: Optional[datetime] = None
                for raw in raw_articles:
                    ann = _parse_article(raw, catalog_id, catalog_name)
                    if ann is None:
                        continue
                    if oldest is None or ann.released < oldest:
                        oldest = ann.released
                    if ann.released < cutoff:
                        continue
                    if kinds and ann.kind not in kinds:
                        continue
                    if ann.code in seen:
                        continue
                    seen.add(ann.code)
                    items.append(ann)
                if oldest is not None and oldest < cutoff:
                    covered = True
                    break
                time.sleep(REQUEST_PAUSE)
            else:
                if page >= max_pages:
                    print(
                        f"note: stopped after {max_pages} pages for "
                        f"'{catalog_name}' without covering {days} days; "
                        f"pass --max-pages N to look further back.",
                        file=warn,
                    )
            _ = covered

    items.sort(key=lambda a: a.released, reverse=True)
    if failed and not items:
        raise FetchError(
            "could not read any announcement catalog: " + ", ".join(failed)
        )
    return items


def render_table(items: Iterable[Announcement]) -> str:
    """Render items as a readable table, followed by a numbered link list."""
    rows = [
        (str(n), ann.date, ann.kind, ann.title)
        for n, ann in enumerate(items, start=1)
    ]
    headers = ("#", "Date", "Type", "Title")
    widths = [len(h) for h in headers]
    for row in rows:
        for i, cell in enumerate(row):
            widths[i] = max(widths[i], len(cell))
    # Keep the title column bounded so the table stays readable.
    widths[3] = min(max(widths[3], len(headers[3])), 100)

    def fmt(row: tuple[str, str, str, str]) -> str:
        title = row[3]
        if len(title) > widths[3]:
            title = title[: widths[3] - 1] + "…"
        cells = (row[0], row[1], row[2], title)
        return "  ".join(cell.ljust(widths[i]) for i, cell in enumerate(cells)).rstrip()

    lines = [fmt(headers), "  ".join("-" * w for w in widths)]
    lines.extend(fmt(row) for row in rows)
    lines.append("")
    lines.append("Links:")
    for n, ann in enumerate(items, start=1):
        lines.append(f"  {n}. {ann.url}")
    return "\n".join(lines)


def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "List Binance airdrop announcements "
            "(Alpha, Launchpool, Megadrop, HODLer, Launchpad). "
            "Monitoring only: never trades, stakes, or claims."
        )
    )
    parser.add_argument(
        "--type",
        dest="types",
        action="append",
        choices=(*ALL_TYPES, "all"),
        default=None,
        metavar="TYPE",
        help=(
            "only show one airdrop type; repeatable "
            f"({', '.join(ALL_TYPES)}). Default: all"
        ),
    )
    parser.add_argument(
        "--days",
        type=int,
        default=DEFAULT_DAYS,
        metavar="N",
        help=f"only announcements from the last N days (default: {DEFAULT_DAYS})",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="output JSON instead of a table",
    )
    parser.add_argument(
        "--max-pages",
        type=int,
        default=DEFAULT_MAX_PAGES,
        metavar="N",
        help=(
            "maximum pages fetched per catalog "
            f"(default: {DEFAULT_MAX_PAGES})"
        ),
    )
    args = parser.parse_args(argv)
    if args.days < 1:
        parser.error("--days must be at least 1")
    if args.max_pages < 1:
        parser.error("--max-pages must be at least 1")
    return args


def main(argv: Optional[list[str]] = None) -> int:
    args = parse_args(argv)
    kinds = set(args.types) if args.types else {"all"}
    if "all" in kinds:
        kinds = set(ALL_TYPES)

    try:
        items = collect(
            days=args.days, kinds=kinds, max_pages=args.max_pages
        )
    except FetchError as exc:
        print(f"error: {exc}", file=sys.stderr)
        print(
            "Check your network connection and try again. "
            "This tool only reads Binance's public announcement pages.",
            file=sys.stderr,
        )
        return 1

    if not items:
        print(
            f"No airdrop announcements found in the last {args.days} day(s)."
        )
        return 0

    if args.json:
        print(json.dumps([a.to_dict() for a in items], indent=2, ensure_ascii=False))
    else:
        print(render_table(items))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
