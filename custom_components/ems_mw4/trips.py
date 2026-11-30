"""Fahrten aus dem Kalender: Termine mit voller Adresse, Abfahrt, Rückkehr und Energiebedarf.

Reine Funktionen. Ein Termin zählt nur als Fahrt, wenn sein Ort Koordinaten oder eine
Adresse mit Postleitzahl hat und mehr als 5 km entfernt liegt.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
import math
import re
from typing import Any

from .const import SLOT_MIN, Params

_PLZ = re.compile(r"\b\d{5}\b")


def is_address(location: str | None) -> bool:
    return bool(location and _PLZ.search(location))


# Online-Termine haben im Ortsfeld „online“, einen Link oder den Namen des Konferenzdienstes (Roy: keine Fahrt)
_ONLINE_RE = re.compile(r"online|https?://|www\.|teams|zoom|webex|bigbluebutton|meet\.", re.IGNORECASE)


def geocode_query(location: str | None) -> str | None:
    """Ortstext für die Adresssuche, wenn Microsoft keine Koordinaten liefert (Roy 30.11.2026).

    Der Ortsvorschlag vom iPhone kommt nach der Synchronisierung nur als Text an, etwa
    „IHK Osnabrück … (Neuer Graben 38, , Osnabrück  NI)“. Steht in Klammern eine Anschrift mit
    Hausnummer, wird nur sie gesucht. None bei leerem Feld und Online-Terminen.
    """
    text = " ".join((location or "").split())
    if len(text) < 3 or _ONLINE_RE.search(text):
        return None
    inner = re.search(r"\(([^()]*\d[^()]*)\)\s*$", text)
    if inner:
        text = inner.group(1)
    parts = [part.strip() for part in text.split(",") if part.strip()]
    return ", ".join(parts) or None


# „#übernachtung“, „#übernachten“, „#uebernacht…“ usw. (Roy 20.11.2026: „#übernachten“ wurde nicht erkannt)
_OVERNIGHT_RE = re.compile(r"#(?:ü|ue|&uuml;|&#252;)bernacht")


def is_overnight(text: str) -> bool:
    return bool(_OVERNIGHT_RE.search(text.lower()))


# „#ohneauto“ (auch „#ohne-auto“, „#ohne_auto“): Roy fährt nicht mit dem eigenen Auto (Bahn, Mitfahrt;
# Roy 25.11.2026). Der Termin ist keine Fahrt, zählt für die Heizung aber weiter als Abwesenheit.
_NO_CAR_RE = re.compile(r"#ohne[-_]?auto")


def is_no_car(text: str) -> bool:
    return bool(_NO_CAR_RE.search(text.lower()))


def _day_time(day: date, hours: float, tz: Any) -> datetime:
    return datetime.combine(day, time(int(hours), int(round(hours % 1 * 60))), tzinfo=tz)


def parse_events(events: list[dict[str, Any]], now: datetime, p: Params | None = None) -> list[dict[str, Any]]:
    """Kalendereinträge zu Aufenthalten am Zielort.

    - Termin mit Uhrzeit am selben Tag: ein Aufenthalt von Beginn bis Ende.
    - Ganztägig: je Tag abwesend von 7 bis 17 Uhr (einstellbar), feste Abfahrt und Rückkehr.
    - Mehrtägig mit Uhrzeit: tägliche Hin- und Rückfahrt, erster Tag ab Beginn, letzter Tag bis Ende.
    - „#übernachtung" in Titel oder Notizen: einmal hin, einmal zurück, dazwischen durchgehend abwesend.
      Gilt auch für zwei getrennte Termine an aufeinanderfolgenden Tagen (Roy 25.10.): Markierung an einem genügt.
    - „#ohneauto" in Titel oder Notizen: Aufenthalt bekommt „no_car“ und ist keine Fahrt (build_trips lässt ihn
      weg). Bei per Übernachtung verbundenen Terminen genügt die Markierung an einem, wie bei „#übernachtung".
    Ohne Koordinaten oder Adresse mit Postleitzahl ist ein Termin keine Fahrt.
    """
    p = p or Params()
    visits: list[dict[str, Any]] = []
    for event in events:
        start, end, location = event.get("start"), event.get("end"), (event.get("location") or "").strip()
        coords = event.get("coords")
        if not isinstance(start, str) or not isinstance(end, str):
            continue
        if not coords and not is_address(location):
            continue
        text = f"{event.get('summary') or ''} {event.get('description') or ''}".lower()
        overnight = is_overnight(text)
        base = {"summary": event.get("summary") or "", "address": location or coords, "coords": coords,
                "overnight": overnight, "no_car": is_no_car(text)}
        try:
            if "T" not in start:  # ganztägig, Ende ist der Tag danach
                first, last = date.fromisoformat(start[:10]), date.fromisoformat(end[:10]) - timedelta(days=1)
                begin, finish, all_day = None, None, True
            else:
                begin, finish = datetime.fromisoformat(start), datetime.fromisoformat(end)
                first, last, all_day = begin.astimezone(now.tzinfo).date(), finish.astimezone(now.tzinfo).date(), False
        except ValueError:
            continue
        if last < first:
            last = first
        if (last - first).days > 31:
            continue
        if not all_day and (first == last or finish - begin < timedelta(hours=24)):
            visits.append({**base, "start": begin, "end": finish, "depart_fixed": None, "back_fixed": None})
            continue
        go, home = p.allday_depart_h, p.allday_back_h
        if overnight:
            visits.append({
                **base, "start": begin or _day_time(first, go, now.tzinfo), "end": finish or _day_time(last, home, now.tzinfo),
                "depart_fixed": None if begin else _day_time(first, go, now.tzinfo),
                "back_fixed": None if finish else _day_time(last, home, now.tzinfo),
            })
            continue
        day = first
        while day <= last:
            early = begin if (begin and day == first) else None
            late = finish if (finish and day == last) else None
            visits.append({
                **base, "start": early or _day_time(day, go, now.tzinfo), "end": late or _day_time(day, home, now.tzinfo),
                "depart_fixed": None if early else _day_time(day, go, now.tzinfo),
                "back_fixed": None if late else _day_time(day, home, now.tzinfo),
            })
            day += timedelta(days=1)
    visits.sort(key=lambda v: v["start"])
    # Doppelte Einträge (gleicher Ort, gleiche Zeit, z. B. überlappende Mehrtagestermine) zählen nur einmal
    seen: set[tuple[Any, Any, Any]] = set()
    unique = []
    for v in visits:
        key = (v["start"], v["end"], v["coords"] or v["address"])
        if key not in seen:
            seen.add(key)
            unique.append(v)
    visits = unique
    # Übernachtung verbindet Termine an aufeinanderfolgenden Tagen zu einer Reise: „#ohneauto“ an einem gilt für alle
    changed = True
    while changed:
        changed = False
        for a, b in zip(visits, visits[1:]):
            linked = (a["overnight"] or b["overnight"]) and (b["start"].date() - a["end"].date()).days == 1
            if linked and a["no_car"] != b["no_car"]:
                a["no_car"] = b["no_car"] = True
                changed = True
    return [v for v in visits if v["start"] > now]


def no_car_visits(visits: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Termine mit „#ohneauto“ zur Anzeige (keine Fahrt, kein Ladebedarf)."""
    return [{"summary": v["summary"], "beginn": v["start"].isoformat(), "ende": v["end"].isoformat()}
            for v in visits if v.get("no_car")]


def _event_span(event: dict[str, Any], tz: Any, p: Params) -> tuple[date, date, datetime, datetime] | None:
    """Erster und letzter Tag eines Termins samt Beginn und Ende (ganztägig: 7 bis 17 Uhr)."""
    start, end = event.get("start"), event.get("end")
    if not isinstance(start, str) or not isinstance(end, str):
        return None
    try:
        if "T" not in start:
            first, last = date.fromisoformat(start[:10]), date.fromisoformat(end[:10]) - timedelta(days=1)
            last = max(last, first)
            return first, last, _day_time(first, p.allday_depart_h, tz), _day_time(last, p.allday_back_h, tz)
        begin, finish = datetime.fromisoformat(start).astimezone(tz), datetime.fromisoformat(end).astimezone(tz)
    except ValueError:
        return None
    return begin.date(), max(finish.date(), begin.date()), begin, finish


def absence(events: list[dict[str, Any]], now: datetime, p: Params | None = None) -> dict[str, Any] | None:
    """Längere Abwesenheit aus „#übernachtung“-Terminen (Roy 26.10.2026), auch ohne Adresse.

    Ein markierter Termin über mehrere Tage: Nächte vom ersten bis zum vorletzten Tag. Ein markierter Termin an
    einem Tag: die Nacht danach. Ab away_min_nights Nächten am Stück: Absenken ab away_setback_before_h vor der
    Abfahrt bis away_reheat_before_h vor der Rückkehr. Rückkehr = Ende des letzten Termins am Tag nach der
    letzten Nacht, sonst dort 17 Uhr.
    """
    p = p or Params()
    tz = now.tzinfo
    nights: dict[date, datetime] = {}  # Nacht -> Beginn des Termins, der sie markiert
    day_end: dict[date, datetime] = {}  # spätestes Terminende je Tag (alle Termine)
    for event in events:
        span = _event_span(event, tz, p)
        if span is None:
            continue
        first, last, begin, finish = span
        if (last - first).days > 60:
            continue
        day_end[last] = max(day_end.get(last, finish), finish)
        text = f"{event.get('summary') or ''} {event.get('description') or ''}".lower()
        if not is_overnight(text):
            continue
        day = first
        while day < last or day == first:
            nights.setdefault(day, begin)
            nights[day] = min(nights[day], begin)
            if day >= last:
                break
            day += timedelta(days=1)
    for night in sorted(nights):
        if night - timedelta(days=1) in nights:
            continue  # nicht Beginn einer Folge
        count, last_night = 0, night
        while last_night + timedelta(days=count) in nights:
            count += 1
        last_night = night + timedelta(days=count - 1)
        if count < p.away_min_nights:
            continue
        home_day = last_night + timedelta(days=1)
        back = day_end.get(home_day) or _day_time(home_day, p.allday_back_h, tz)
        depart = nights[night]
        lower, reheat = depart - timedelta(hours=p.away_setback_before_h), back - timedelta(hours=p.away_reheat_before_h)
        # kurze Abwesenheit: mindestens away_min_setback_h absenken, das Wiederaufheizen beginnt dann später
        # (weniger ausgekühlt); bleibt bis zur Rückkehr nicht genug Zeit, gar nicht absenken
        reheat = max(reheat, lower + timedelta(hours=p.away_min_setback_h))
        # bis zur Rückkehr sichtbar bleiben (Aufheiz-Boost braucht die Zeiten)
        if back <= now or back - reheat < timedelta(hours=p.away_boost_end_before_h):
            continue
        return {"naechte": count, "abfahrt": depart, "rueckkehr": back, "absenken_ab": lower, "aufheizen_ab": reheat}
    return None


def _hop_km(a: str | None, b: str | None) -> float:
    """Geschätzte Straßenentfernung zwischen zwei Zielen: Luftlinie mal 1,3."""
    try:
        lat1, lon1 = (math.radians(float(x)) for x in (a or "").split(","))
        lat2, lon2 = (math.radians(float(x)) for x in (b or "").split(","))
    except ValueError:
        return 0.0
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(h)) * 1.3


FOLLOW_TRIP_H = 36  # nächste Fahrt gilt als Folgetag, wenn sie so bald nach der Rückkehr startet


def build_trips(visits: list[dict[str, Any]], routes: dict[str, dict[str, Any]], p: Params) -> list[dict[str, Any]]:
    """Aufenthalte zu Fahrten: Abfahrt, Rückkehr, Energie. Lohnt die Heimfahrt zwischen zwei Terminen nicht, werden sie zur Kette."""
    legs = []
    for visit in visits:
        if visit.get("no_car"):
            continue  # „#ohneauto“: Roy fährt nicht mit dem eigenen Auto
        route = routes.get(visit["address"])
        if not route or route.get("km") is None or route.get("min") is None:
            continue
        if route["km"] <= p.trip_min_km or route["km"] > 600:
            continue
        travel = timedelta(minutes=route["min"])
        legs.append({
            **visit, "km_hin": route["km"], "km_rueck": route["km"], "fahrzeit_min": round(route["min"]),
            "min_rueck": route["min"],
            "km": round(2 * route["km"], 1),
            "abfahrt": visit["depart_fixed"] or visit["start"] - travel - timedelta(minutes=p.trip_buffer_min),
            # Rückkehr: Ende + Nachlauf am Termin + Heimfahrt mit Verkehrszuschlag (Feierabendverkehr, Roy 15.10.)
            "rueckkehr": visit["back_fixed"] or (
                visit["end"] + timedelta(minutes=p.trip_return_buffer_min) + travel * p.trip_return_traffic),
        })
    legs.sort(key=lambda t: t["abfahrt"])
    out: list[dict[str, Any]] = []
    for leg in legs:
        prev = out[-1] if out else None
        # Kette, wenn eine Heimfahrt dazwischen weniger als eine Stunde zu Hause ließe
        stay = None if prev is None else (
            leg["start"] - prev["end"]
            - timedelta(minutes=prev["min_rueck"] + leg["min_rueck"] + p.trip_buffer_min)
        )
        # Übernachtung: Termin heute und morgen, einer davon markiert -> keine Heimfahrt dazwischen
        night = prev is not None and (prev.get("overnight") or leg.get("overnight")) and (
            leg["start"].date() - prev["end"].date()).days == 1
        if prev is not None and (night or stay < timedelta(minutes=p.trip_home_stay_min)) and leg["start"] >= prev["start"]:
            same = leg["address"] == prev["address"]
            hop = 0.0 if same else _hop_km(prev["coords"], leg["coords"])
            prev["km"] = round(prev["km"] - prev["km_rueck"] + hop + leg["km_rueck"], 1)
            prev["km_rueck"], prev["min_rueck"] = leg["km_rueck"], leg["min_rueck"]
            prev["summary"] = f"{prev['summary']} + {leg['summary']}"
            prev["end"], prev["rueckkehr"] = leg["end"], max(prev["rueckkehr"], leg["rueckkehr"])
            prev["address"], prev["coords"], prev["kette"] = leg["address"], leg["coords"], True
            prev["overnight"] = leg.get("overnight")  # weitere Nacht nur, wenn auch dieser Termin markiert ist
        else:
            out.append({**leg, "kette": False})
    for trip in out:
        trip["kwh"] = round(trip["km"] * p.car_kwh_per_100km / 100.0, 1)
    # Folgetag-Puffer (Roy 15.10.): Steht am nächsten Tag die nächste Fahrt an, wird deren Energie vor dieser
    # Fahrt schon mitgeladen. Vergisst man abends das Anstecken, reicht es trotzdem.
    for trip, nxt in zip(out, out[1:] + [None]):
        follow = nxt is not None and nxt["abfahrt"] - trip["rueckkehr"] <= timedelta(hours=FOLLOW_TRIP_H)
        trip["folge_kwh"] = nxt["kwh"] if follow else 0.0
    return out


def with_routes(
    visits: list[dict[str, Any]], routes: dict[str, dict[str, Any]], slots: list[datetime], p: Params
) -> list[dict[str, Any]]:
    """Fahrten im Planfenster samt Slot-Indizes."""
    step = timedelta(minutes=SLOT_MIN)
    out = []
    for trip in build_trips(visits, routes, p):
        if trip["abfahrt"] < slots[0] or trip["abfahrt"] >= slots[-1] + step:
            continue
        out.append({
            # Laden muss trip_ready_min vor der Abfahrt fertig sein (Roy 18.10.)
            **trip, "dep_index": max(0, int((trip["abfahrt"] - timedelta(minutes=p.trip_ready_min) - slots[0]) / step)),
            "back_index": min(len(slots), int((trip["rueckkehr"] - slots[0]) / step) + 1),
        })
    return out


def drop_finished(trips: list[dict[str, Any]], now: datetime, connected: bool) -> list[dict[str, Any]]:
    """Ist das Auto angesteckt, sind bereits begonnene Fahrten vorbei – auch wenn der Kalender eine spätere
    Rückkehr erwartet (Termin früher zu Ende). Ihr Verbrauch steckt dann schon im Ladestand."""
    if not connected:
        return trips
    return [t for t in trips if t["abfahrt"] > now]


def ongoing_trips(
    visits: list[dict[str, Any]], routes: dict[str, dict[str, Any]], now: datetime, p: Params
) -> list[dict[str, Any]]:
    """Fahrten, die schon begonnen haben und noch laufen (Abfahrt vorbei, Rückkehr noch nicht).

    Fallen aus dem Planfenster heraus, werden aber gebraucht, um „unterwegs“ zu erkennen (Roy 20.11.2026).
    """
    return [
        {"summary": t["summary"], "abfahrt": t["abfahrt"].isoformat(), "rueckkehr": t["rueckkehr"].isoformat()}
        for t in build_trips(visits, routes, p) if t["abfahrt"] <= now < t["rueckkehr"]
    ]


def later_trips(
    visits: list[dict[str, Any]], routes: dict[str, dict[str, Any]], slots: list[datetime], p: Params
) -> list[dict[str, Any]]:
    """Fahrten nach dem Planfenster (bis 7 Tage): nur zur Anzeige des Ladebedarfs."""
    end = slots[-1] + timedelta(minutes=SLOT_MIN)
    return [
        {"summary": t["summary"], "abfahrt": t["abfahrt"].isoformat(), "km": t["km"], "kwh": t["kwh"]}
        for t in build_trips(visits, routes, p) if t["abfahrt"] >= end
    ]


def learn_consumption(
    samples: list[dict[str, Any]], car_kwh: float, default: float, min_km: float = 100.0, window_km: float = 500.0
) -> tuple[float, float]:
    """Verbrauch in kWh/100 km aus Kilometerstand und Ladestand der Messreihe, dazu die Kilometerbasis.

    Gezählt werden nur Abschnitte, in denen der Kilometerstand steigt und der Ladestand fällt.
    Abschnitte mit Laden unterwegs fallen heraus. Unter `min_km` gilt der eingestellte Wert.
    """
    km = kwh = 0.0
    last: tuple[float, float] | None = None
    segments: list[tuple[float, float]] = []
    for s in samples:
        odo, soc = s.get("car_mileage"), s.get("car_soc")
        if odo is None or soc is None:
            continue
        if last is not None:
            d_km, d_soc = odo - last[0], last[1] - soc
            if 0 < d_km < 600 and d_soc > 0:
                segments.append((d_km, d_soc / 100.0 * car_kwh))
        last = (odo, soc)
    for d_km, d_kwh in reversed(segments):
        if km >= window_km:
            break
        km, kwh = km + d_km, kwh + d_kwh
    if km < min_km:
        return default, round(km, 0)
    return round(max(12.0, min(35.0, kwh / km * 100.0)), 1), round(km, 0)


def location_text(location: Any) -> str:
    """Adresse aus dem Ortsobjekt von Microsoft: Straße, Postleitzahl und Ort, sonst der Anzeigename."""
    if not isinstance(location, dict):
        return str(location or "")
    address = location.get("address") or {}
    street, code, city = (str(address.get(k) or "").strip() for k in ("street", "postalCode", "city"))
    if street and code and city:
        return f"{street}, {code} {city}"
    return str(location.get("displayName") or "").strip()


def location_coords(location: Any) -> str | None:
    """Koordinaten des Ortes als „Breite,Länge", wenn Microsoft sie mitliefert."""
    if not isinstance(location, dict):
        return None
    point = location.get("coordinates") or {}
    lat, lon = point.get("latitude"), point.get("longitude")
    if isinstance(lat, (int, float)) and isinstance(lon, (int, float)) and (lat or lon):
        return f"{lat},{lon}"
    return None


def location_shape(location: Any) -> dict[str, Any]:
    """Aufbau des Ortsobjekts ohne Inhalte, nur zur Diagnose."""
    if not isinstance(location, dict):
        return {"typ": type(location).__name__}
    address = location.get("address")
    return {
        "felder": sorted(location.keys()),
        "adresse_felder": sorted(k for k, v in address.items() if v) if isinstance(address, dict) else None,
        "koordinaten": location_coords(location) is not None,
    }


def events_from_objects(objects: Any) -> list[dict[str, Any]]:
    """Terminobjekte der Kalender-Integration in das einfache Format von parse_events übersetzen."""
    out = []
    for obj in objects or []:
        start, end = getattr(obj, "start", None), getattr(obj, "end", None)
        if not isinstance(start, datetime) or not isinstance(end, datetime):
            continue
        all_day = bool(getattr(obj, "is_all_day", False))
        out.append({
            "start": start.date().isoformat() if all_day else start.isoformat(),
            "end": end.date().isoformat() if all_day else end.isoformat(),
            "summary": getattr(obj, "subject", "") or "",
            "location": location_text(getattr(obj, "location", None)),
            "description": str(getattr(obj, "body", "") or ""),
            "coords": location_coords(getattr(obj, "location", None)),
            "shape": location_shape(getattr(obj, "location", None)),
        })
    return out
