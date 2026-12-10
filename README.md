# Binance Airdrop Monitor

A small command-line tool that reads Binance's official announcements and
lists airdrop-related items: **Alpha airdrops, Launchpool, Megadrop, HODLer
Airdrops and Launchpad**.

**Monitoring only.** This tool never trades, stakes, or claims anything. It
needs no API key and no login.

> **Important:** Alpha airdrops can only be claimed in the Binance App.
> This tool only tells you that an airdrop was announced — claiming is
> always up to you, in the App.

## Data source

Binance's public announcement CMS endpoint — the same endpoint the
announcement pages on binance.com use:

```
GET https://www.binance.com/bapi/composite/v1/public/cms/article/list/query
```

Announcements are read from these catalogs:

| Catalog ID | Catalog |
| --- | --- |
| 48 | New Cryptocurrency Listing |
| 49 | Latest Binance News |
| 93 | Latest Activities |
| 128 | Crypto Airdrop |

Only what the live API returns is shown. No airdrops, rewards, or figures
are invented. If nothing was announced in the requested window, the tool
says so instead of showing stale items.

## Install

Python 3.9+.

```bash
git clone https://github.com/cylwork666-dev/binance-airdrop-monitor.git
cd binance-airdrop-monitor
pip install -r requirements.txt
```

## Usage

```bash
# Airdrops from the last 7 days (default)
python binance_airdrop_monitor.py

# Only HODLer airdrops from the last 30 days
python binance_airdrop_monitor.py --type hodler --days 30

# Only Alpha airdrops from the last 30 days
python binance_airdrop_monitor.py --type alpha --days 30

# Only Launchpool announcements, as JSON
python binance_airdrop_monitor.py --type launchpool --days 90 --json

# Several types at once
python binance_airdrop_monitor.py --type alpha --type megadrop --days 30
```

Options:

| Flag | Description |
| --- | --- |
| `--type TYPE` | Only one airdrop type: `alpha`, `launchpool`, `megadrop`, `hodler`, `launchpad`, `airdrop`. Repeatable. Default: all types. |
| `--days N` | Only announcements from the last N days. Default: `7`. |
| `--json` | Output JSON instead of a table. |
| `--max-pages N` | Maximum pages fetched per catalog (default: `10`). Pages are read newest-first and stop as soon as they are older than the window, so a short window costs only a few requests. |

## Example output

Sample output — `python binance_airdrop_monitor.py --type hodler --days 500`,
run on 2026-12-11 (truncated to the first 5 rows; the full run returned
40 HODLer announcements):

```
#   Date        Type    Title
--  ----------  ------  ----------------------------------------------------------------------------------------------------
1   2026-06-30  hodler  Introducing OpenGradient (OPG) on Binance HODLer Airdrops! Earn OPG With Retroactive BNB Simple Ear…
2   2026-05-29  hodler  Introducing Genius Terminal (GENIUS) on Binance HODLer Airdrops! Earn GENIUS With Retroactive BNB S…
3   2026-05-21  hodler  Introducing Gensyn (AIGENSYN) on Binance HODLer Airdrops! Earn AIGENSYN With Retroactive BNB Simple…
4   2026-04-28  hodler  Introducing USD.AI (CHIP) on Binance HODLer Airdrops! Earn CHIP With Retroactive BNB Simple Earn Su…
5   2026-03-18  hodler  Introducing Fabric Protocol (ROBO) on Binance HODLer Airdrops! Earn ROBO With Retroactive BNB Simpl…

Links:
  1. https://www.binance.com/en/support/announcement/detail/b026c9829d28459cb1f1a95000960a08
  2. https://www.binance.com/en/support/announcement/detail/455eedc320bd43e28e2326f58d4aac2a
  ...
```

JSON output (`--json`) returns one object per announcement:

```json
[
  {
    "id": 288567,
    "code": "58d55610f5954d6c867bfa71658585dd",
    "title": "Important Notice on PREDICT Airdrop Token Allocation",
    "type": "airdrop",
    "catalog": "Latest Binance News",
    "date": "2026-10-28T10:00:06Z",
    "url": "https://www.binance.com/en/support/announcement/detail/58d55610f5954d6c867bfa71658585dd"
  }
]
```

When nothing was announced in the window:

```
No airdrop announcements found in the last 7 day(s).
```

## How items are classified

Classification is by announcement title:

- `launchpool` / `megadrop` / `hodler` / `launchpad` — the title names the
  program. Launchpool and HODLer items must also look like real program
  announcements ("Introducing ..." / "Farm ...", "... Airdrop Continues
  ..."), so general promotions and quizzes that merely mention the product
  names are not listed as airdrops.
- `alpha` — the title mentions Alpha **and** an airdrop, a listing, or a
  claim (for example, "Binance Alpha Lists ..."). Alpha feature news and
  deposit campaigns are not airdrops and are left out.
- `airdrop` — the title mentions an airdrop but none of the programs above
  (for example, airdrop carnivals and third-party airdrop support).
- Trading competitions are never airdrops and are always excluded, even
  when they carry an Alpha token name.

## Honest limitations

- **Not every Alpha airdrop appears here.** Some Alpha airdrops are
  announced primarily inside the Binance App and never appear as a
  standalone announcement article. Always check the App for claim
  eligibility and deadlines — this tool is a monitor, not the source of
  truth for claiming.
- **Airdrop announcements can be quiet for weeks.** In quiet markets there
  may be no Launchpool, Megadrop, or HODLer announcements at all; an empty
  result means none were announced, not that the tool is broken.
- **Binance may change its announcement API.** If the endpoint changes
  shape or starts rejecting requests, the tool prints a clear error
  instead of crashing. It tries the GET form first and falls back to the
  POST form the Binance website itself uses.

## License

MIT. See [LICENSE](LICENSE).
