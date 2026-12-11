"""
NMBS Mail Parser
================
Parst treindata uit NMBS/B-Europe bevestigingsmails.
Ondersteunt HTML- en platte-tekst-mails.

Herkende formaten:
  - NMBS e-ticket (belgiantrain.be)
  - B-Europe bevestiging
  - Go Pass bevestiging
  - NMBS abonnementsbevestiging
"""

import re
import uuid
import logging
from datetime import datetime, timezone
from typing import Optional
from html.parser import HTMLParser

log = logging.getLogger("spoortrack.parser")


# ── HTML → platte tekst ───────────────────────────────────
class _HTMLStripper(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        stripped = data.strip()
        if stripped:
            self.parts.append(stripped)

    def get_text(self) -> str:
        return "\n".join(self.parts)


def html_to_text(html: str) -> str:
    stripper = _HTMLStripper()
    stripper.feed(html)
    return stripper.get_text()


# ── Datum/tijd helpers ────────────────────────────────────
MONTH_NL = {
    "januari": 1, "februari": 2, "maart": 3, "april": 4,
    "mei": 5, "juni": 6, "juli": 7, "augustus": 8,
    "september": 9, "oktober": 10, "november": 11, "december": 12,
    "jan": 1, "feb": 2, "mrt": 3, "apr": 4,
    "jun": 6, "jul": 7, "aug": 8, "sep": 9, "okt": 10, "nov": 11, "dec": 12,
}

MONTH_FR = {
    "janvier": 1, "février": 2, "mars": 3, "avril": 4,
    "mai": 5, "juin": 6, "juillet": 7, "août": 8,
    "septembre": 9, "octobre": 10, "novembre": 11, "décembre": 12,
}


def parse_date_nl(text: str) -> Optional[str]:
    """
    Probeert een datum te extraheren uit strings als:
      "maandag 10 maart 2026"
      "10/03/2026"
      "2026-03-10"
    Geeft ISO-datum terug: "2026-03-10"
    """
    text = text.strip().lower()

    # ISO of DD/MM/YYYY
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", text)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"

    m = re.search(r"(\d{1,2})[/\-\.](\d{1,2})[/\-\.](\d{4})", text)
    if m:
        return f"{m.group(3)}-{int(m.group(2)):02d}-{int(m.group(1)):02d}"

    # "10 maart 2026" of "10 march 2026"
    all_months = {**MONTH_NL, **MONTH_FR}
    m = re.search(
        r"(\d{1,2})\s+(" + "|".join(all_months.keys()) + r")\s+(\d{4})",
        text,
    )
    if m:
        day = int(m.group(1))
        month = all_months[m.group(2)]
        year = int(m.group(3))
        return f"{year}-{month:02d}-{day:02d}"

    return None


def parse_time(text: str) -> Optional[str]:
    """Extraheert HH:MM uit tekst."""
    m = re.search(r"\b(\d{1,2})[h:](\d{2})\b", text)
    if m:
        return f"{int(m.group(1)):02d}:{m.group(2)}"
    return None


# ── Stationnamen normaliseren ─────────────────────────────
STATION_ALIASES = {
    "bruxelles-central": "Brussel-Centraal",
    "brussel centraal": "Brussel-Centraal",
    "brussels central": "Brussel-Centraal",
    "bruxelles-midi": "Brussel-Zuid",
    "brussel-midi": "Brussel-Zuid",
    "brussel zuid": "Brussel-Zuid",
    "brussels south": "Brussel-Zuid",
    "bruxelles-nord": "Brussel-Noord",
    "brussel noord": "Brussel-Noord",
    "brussels north": "Brussel-Noord",
    "antwerpen-centraal": "Antwerpen-Centraal",
    "antwerp central": "Antwerpen-Centraal",
    "anvers central": "Antwerpen-Centraal",
    "gent-sint-pieters": "Gent-Sint-Pieters",
    "gent sint-pieters": "Gent-Sint-Pieters",
    "ghent-st-pieters": "Gent-Sint-Pieters",
    "liège-guillemins": "Luik-Guillemins",
    "luik guillemins": "Luik-Guillemins",
    "liege guillemins": "Luik-Guillemins",
}


def normalize_station(name: str) -> str:
    key = name.strip().lower().replace("  ", " ")
    return STATION_ALIASES.get(key, name.strip().title())


# ── Trein ID normaliseren ─────────────────────────────────
def normalize_train_id(raw: str) -> str:
    """
    "IC 4332", "ic4332", "IC4332", "S2012", "s 2012" → "IC 4332" / "S 2012"
    """
    raw = raw.strip().upper().replace("  ", " ")
    m = re.match(r"^(IC|S|L|P|THA|EST)\s*(\d+)$", raw)
    if m:
        return f"{m.group(1)} {m.group(2)}"
    return raw


# ── Hoofd-parser ──────────────────────────────────────────

# Patronen gebaseerd op echte NMBS-mailformaten (NL/FR/EN)
PATTERNS = {
    # Trein: "IC 4332", "Trein: IC 4332", "Train : IC 4332"
    "train": [
        r"(?:trein|train|tren)[\s:]+([A-Z]{1,3}\s*\d{3,5})",
        r"\b(IC|S|L|P|THA|EST)\s*(\d{3,5})\b",
    ],
    # Datum
    "date": [
        r"(?:datum|date|vertrekdatum|departure date)[\s:]+(.{6,25})",
        r"(?:op|on|le|am)\s+(\w+\s+\d{1,2}\s+\w+\s+\d{4})",
        r"(\d{1,2}[\/\-\.]\d{1,2}[\/\-\.]\d{4})",
        r"(\d{4}-\d{2}-\d{2})",
    ],
    # Tijd
    "time": [
        r"(?:vertrek|departure|départ|abfahrt)[\s:]+(\d{1,2}[h:]\d{2})",
        r"\b(\d{1,2}[h:]\d{2})\b",
    ],
    # Van-station
    "from": [
        r"(?:van|from|de|ab)[\s:]+([A-ZÀ-Ü][A-Za-zÀ-ü\-\s]{2,30}?)(?:\s*[\n\r→\-–>]|\s+naar|\s+to|\s+à|\s+nach)",
        r"(?:vertrekstation|departure station|gare de départ)[\s:]+([A-ZÀ-Ü][A-Za-zÀ-ü\-\s]{2,30})",
    ],
    # Naar-station
    "to": [
        r"(?:naar|to|à|nach|vers)[\s:]+([A-ZÀ-Ü][A-Za-zÀ-ü\-\s]{2,30}?)(?:\s*[\n\r]|$)",
        r"(?:aankomststation|arrival station|gare d.arrivée)[\s:]+([A-ZÀ-Ü][A-Za-zÀ-ü\-\s]{2,30})",
    ],
    # Spoor/perron
    "platform": [
        r"(?:spoor|platform|quai|perron|gleis)[\s:]+(\w+)",
    ],
    # Prijs
    "price": [
        r"(?:prijs|price|prix|betaald|total|totaal)[\s:€]+(\d+[,\.]\d{2})",
        r"€\s*(\d+[,\.]\d{2})",
    ],
    # Boekingsnummer
    "booking_ref": [
        r"(?:boekingsnummer|booking|référence|referentie|order)[\s:#]+([A-Z0-9\-]{4,20})",
    ],
}


def _match_first(text: str, patterns: list[str]) -> Optional[str]:
    for pat in patterns:
        m = re.search(pat, text, re.IGNORECASE | re.MULTILINE)
        if m:
            # Pak de laatste groep die iets bevat
            groups = [g for g in m.groups() if g]
            return groups[-1].strip() if groups else m.group(0).strip()
    return None


def parse_nmbs_mail(
    body: str,
    subject: str = "",
    received_at: Optional[str] = None,
) -> list[dict]:
    """
    Parst een NMBS/B-Europe mail en geeft een lijst van ritten terug.
    Eén mail kan meerdere ritten bevatten (heen + terug, of meerdere benen).
    """
    # Normaliseer: strip HTML als nodig
    if "<html" in body.lower() or "<div" in body.lower() or "<td" in body.lower():
        text = html_to_text(body)
    else:
        text = body

    # Verwijder overbodige witruimte
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r"[ \t]{2,}", " ", text)

    log.debug(f"Geparste tekst ({len(text)} chars):\n{text[:500]}")

    # Splits op "heenreis" / "terugreis" / "leg" markers voor meerdere segmenten
    segments = _split_segments(text)
    trips = []

    for seg in segments:
        trip = _parse_segment(seg, subject=subject, received_at=received_at)
        if trip:
            trips.append(trip)

    # Fallback: probeer als één geheel te parsen als niets gevonden
    if not trips:
        trip = _parse_segment(text, subject=subject, received_at=received_at)
        if trip:
            trips.append(trip)

    return trips


def _split_segments(text: str) -> list[str]:
    """Splitst op heenreis/terugreis-markeringen."""
    markers = [
        r"(?:heenreis|outward journey|aller|hinfahrt)",
        r"(?:terugreis|return journey|retour|rückfahrt)",
        r"(?:rit\s+\d|leg\s+\d|trajet\s+\d)",
    ]
    pattern = "|".join(markers)
    parts = re.split(pattern, text, flags=re.IGNORECASE)
    if len(parts) > 1:
        return [p.strip() for p in parts if p.strip()]
    return [text]


def _parse_segment(
    text: str,
    subject: str = "",
    received_at: Optional[str] = None,
) -> Optional[dict]:
    """Parst één segment (rit) uit tekst."""
    combined = f"{subject}\n{text}"

    # Trein
    raw_train = _match_first(combined, PATTERNS["train"])
    if not raw_train:
        return None  # zonder trein heeft het geen zin
    # Combineer IC + nummer als twee groepen
    m = re.search(r"\b(IC|S|L|P|THA|EST)\s*(\d{3,5})\b", raw_train, re.IGNORECASE)
    if m:
        train_id = normalize_train_id(f"{m.group(1)}{m.group(2)}")
    else:
        train_id = normalize_train_id(raw_train)

    # Datum
    raw_date = _match_first(combined, PATTERNS["date"])
    departure_date = parse_date_nl(raw_date) if raw_date else None

    # Tijd
    raw_time = _match_first(combined, PATTERNS["time"])
    departure_time = parse_time(raw_time) if raw_time else None

    # Stations
    raw_from = _match_first(combined, PATTERNS["from"])
    raw_to   = _match_first(combined, PATTERNS["to"])
    from_station = normalize_station(raw_from) if raw_from else "Onbekend"
    to_station   = normalize_station(raw_to)   if raw_to   else "Onbekend"

    # Overige velden
    platform    = _match_first(combined, PATTERNS["platform"])
    price_raw   = _match_first(combined, PATTERNS["price"])
    booking_ref = _match_first(combined, PATTERNS["booking_ref"])

    price = None
    if price_raw:
        try:
            price = float(price_raw.replace(",", "."))
        except ValueError:
            pass

    # Bepaal type trein
    train_type = train_id.split()[0] if train_id else "IC"

    now = datetime.now(timezone.utc)
    trip = {
        "id": str(uuid.uuid4()),
        "train_id": train_id,
        "train_type": train_type,
        "from_station": from_station,
        "to_station": to_station,
        "departure_date": departure_date,
        "departure_time": departure_time,
        "platform": platform,
        "price": price,
        "booking_ref": booking_ref,
        "source": "email",
        "received_at": received_at or now.isoformat(),
        "created_at": now.isoformat(),
        # iRail-velden — worden later ingevuld
        "delay_minutes": None,
        "delay_reason": None,
        "actual_departure": None,
        "status": "scheduled",
    }

    # Markeer als verleden als datum in het verleden
    if departure_date:
        try:
            dep = datetime.strptime(departure_date, "%Y-%m-%d").replace(tzinfo=timezone.utc)
            if dep.date() < now.date():
                trip["status"] = "past"
            elif dep.date() == now.date():
                trip["status"] = "today"
            else:
                trip["status"] = "upcoming"
        except ValueError:
            pass

    return trip
