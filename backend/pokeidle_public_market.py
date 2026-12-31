"""NAm's public, read-only market scanner. No requests to PokeIdle itself.

Only query the published PokeMulti price table, with no cookies, credentials,
private APIs, browser automation, trading actions, or access-control workarounds.
The game terms (section 5, Dec 28 2026) permit data lookups/analysis but prohibit
external gameplay commands. Direct game requests are deliberately not implemented.
"""
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
import logging
import re
from urllib.error import HTTPError
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.robotparser import RobotFileParser
from zoneinfo import ZoneInfo

from .reward_tracker import quote_with_price_change

SOURCE_URL = "https://pokemulti.app/hoje/"
ROBOTS_URL = "https://pokemulti.app/robots.txt"
SOURCE_NAME = "PokeMulti public 7-day Gem sales average"
CACHE_KEY = "pokeidle_public_market_scan_v1"
TRACKER_KEY = "pokeidle_tracker_observation_v1"
USER_AGENT = "NAmMarketReadOnly/1.0"
MAX_AGE = timedelta(hours=24)
MAX_BYTES = 2_000_000
BRASILIA = ZoneInfo("America/Sao_Paulo")
log = logging.getLogger(__name__)

ALIASES = {
    "bronze boss token": "Boss Token",
    "boss token": "Boss Token",
    "fragmento de chave": "Key Fragment",
    "fragmento de shiny stone": "Shiny Stone Fragment",
    "fragmento de bicicleta": "Bicycle Fragment",
    "osso do sacrifício": "Sacrifice Bone",
    "fragmento de mega stone": "Mega Stone Fragment",
    "fragmento de mega shiny stone": "Mega Shiny Stone Fragment",
    "fragmento de z-move": "Z-Move Fragment",
    "aoe tm disk piece": "AoE TM Disk Piece",
    "fragmento de ovo shiny": "Shiny Egg Fragment",
    "safari ticket": "Safari Ticket",
    "mystic ticket": "Mystic Ticket",
}
ALIASES.update({name.casefold(): name for name in list(ALIASES.values())})


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def public_get(url):
    # Fixed allowlist: never follow URLs from the remote page.
    if url not in (SOURCE_URL, ROBOTS_URL):
        raise ValueError("Unknown public source")
    with build_opener(NoRedirect()).open(
        Request(url, headers={"User-Agent": USER_AGENT, "Accept": "text/html,text/plain"}),
        timeout=10,
    ) as response:
        data = response.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise ValueError("Source response too large")
        return data.decode(response.headers.get_content_charset() or "utf-8", errors="strict")


class PageTables(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.text = []
        self.tables = []
        self.table = self.row = self.cell = None
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skip += 1
        if self.skip:
            return
        if tag == "table":
            self.table = {"context": " ".join(self.text)[-2400:], "rows": []}
        elif tag == "tr" and self.table is not None:
            self.row = []
        elif tag in ("td", "th") and self.row is not None:
            self.cell = []

    def handle_data(self, data):
        if self.skip:
            return
        clean = data.strip()
        if clean:
            self.text.append(clean)
            if self.cell is not None:
                self.cell.append(clean)

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip = max(0, self.skip-1)
            return
        if self.skip:
            return
        if tag in ("td", "th") and self.cell is not None and self.row is not None:
            self.row.append(" ".join(self.cell))
            self.cell = None
        elif tag == "tr" and self.row is not None and self.table is not None:
            self.table["rows"].append(self.row)
            self.row = None
        elif tag == "table" and self.table is not None:
            self.tables.append(self.table)
            self.table = self.row = self.cell = None


def snapshot_time(text, now):
    match = re.search(r"lido\s+em\s+(\d{1,2})/(\d{1,2})(?:/(\d{4}))?\s*,?\s*às\s*(\d{1,2})h(\d{2})", text, re.I)
    if not match:
        raise ValueError("No explicit market snapshot date")
    day, month, year, hour, minute = match.groups()
    local = now.astimezone(BRASILIA)
    candidates = []
    for y in ([int(year)] if year else [local.year-1, local.year, local.year+1]):
        try:
            candidates.append(datetime(y, int(month), int(day), int(hour), int(minute), tzinfo=BRASILIA).astimezone(timezone.utc))
        except ValueError:
            continue
    if not candidates:
        raise ValueError("Invalid market snapshot date")
    stamp = min(candidates, key=lambda at: abs(at-now))
    if stamp > now + timedelta(minutes=5):
        raise ValueError("Future market timestamp")
    return stamp


def parse_page(html, now):
    page = PageTables()
    page.feed(html)
    prose = " ".join(page.text)
    if re.search(r"(?:esta\s+página\s+não\s+é\s+atualizada|preço\s+dos\s+itens\s+em\s+pausa|page\s+(?:has\s+not\s+been|is\s+not)\s+updated)", prose, re.I):
        return {"status":"paused", "message":"Public source reports updates are paused."}
    at = snapshot_time(prose, now)
    if now - at > MAX_AGE:
        return {"status":"stale", "sourceAt":at.isoformat(), "message":"Public prices are over 24 hours old."}
    tables = []
    for table in page.tables:
        context = table["context"].casefold()
        # Only the table explicitly introduced as *7-day GEM sales averages*.
        marker = list(re.finditer(r"preço\s+médio\s+de\s+venda\s+em\s+(gemas|coins)\s+nos\s+últimos\s+7\s+dias", context))
        rows = table["rows"]
        if marker and marker[-1].group(1) == "gemas" and rows and len(rows[0]) >= 2 and "preço médio" in rows[0][1].casefold():
            tables.append(rows)
    if len(tables) != 1:
        raise ValueError("Cannot identify exactly one 7-day Gem-price table")
    quotes = {}
    for row in tables[0][1:]:
        if len(row) < 2:
            continue
        name = ALIASES.get(" ".join(row[0].split()).casefold())
        if not name:
            continue
        raw = row[1].strip()
        if not re.fullmatch(r"(?:[0-9]+|[0-9]{1,3}(?:\.[0-9]{3})+)", raw):
            continue
        price = int(raw.replace(".", ""))
        if not 0 < price <= 10**12:
            continue
        if name in quotes and quotes[name]["gems"] != price:
            raise ValueError("Conflicting prices in public market table")
        quotes[name] = {"gems":price, "at":at.isoformat(), "source":SOURCE_NAME}
    if not quotes:
        raise ValueError("No tracked Gem prices in public table")
    return {"status":"ok", "sourceAt":at.isoformat(), "quotes":quotes}


def scan_public_market(now, fetch=public_get):
    checked = {"checkedAt":now.isoformat(), "source":SOURCE_NAME, "url":SOURCE_URL}
    try:
        try:
            robots = fetch(ROBOTS_URL)
        except HTTPError as exc:
            if exc.code != 404:
                raise
            robots = ""
        parser = RobotFileParser()
        parser.parse(robots.splitlines())
        delay = parser.crawl_delay(USER_AGENT)
        rate = parser.request_rate(USER_AGENT)
        if not parser.can_fetch(USER_AGENT, SOURCE_URL) or (delay is not None and delay > 3600) or (rate is not None and rate.seconds > 3600 * rate.requests):
            return {**checked, "status":"blocked", "message":"Public source does not permit this scan frequency."}
        return {**checked, **parse_page(fetch(SOURCE_URL), now)}
    except Exception as exc:
        # No retries, authentication attempts, or bypasses. Keep prior prices.
        log.info("Public PokeIdle market scan unavailable: %s", type(exc).__name__)
        return {**checked, "status":"unavailable", "message":"Public price source could not be validated."}


def retain_last_quotes(previous, scan):
    result = {**scan}
    quotes = dict((previous or {}).get("quotes", {}))
    for name, quote in scan.get("quotes", {}).items():
        older = quotes.get(name)
        if not older or datetime.fromisoformat(quote["at"]) > datetime.fromisoformat(older["at"]):
            quotes[name] = quote_with_price_change(older, quote)
    result["quotes"] = quotes
    if quotes:
        result["lastSuccessAt"] = max((quote["at"] for quote in quotes.values()), key=datetime.fromisoformat)
    return result


def poll_public_market():
    """One shared HTTP lookup per scheduler hour, not one per account."""
    from sqlalchemy import select
    from .db import SessionLocal
    from .models import Setting, User
    with SessionLocal() as db:
        ids = db.scalars(select(Setting.user_id).where(Setting.key == TRACKER_KEY).distinct()).all()
    if not ids:
        return
    now = datetime.now(timezone.utc)
    # Persisted throttle prevents restarts from triggering repeated requests.
    with SessionLocal() as db:
        caches = db.scalars(select(Setting).where(Setting.key == CACHE_KEY)).all()
        latest = max((datetime.fromisoformat(row.value["checkedAt"]) for row in caches
                      if isinstance(row.value, dict) and row.value.get("checkedAt")), default=None)
    if latest and now - latest < timedelta(hours=1):
        return
    scan = scan_public_market(now)
    with SessionLocal() as db:
        for uid in ids:
            if db.scalar(select(User.id).where(User.id == uid).with_for_update()) is None:
                continue
            row = db.scalar(select(Setting).where(Setting.user_id == uid, Setting.key == CACHE_KEY))
            value = retain_last_quotes(row.value if row else {}, scan)
            if row:
                row.value = value
            else:
                db.add(Setting(user_id=uid, key=CACHE_KEY, value=value))
        db.commit()

