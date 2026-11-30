"""Preisprognose über die Tibber-Preise hinaus (Roy 30.11.2026).

Quelle: EPEX Predictor (epexpredictor.batzill.com), Börsenpreisprognose aus Wind, Sonne, Temperatur und
Lastprognose für bis zu 5 Tage. Die Werte werden an den bekannten Tibber-Preisen ausgerichtet (Versatz),
ihre Treffsicherheit je Vorlauftag gemessen. Erste Stufe: nur Anzeige und Schattenrechnung
„Vorladen wäre sinnvoll“, die Steuerung bleibt unverändert.

Reine Funktionen ohne Home-Assistant-Abhängigkeit.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
import math
from statistics import mean, median
from typing import Any

ERROR_KEEP_DAYS = 21
DEFAULT_MARGIN_CT = 3.0  # Sicherheitsabstand, solange die Treffsicherheit noch nicht gemessen ist
MIN_CALIB_HOURS = 6


def _hour(t: datetime) -> datetime:
    return t.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)


def parse(body: Any) -> tuple[dict[datetime, float], datetime | None]:
    """Antwort von /prices (hourly) in {Stunde UTC: ct/kWh} und „bekannt bis“."""
    out: dict[datetime, float] = {}
    if not isinstance(body, dict):
        return out, None
    for item in body.get("prices") or []:
        try:
            when = datetime.fromisoformat(str(item["startsAt"]))
            out[_hour(when)] = float(item["total"])
        except (KeyError, TypeError, ValueError):
            continue
    known = None
    try:
        known = datetime.fromisoformat(str(body.get("knownUntil"))).astimezone(timezone.utc)
    except (TypeError, ValueError):
        pass
    return out, known


def hourly(prices: dict[datetime, float]) -> dict[datetime, float]:
    """Viertelstundenpreise (Tibber) zu Stundenmitteln, nur volle Stunden."""
    buckets: dict[datetime, list[float]] = defaultdict(list)
    for t, p in prices.items():
        if p is not None:
            buckets[_hour(t)].append(p)
    return {h: round(mean(v), 2) for h, v in buckets.items() if len(v) == 4 or len(v) == 1}


def offset(forecast: dict[datetime, float], actual: dict[datetime, float]) -> float:
    """Versatz Tibber-Endpreis minus Prognose über gemeinsame Stunden (Median). 0 ohne genug Überlappung."""
    diffs = [actual[h] - forecast[h] for h in forecast if h in actual]
    return round(median(diffs), 2) if len(diffs) >= MIN_CALIB_HOURS else 0.0


def future(forecast: dict[datetime, float], actual: dict[datetime, float], shift: float,
           now: datetime) -> dict[datetime, float]:
    """Prognose ab jetzt für Stunden ohne Tibber-Preis, um den Versatz korrigiert."""
    start = _hour(now)
    return {h: round(v + shift, 2) for h, v in sorted(forecast.items()) if h >= start and h not in actual}


def record(log: dict[str, dict[str, float]], fut: dict[datetime, float], now: datetime) -> None:
    """Prognose je Stunde und Vorlauftag (1–5) merken; jüngste Prognose je Vorlauftag zählt."""
    for h, v in fut.items():
        lead = math.ceil((h - now).total_seconds() / 86400)
        if 1 <= lead <= 5:
            log.setdefault(h.isoformat(), {})[str(lead)] = v


def evaluate(log: dict[str, dict[str, float]], errors: list[list[Any]], actual: dict[datetime, float],
             now: datetime) -> None:
    """Gemerkte Prognosen mit den eingetroffenen Tibber-Preisen vergleichen. Ändert log und errors."""
    for key in list(log):
        h = datetime.fromisoformat(key)
        if h in actual:
            for lead, v in log.pop(key).items():
                errors.append([key, int(lead), round(actual[h] - v, 2)])
        elif h < now - timedelta(days=2):
            log.pop(key)  # nie bestätigt (Tibber-Lücke)
    cut = (now - timedelta(days=ERROR_KEEP_DAYS)).isoformat()
    errors[:] = [e for e in errors if e[0] >= cut]


def accuracy(errors: list[list[Any]]) -> dict[str, dict[str, float | int]]:
    """Mittlere Abweichung und Verzerrung je Vorlauftag in ct/kWh."""
    by: dict[int, list[float]] = defaultdict(list)
    for _, lead, err in errors:
        by[int(lead)].append(err)
    return {
        f"tag_{lead}": {"stunden": len(v), "abweichung_ct": round(mean(abs(e) for e in v), 2),
                        "verzerrung_ct": round(mean(v), 2)}
        for lead, v in sorted(by.items())
    }


def margin(acc: dict[str, dict[str, float | int]], lead: int) -> float:
    """Sicherheitsabstand für einen Vorlauftag: gemessene mittlere Abweichung, mindestens der Startwert."""
    info = acc.get(f"tag_{max(1, min(5, lead))}")
    if not info or int(info["stunden"]) < 48:
        return DEFAULT_MARGIN_CT
    return max(DEFAULT_MARGIN_CT, float(info["abweichung_ct"]))


def precharge_hint(trip: dict[str, Any] | None, known: dict[datetime, float], fut: dict[datetime, float],
                   acc: dict[str, dict[str, float | int]], now: datetime, charge_kw: float) -> dict[str, Any]:
    """Schattenrechnung: lohnt es, für die nächste spätere Fahrt schon in den bekannten Stunden vorzuladen?

    Vergleicht die günstigsten bekannten Stunden (Tibber) mit den günstigsten prognostizierten Stunden bis
    zur Abfahrt. Vorladen nur, wenn heute um mehr als den Sicherheitsabstand günstiger.
    """
    if not trip or not trip.get("kwh"):
        return {"vorladen": False, "grund": "keine spätere Fahrt mit Ladebedarf"}
    depart = datetime.fromisoformat(trip["abfahrt"]).astimezone(timezone.utc)
    hours = max(1, math.ceil(float(trip["kwh"]) / max(1.0, charge_kw)))
    start = _hour(now)
    now_side = sorted(v for h, v in known.items() if start <= h < depart)
    later = sorted(v for h, v in fut.items() if h < depart - timedelta(minutes=30))
    if len(now_side) < hours or len(later) < hours:
        return {"vorladen": False, "grund": "zu wenig Preisdaten bis zur Abfahrt"}
    best_now, best_later = round(mean(now_side[:hours]), 2), round(mean(later[:hours]), 2)
    lead = max(1, math.ceil((depart - now).total_seconds() / 86400))
    m = margin(acc, lead)
    yes = best_now < best_later - m
    return {
        "vorladen": yes, "fahrt": trip.get("summary"), "abfahrt": trip["abfahrt"], "stunden": hours,
        "bekannt_ct": best_now, "prognose_ct": best_later, "sicherheit_ct": round(m, 2),
        "grund": ("jetzt deutlich günstiger als laut Prognose bis zur Abfahrt" if yes
                  else "kein ausreichender Vorteil gegenüber der Prognose"),
    }
