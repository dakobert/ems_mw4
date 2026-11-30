"""Ortssuche für Termine ohne Koordinaten und Preisprognose (Roy 30.11.2026)."""

from datetime import datetime, timedelta, timezone

from custom_components.ems_mw4 import pricecast as pc
from custom_components.ems_mw4 import trips as tr

TZ = timezone(timedelta(hours=1))


def test_geocode_query():
    loc = "Industrie- und Handelskammer Osnabrück - Emsland - Grafschaft Bentheim (Neuer Graben 38, , Osnabrück  NI)"
    assert tr.geocode_query(loc) == "Neuer Graben 38, Osnabrück NI"
    assert tr.geocode_query("Porta Möbel") == "Porta Möbel"
    assert tr.geocode_query("online") is None
    assert tr.geocode_query("Microsoft Teams-Besprechung") is None
    assert tr.geocode_query("https://bbb.example/raum") is None
    assert tr.geocode_query("") is None and tr.geocode_query(None) is None


def test_geocoded_allday_trip_and_dedupe():
    now = datetime(2026, 11, 30, 12, tzinfo=TZ)
    loc = "IHK (Neuer Graben 38, , Osnabrück  NI)"
    events = [
        {"summary": "AEVO IHK", "start": "2026-12-05", "end": "2026-12-07", "location": loc, "coords": "52.27,8.04"},
        {"summary": "AEVO IHK", "start": "2026-12-05", "end": "2026-12-10", "location": loc, "coords": "52.27,8.04"},
        {"summary": "ohne Ort", "start": "2026-12-05", "end": "2026-12-06", "location": loc},
    ]
    visits = tr.parse_events(events, now)
    days = [v["start"].date().isoformat() for v in visits]
    assert days == ["2026-12-05", "2026-12-06", "2026-12-07", "2026-12-08", "2026-12-09"]


def _h(day, hour):
    return datetime(2026, 12, day, hour, tzinfo=timezone.utc)


def test_parse_offset_future_record_evaluate():
    body = {"prices": [{"startsAt": _h(1, h).isoformat(), "total": 30.0 + h} for h in range(24)]
            + [{"startsAt": _h(2, h).isoformat(), "total": 40.0} for h in range(24)],
            "knownUntil": _h(2, 0).isoformat()}
    fc, known = pc.parse(body)
    assert len(fc) == 48 and known == _h(2, 0)
    actual = pc.hourly({_h(1, h) + timedelta(minutes=15 * q): 32.0 + h for h in range(24) for q in range(4)})
    assert pc.offset(fc, actual) == 2.0
    now = _h(1, 6)
    fut = pc.future(fc, actual, 2.0, now)
    assert all(v == 42.0 for v in fut.values()) and min(fut) == _h(2, 0)
    log, errors = {}, []
    pc.record(log, fut, now)
    assert log[_h(2, 10).isoformat()] == {"2": 42.0}
    pc.evaluate(log, errors, {_h(2, 10): 45.0}, _h(2, 12))
    assert errors == [[_h(2, 10).isoformat(), 2, 3.0]]
    assert pc.accuracy(errors)["tag_2"]["abweichung_ct"] == 3.0


def test_precharge_hint():
    now = _h(1, 12)
    known = {_h(1, 12) + timedelta(hours=i): 25.0 for i in range(12)}
    fut = {_h(2, 0) + timedelta(hours=i): 35.0 for i in range(72)}
    trip = {"summary": "AEVO IHK", "abfahrt": _h(4, 6).isoformat(), "kwh": 20.0}
    hint = pc.precharge_hint(trip, known, fut, {}, now, 11.0)
    assert hint["vorladen"] and hint["stunden"] == 2
    fut_cheap = {h: 27.0 for h in fut}
    assert not pc.precharge_hint(trip, known, fut_cheap, {}, now, 11.0)["vorladen"]
    assert not pc.precharge_hint({**trip, "kwh": 0}, known, fut, {}, now, 11.0)["vorladen"]
