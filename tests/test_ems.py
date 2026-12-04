"""Tests für das Grundgerüst."""

from datetime import timedelta

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.ems_mw4.const import DEFAULT_ROOM_SENSORS, DOMAIN, SOURCES
from custom_components.ems_mw4.coordinator import to_number

SG = "sensor.stiebel_eltron_isg_sg_ready_state"


def _fill(hass: HomeAssistant) -> None:
    for s in SOURCES:
        hass.states.async_set(s.default, "on" if s.default.startswith("binary_sensor") else "2")
    for i, e in enumerate(DEFAULT_ROOM_SENSORS):
        hass.states.async_set(e, str(20 + i))


async def _setup(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, title="EMS MW4", data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def test_to_number() -> None:
    assert to_number("1.5") == 1.5
    assert to_number("on") == 1.0
    assert to_number("off") == 0.0
    for bad in (None, "unavailable", "unknown", "", "abc", "nan", "inf"):
        assert to_number(bad) is None


async def test_config_flow(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert result["type"] is FlowResultType.ABORT


async def test_values_and_median(hass: HomeAssistant) -> None:
    _fill(hass)
    entry = await _setup(hass)
    data = entry.runtime_data.data
    assert data["pv_power"] == 2.0
    assert data["hp_power"] == 2000.0  # kW -> W
    assert data["compressor"] == 1.0
    assert data["room_temp"] == 20.0  # Wohnzimmer (20) unter 20,5: zählt allein
    assert data["sources_ok"] == len(SOURCES) + 1
    assert hass.states.get("sensor.ems_mw4_raumtemperatur_referenz").state == "20.0"
    assert hass.states.get("sensor.ems_mw4_pv_leistung").state == "2.0"


async def test_missing_never_number(hass: HomeAssistant) -> None:
    _fill(hass)
    hass.states.async_set("sensor.hostname_scb_4fa5bb_battery_soc", "unavailable")
    hass.states.async_remove("sensor.zuhause_aktueller_strompreis")
    entry = await _setup(hass)
    c = entry.runtime_data
    assert c.data["battery_soc"] is None and c.data["price"] is None
    assert set(c.missing) == {"battery_soc", "price"}
    assert hass.states.get("sensor.ems_mw4_speicher_ladestand").state == "unknown"


async def test_room_stale_and_empty(hass: HomeAssistant) -> None:
    _fill(hass)
    entry = await _setup(hass)
    c = entry.runtime_data
    future = dt_util.utcnow() + timedelta(hours=4)
    hass.states.async_set(DEFAULT_ROOM_SENSORS[0], "30")  # frisch gemeldet
    value, used = c._room_temperature(dt_util.utcnow())
    assert used == 4
    value, used = c._room_temperature(future)
    assert (value, used) == (None, 0)


async def test_debounce(hass: HomeAssistant) -> None:
    _fill(hass)
    entry = await _setup(hass)
    c = entry.runtime_data
    assert c.data["sg_ready"] == 2.0
    hass.states.async_set(SG, "4")
    await c.async_refresh()
    assert c.data["sg_ready"] == 2.0  # einmaliger Sprung zählt nicht
    hass.states.async_set(SG, "2")
    await c.async_refresh()
    assert c.data["sg_ready"] == 2.0
    hass.states.async_set(SG, "3")
    await c.async_refresh()
    await c.async_refresh()
    assert c.data["sg_ready"] == 3.0  # zweimal gleich gilt
    hass.states.async_set(SG, "unavailable")
    await c.async_refresh()
    assert c.data["sg_ready"] is None


async def test_sample_store_and_reload(hass: HomeAssistant, hass_storage) -> None:
    _fill(hass)
    entry = await _setup(hass)
    c = entry.runtime_data
    c.async_take_sample(dt_util.utcnow())
    assert len(c.samples) == 1 and c.samples[0]["pv_power"] == 2.0
    assert "plan_grid_kw" not in c.samples[0]  # ohne Plan keine Planwerte
    assert c.data["samples"] == 1
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass_storage["ems_mw4.messreihe"]["data"]["samples"][0]["room_temp"] == 20.0
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert len(entry.runtime_data.samples) == 1


async def test_options_flow(hass: HomeAssistant) -> None:
    _fill(hass)
    entry = await _setup(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    user = {s.key: s.default for s in SOURCES}
    user["pv_power"] = "sensor.andere_pv"
    user["room_sensors"] = DEFAULT_ROOM_SENSORS[:2]
    hass.states.async_set("sensor.andere_pv", "777")
    result = await hass.config_entries.options.async_configure(result["flow_id"], user)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.runtime_data.data["pv_power"] == 777.0
    assert entry.runtime_data.data["room_temp"] == 20.0


# ---------- Phase 2 ----------

from datetime import datetime  # noqa: E402
from unittest.mock import patch  # noqa: E402

BASE = "custom_components.ems_mw4.data"


def _prices(now):
    start = now.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=1)
    return {start + timedelta(minutes=15 * i): 30.0 + (10.0 if 68 <= i % 96 < 84 else 0.0) for i in range(3 * 96)}


async def _replan(hass, entry, prices=None, temps=None, stats=None):
    now = dt_util.now()
    with (
        patch(f"{BASE}.async_fetch_prices", return_value=_prices(now) if prices is None else prices),
        patch(f"{BASE}.async_fetch_temperatures", return_value=temps or {}),
        patch(f"{BASE}.async_fetch_hourly_means", return_value=stats or {}),
    ):
        await entry.runtime_data.async_replan()
        await hass.async_block_till_done()


async def test_plan_built_and_sensors(hass: HomeAssistant) -> None:
    _fill(hass)
    hass.states.async_set("sensor.hostname_scb_4fa5bb_battery_soc", "40")
    hass.states.async_set("sensor.ix1_xdrive30_battery_hv_state_of_charge", "80")
    hass.states.async_set("sensor.none_prognose_heute", "20", {"hours": {f"{h:02d}:00": 3.0 for h in range(10, 16)}})
    entry = await _setup(hass)
    c = entry.runtime_data
    await c.async_refresh()
    await _replan(hass, entry)
    assert c.plan is not None and len(c.plan["slots"]) == 192
    assert c.plan_status.startswith("ok")
    assert hass.states.get("sensor.ems_mw4_plan").state.startswith("ok")
    assert len(hass.states.get("sensor.ems_mw4_plan").attributes["preis_ct"]) == 192
    battery = hass.states.get("sensor.ems_mw4_plan_speicher")
    assert battery.state in ("Netzladen", "PV-Laden", "Entladen", "Halten", "Leerlauf")
    assert battery.attributes["begruendung"]
    assert hass.states.get("sensor.ems_mw4_netzbezug_kosten_prognose_morgen").state not in ("unknown", "unavailable")


async def test_plan_kept_without_prices_or_soc(hass: HomeAssistant) -> None:
    _fill(hass)
    entry = await _setup(hass)
    c = entry.runtime_data
    await _replan(hass, entry)
    first = c.plan
    assert first is not None
    await _replan(hass, entry, prices={})
    assert c.plan is first and "keine Preise" in c.plan_status
    hass.states.async_set("sensor.hostname_scb_4fa5bb_battery_soc", "unavailable")
    await c.async_refresh()
    await _replan(hass, entry)
    assert c.plan is first and "Ladestand" in c.plan_status


async def test_replan_survives_exception(hass: HomeAssistant) -> None:
    _fill(hass)
    entry = await _setup(hass)
    with patch(f"{BASE}.async_fetch_prices", side_effect=RuntimeError("kaputt")):
        await entry.runtime_data.async_replan()
    assert entry.runtime_data.plan_status == "Fehler in der Planrechnung"


async def test_cost_tracking(hass: HomeAssistant) -> None:
    _fill(hass)
    entry = await _setup(hass)
    c = entry.runtime_data
    t0 = dt_util.utcnow()
    c.costs.clear()
    c._last_cost_time = None
    c._track_cost(t0, 2000.0, 40.0)  # erster Aufruf: nur Zeit merken
    c._track_cost(t0 + timedelta(seconds=60), 2000.0, 40.0)
    day = dt_util.as_local(t0 + timedelta(seconds=60)).date().isoformat()
    assert abs(c.costs[day]["kwh"] - 2.0 / 60) < 1e-4
    assert abs(c.costs[day]["eur"] - 2.0 / 60 * 0.40) < 1e-4
    before = dict(c.costs[day])
    c._track_cost(t0 + timedelta(seconds=120), -3000.0, 40.0)  # Einspeisung kostet nichts
    c._track_cost(t0 + timedelta(seconds=180), None, 40.0)  # fehlender Wert
    c._track_cost(t0 + timedelta(hours=2), 2000.0, 40.0)  # Lücke wird nicht geschätzt
    assert c.costs[day] == before or len(c.costs) == 2
    assert c.cost_sum([day]) == round(before["eur"], 2)


async def test_models_from_stats(hass: HomeAssistant) -> None:
    from custom_components.ems_mw4 import coordinator as coord_mod
    coord_mod.HEAT_DATA_FROM = "2000-01-01"
    _fill(hass)
    entry = await _setup(hass)
    c = entry.runtime_data
    start = dt_util.utcnow().replace(minute=0, second=0, microsecond=0) - timedelta(days=30)
    hours = [start + timedelta(hours=h) for h in range(30 * 24)]
    stats = {
        c.entity_for("home_power"): {h: 1500.0 for h in hours},
        c.entity_for("hp_power"): {h: 0.8 for h in hours},  # kW
        c.entity_for("wallbox_power"): {h: 200.0 for h in hours},
        c.entity_for("outdoor_temp"): {h: 5.0 for h in hours},
    }
    await _replan(hass, entry, stats=stats)
    assert len(c.base_profile) == 48
    assert abs(next(iter(c.base_profile.values())) - 500.0) < 1e-6  # 1500 - 800 - 200
    assert abs(c.heat_w_per_k - 800.0 / 14.0) < 1e-6 and c.heat_fit_days >= 14  # 800 W bei 14 K unter 19 °C


# ---------- Einstellungen und Ausführer ----------

from homeassistant.core import ServiceCall  # noqa: E402
from pytest_homeassistant_custom_component.common import async_mock_service  # noqa: E402

from custom_components.ems_mw4 import executor as ex  # noqa: E402
from custom_components.ems_mw4.const import Params  # noqa: E402


def test_float_words() -> None:
    assert ex.float_words(-500.0) == [0, 50170]  # im Feldtest am 03.10.2026 so geschrieben
    assert ex.float_words(0) == [0, 0]
    assert ex.float_words(-5376.0) == [0, 50600]


def test_car_setpoint() -> None:
    assert ex.car_setpoint(11.0) == ("three_phases", 16)
    assert ex.car_setpoint(4.2) == ("three_phases", 6)
    assert ex.car_setpoint(2.3) == ("one_phase", 10)
    assert ex.car_setpoint(1.4) == ("one_phase", 6)


def _mini_plan(action, batt_kw, dhw=0.0, car=0.0):
    return {"battery_action": [action], "battery_kw": [batt_kw], "dhw_kw": [dhw], "car_kw": [car]}


def test_decide() -> None:
    p = Params()
    ok = {"battery_soc": 50.0, "grid_power": 100.0, "dhw_temp": 45.0, "sg_ready": 2.0, "car_connected": 1.0, "wallbox_power": 0.0}
    d = ex.decide(_mini_plan("Netzladen", -3.0), 0, ok, 60, 2700, p)
    assert d["battery_w"] == -3000 and d["grund"] is None
    assert ex.decide(_mini_plan("Netzladen", -9.0), 0, ok, 60, 2700, p)["battery_w"] == -5000  # gedeckelt
    assert ex.decide(_mini_plan("Halten", 0.0), 0, ok, 60, 2700, p)["battery_w"] == 0
    for action in ("PV-Laden", "Entladen", "Leerlauf"):
        assert ex.decide(_mini_plan(action, 1.0), 0, ok, 60, 2700, p)["battery_w"] is None  # Kostal regelt
    # fehlende Messwerte, alter oder fehlender Plan: nichts schreiben
    assert ex.decide(_mini_plan("Netzladen", -3.0), 0, {**ok, "battery_soc": None}, 60, 2700, p)["battery_w"] is None
    assert ex.decide(_mini_plan("Netzladen", -3.0), 0, ok, 5000, 2700, p)["grund"] == "Plan veraltet"
    assert ex.decide(None, None, ok, None, 2700, p)["grund"] == "kein Plan"
    d = ex.decide(_mini_plan("Leerlauf", 0.0, dhw=2.0, car=11.0), 0, ok, 60, 2700, p)
    assert d["dhw"] is True and d["car"] == {"frc": "charge", "psm": "three_phases", "amp": 16, "kw": 11.0}
    d = ex.decide(_mini_plan("Leerlauf", 0.0), 0, ok, 60, 2700, p)
    assert d["dhw"] is False and d["car"] == {"frc": "pv"}  # kein Netzladen geplant: PV-Überschuss
    d = ex.decide(_mini_plan("Leerlauf", 0.0), 0, {**ok, "car_soc": 100.0}, 60, 2700, p)
    assert d["car"] == {"frc": "dont_charge"}  # Ladeziel erreicht
    d = ex.decide(_mini_plan("Leerlauf", 0.0, car=11.0), 0, {**ok, "car_connected": 0.0, "dhw_temp": None}, 60, 2700, p)
    assert d["car"] is None and d["dhw"] is None


def test_car_pv() -> None:
    p = Params()
    # 3 kW Einspeisung, Speicher lädt 2 kW bei 40 %: nur die Einspeisung zählt
    assert ex.car_available_w(0, -3000, -2000, 40.0, p) == 3000
    # erst ab 95 % zählt auch die Speicherladung (Speicher vorrangig)
    assert ex.car_available_w(0, -3000, -2000, 60.0, p) == 3000
    assert ex.car_available_w(0, -3000, -2000, 96.0, p) == 5000
    # Sommer (sonniger Ausblick): Speicher darf oberhalb der Schwelle ins Auto entladen
    from dataclasses import replace as _r
    summer = _r(p, car_after_battery_soc=50.0, car_battery_to_car=True)
    assert ex.car_available_w(3500, 0, 1000, 60.0, summer) == 3500
    assert ex.car_available_w(3500, 0, 1000, 40.0, summer) == 2500  # unter der Schwelle nicht
    # Auto lädt 3,5 kW, Speicher entlädt 1 kW ins Auto: nur 2,5 kW verfügbar
    assert ex.car_available_w(3500, 0, 1000, 60.0, p) == 2500
    assert ex.car_pv_setpoint(1.0, None, p) is None
    assert ex.car_pv_setpoint(2.0, "one_phase", p) == ("one_phase", 8)  # abgerundet
    assert ex.car_pv_setpoint(4.3, "one_phase", p) == ("one_phase", 16)  # unter 4,6 kW kein Wechsel
    assert ex.car_pv_setpoint(4.3, "three_phases", p) == ("three_phases", 6)  # Hysterese
    assert ex.car_pv_setpoint(7.0, "one_phase", p) == ("three_phases", 10)
    assert ex.car_pv_setpoint(4.0, "three_phases", p) == ("one_phase", 16)


async def test_executor_shadow_writes_nothing(hass: HomeAssistant) -> None:
    _fill(hass)
    entry = await _setup(hass)
    c = entry.runtime_data
    calls = async_mock_service(hass, "modbus", "write_register")
    sw = async_mock_service(hass, "switch", "turn_on")
    await _replan(hass, entry)
    c.plan["battery_action"] = ["Netzladen"] * 192
    c.plan["battery_kw"] = [-3.0] * 192
    await c.async_execute()
    assert c.switches["master"] is False
    assert calls == [] and sw == []
    assert c.intent["battery_w"] == -3000
    assert hass.states.get("sensor.ems_mw4_ausfuhrer").state == "Schattenbetrieb"
    assert hass.states.get("switch.ems_mw4_steuerung_aktiv").state == "off"


async def test_executor_active_writes_battery_and_respects_device_switch(hass: HomeAssistant) -> None:
    _fill(hass)
    hass.states.async_set("sensor.hostname_scb_4fa5bb_battery_soc", "50")
    entry = await _setup(hass)
    c = entry.runtime_data
    await c.async_refresh()
    calls = async_mock_service(hass, "modbus", "write_register")
    await _replan(hass, entry)
    c.plan["battery_action"] = ["Halten"] * 192
    c.plan["dhw_kw"] = [0.0] * 192
    c.plan["car_kw"] = [0.0] * 192
    await hass.services.async_call("switch", "turn_on", {"entity_id": "switch.ems_mw4_steuerung_aktiv"}, blocking=True)
    await hass.services.async_call("switch", "turn_off", {"entity_id": "switch.ems_mw4_automatik_wallbox"}, blocking=True)
    await c.async_execute()
    assert len(calls) == 1
    assert calls[0].data == {"hub": "Kostal-BYD", "slave": 71, "address": 1034, "value": [0, 0]}
    assert c.last_written == {"battery_w": 0, "sg_ready": 2, "dhw": False, "dhw_soll_c": 40.0}
    await hass.services.async_call("switch", "turn_off", {"entity_id": "switch.ems_mw4_automatik_speicher"}, blocking=True)
    await c.async_execute()
    assert len(calls) == 1  # Speicher-Automatik aus: kein weiterer Befehl


async def test_wallbox_pv_follows_surplus(hass: HomeAssistant) -> None:
    from datetime import timedelta
    from homeassistant.util import dt as dt_util
    _fill(hass)
    entry = await _setup(hass)
    c = entry.runtime_data
    hass.states.async_set("select.go_echarger_216292_frc", "dont_charge")
    hass.states.async_set("select.go_echarger_216292_psm", "one_phase")
    hass.states.async_set("number.go_echarger_216292_amp", "6")
    hass.states.async_set(c.entity_for("grid_power"), "-3000")
    hass.states.async_set(c.entity_for("battery_power"), "0")
    hass.states.async_set(c.entity_for("wallbox_power"), "0")
    sel = async_mock_service(hass, "select", "select_option")
    num = async_mock_service(hass, "number", "set_value")
    assert (await c._async_wallbox({"frc": "pv"}))["grund"] == "PV-Laden: Mittelwert läuft an"
    c._car_avail = [(dt_util.utcnow() - timedelta(seconds=280), 3000.0)]
    done = await c._async_wallbox({"frc": "pv"})
    assert done == {"amp": 13, "frc": "charge", "pv_kw": 3.0}
    assert [x.data["option"] for x in sel] == ["charge"] and num[0].data["value"] == 13
    assert (await c._async_wallbox({"frc": "pv"}))["grund"] == "PV-Laden: Haltezeit"


async def test_setting_changes_params(hass: HomeAssistant) -> None:
    _fill(hass)
    entry = await _setup(hass)
    c = entry.runtime_data
    with patch(f"{BASE}.async_fetch_prices", return_value={}):
        await hass.services.async_call(
            "number", "set_value", {"entity_id": "number.ems_mw4_speicher_mindest_ladestand", "value": 15}, blocking=True
        )
        await hass.async_block_till_done()
    assert c.params.battery_min_soc == 15.0
    assert hass.states.get("number.ems_mw4_speicher_mindest_ladestand").state == "15.0"


# ---------- Heizung ----------


def test_sg_state() -> None:
    assert ex.sg_state(True, "sperre", True, True) == 2  # Warmwasser verhindert die Sperre, lädt aber über den Sollwert
    assert ex.sg_state(False, "sperre", True, True) == 1
    assert ex.sg_state(False, "ruhe", True, True) == 1
    assert ex.sg_state(False, "vorheizen", True, True) == 3
    assert ex.sg_state(False, "normal", True, True) == 2
    assert ex.sg_state(False, "sperre", True, False) == 2  # Heizungs-Automatik aus
    assert ex.sg_state(True, "sperre", False, False) is None  # nichts anfassen
    assert ex.sg_state(None, None, True, True) is None
    assert 4 not in ex.SG_INPUTS  # Zustand 4 wird nie gesetzt
    assert ex.SG_INPUTS[3] == ("on", "off") and ex.SG_INPUTS[1] == ("off", "on")


def test_decide_heating_abort() -> None:
    p = Params()
    base = {"battery_soc": 50.0, "grid_power": 0.0, "sg_ready": 2.0, "dhw_temp": 50.0}
    plan = {"battery_action": ["Leerlauf"], "battery_kw": [0.0], "dhw_kw": [0.0], "car_kw": [0.0], "heat_mode": ["sperre"]}
    assert ex.decide(plan, 0, {**base, "room_temp": 21.0}, 60, 2700, p)["heat"] == "sperre"
    d = ex.decide(plan, 0, {**base, "room_temp": 20.4}, 60, 2700, p)
    assert d["heat"] == "normal" and "abgebrochen" in d["heat_grund"]
    assert ex.decide(plan, 0, {**base, "room_temp": None}, 60, 2700, p)["heat"] == "normal"
    plan["heat_mode"] = ["vorheizen"]
    assert ex.decide(plan, 0, {**base, "room_temp": 21.0}, 60, 2700, p)["heat"] == "vorheizen"
    assert ex.decide(plan, 0, {**base, "room_temp": 22.0}, 60, 2700, p)["heat"] == "normal"


async def test_heating_switches_default_off_and_sg_writes(hass: HomeAssistant) -> None:
    _fill(hass)
    hass.states.async_set("sensor.hostname_scb_4fa5bb_battery_soc", "50")
    for e in DEFAULT_ROOM_SENSORS:
        hass.states.async_set(e, "21.5")
    hass.states.async_set("switch.stiebel_eltron_isg_sg_ready_input_1", "off")
    hass.states.async_set("switch.stiebel_eltron_isg_sg_ready_input_2", "off")
    hass.states.async_set("switch.stiebel_eltron_isg_sg_ready_active", "on")
    entry = await _setup(hass)
    c = entry.runtime_data
    await c.async_refresh()
    await c.async_refresh()
    assert hass.states.get("switch.ems_mw4_automatik_heizung").state == "off"
    assert hass.states.get("switch.ems_mw4_sperre_in_preisspitzen").state == "off"
    on = async_mock_service(hass, "switch", "turn_on")
    off = async_mock_service(hass, "switch", "turn_off")
    async_mock_service(hass, "modbus", "write_register")
    await _replan(hass, entry)
    c.plan["heat_mode"] = ["sperre"] * 192
    c.plan["dhw_kw"] = [0.0] * 192
    c.plan["car_kw"] = [0.0] * 192
    c.switches["master"] = True
    await c.async_execute()
    assert on == []  # Heizungs-Automatik aus: keine Sperre
    c.switches["auto_heating"] = True
    await c.async_execute()
    assert [x.data["entity_id"] for x in on] == ["switch.stiebel_eltron_isg_sg_ready_input_2"]
    assert c.last_written["sg_ready"] == 1 and c._block_open is not None
    # Sperre endet: Protokolleintrag
    hass.states.async_set("switch.stiebel_eltron_isg_sg_ready_input_2", "on")
    c.plan["heat_mode"] = ["normal"] * 192
    await c.async_execute()
    assert [x.data["entity_id"] for x in off] == ["switch.stiebel_eltron_isg_sg_ready_input_2"]
    assert len(c.block_log) == 1 and c.block_log[0]["raum_start"] == 21.5 and "ende" in c.block_log[0]


async def test_block_via_operation_mode(hass: HomeAssistant) -> None:
    """SG Ready am ISG aus: Sperre über Betriebsart Warmwasserbetrieb, danach zurück (0.26.0)."""
    _fill(hass)
    hass.states.async_set("sensor.hostname_scb_4fa5bb_battery_soc", "50")
    for e in DEFAULT_ROOM_SENSORS:
        hass.states.async_set(e, "21.5")
    opts = {"options": ["emergency", "ready", "program", "comfort", "eco", "water_heating"]}
    hass.states.async_set("switch.stiebel_eltron_isg_sg_ready_active", "off")
    hass.states.async_set("select.stiebel_eltron_isg_operation_mode", "program", opts)
    entry = await _setup(hass)
    c = entry.runtime_data
    await c.async_refresh()
    await c.async_refresh()
    sel = async_mock_service(hass, "select", "select_option")
    async_mock_service(hass, "switch", "turn_on")
    async_mock_service(hass, "switch", "turn_off")
    async_mock_service(hass, "modbus", "write_register")
    await _replan(hass, entry)
    c.plan["heat_mode"] = ["sperre"] * 192
    c.plan["dhw_kw"] = [0.0] * 192
    c.plan["car_kw"] = [0.0] * 192
    c.switches["master"] = True
    c.switches["auto_heating"] = True
    await c.async_execute()
    modes = [x.data["option"] for x in sel if x.data["entity_id"] == "select.stiebel_eltron_isg_operation_mode"]
    assert modes == ["water_heating"] and c._opmode_restore == "program"
    assert c.last_written["betriebsart"] == "water_heating" and c._block_open is not None
    hass.states.async_set("select.stiebel_eltron_isg_operation_mode", "water_heating", opts)
    await c.async_execute()  # läuft weiter, kein zweiter Schreibvorgang
    assert len([x for x in sel if x.data["entity_id"] == "select.stiebel_eltron_isg_operation_mode"]) == 1
    c.plan["heat_mode"] = ["normal"] * 192
    await c.async_execute()
    modes = [x.data["option"] for x in sel if x.data["entity_id"] == "select.stiebel_eltron_isg_operation_mode"]
    assert modes == ["water_heating", "program"] and c._opmode_restore is None
    assert len(c.block_log) == 1 and "ende" in c.block_log[0]
    # Roy stellt selbst auf Warmwasserbetrieb: EMS stellt nicht zurück
    hass.states.async_set("select.stiebel_eltron_isg_operation_mode", "water_heating", opts)
    await c.async_execute()
    assert len([x for x in sel if x.data["entity_id"] == "select.stiebel_eltron_isg_operation_mode"]) == 2


async def test_quiet_slots(hass: HomeAssistant) -> None:
    _fill(hass)
    entry = await _setup(hass)
    c = entry.runtime_data
    from custom_components.ems_mw4 import forecast as fc2
    slots = fc2.build_slots(dt_util.now().replace(hour=20, minute=0))
    assert c.quiet_slots(slots) is None
    c.switches["quiet_once"] = True
    start, end = c.quiet_slots(slots)
    assert slots[start].hour == 23 and slots[start].minute == 0
    assert end - start == 16 and slots[end].hour == 3  # 23 bis 3 Uhr, nur die erste Nacht


def test_dhw_target() -> None:
    from custom_components.ems_mw4.const import Params
    p = Params()
    assert ex.dhw_target(False, 45.0, False, p) == (40.0, False)
    assert ex.dhw_target(None, 45.0, True, p) == (40.0, False)  # Fenster vorbei: Merker zurück
    assert ex.dhw_target(True, 50.0, False, p) == (57.0, False)
    assert ex.dhw_target(True, 55.2, False, p) == (40.0, True)  # Schwelle erreicht: fertig
    assert ex.dhw_target(True, 53.0, True, p) == (40.0, True)  # im selben Fenster nicht erneut laden
    assert ex.dhw_target(True, None, False, p) == (57.0, False)
    # Fenster vorbei, Ladung läuft seit 20 min, Schwelle nicht erreicht: weiterladen
    assert ex.dhw_target(False, 50.5, False, p, 20.0) == (57.0, False)
    assert ex.dhw_target(False, 55.1, False, p, 30.0) == (40.0, True)
    assert ex.dhw_target(False, 52.0, False, p, 95.0) == (40.0, False)  # Höchstdauer überschritten


def test_pv_dhw() -> None:
    from custom_components.ems_mw4.const import Params
    p = Params()
    full = {"dhw_temp": 50.0, "battery_soc": 99.0, "grid_power": -2000.0}
    assert ex.pv_dhw(full, None, False, p) == (True, False)  # Start
    assert ex.pv_dhw({**full, "grid_power": -500.0}, None, False, p) == (False, False)  # zu wenig Überschuss
    assert ex.pv_dhw({**full, "battery_soc": 80.0}, None, False, p) == (False, False)  # Speicher nicht voll
    assert ex.pv_dhw(full, None, True, p) == (False, True)  # heute schon erledigt
    assert ex.pv_dhw({**full, "dhw_temp": 54.0}, None, False, p) == (False, False)  # noch warm: kein Start
    assert ex.pv_dhw({**full, "grid_power": 2500.0}, 10.0, False, p) == (True, False)  # läuft weiter trotz Bezug
    assert ex.pv_dhw({**full, "dhw_temp": 55.1}, 10.0, False, p) == (False, True)  # Ziel erreicht
    assert ex.pv_dhw(full, 46.0, False, p) == (False, True)  # Zeit abgelaufen


async def test_room_frozen_sensor_dropped(hass: HomeAssistant) -> None:
    _fill(hass)
    entry = await _setup(hass)
    c = entry.runtime_data
    now = dt_util.utcnow()
    _, used = c._room_temperature(now)
    assert used == 4
    # erster Fühler: seit fünf Stunden derselbe Wert, obwohl der Zeitstempel frisch ist (Neustart)
    first = DEFAULT_ROOM_SENSORS[0]
    c._room_seen[first] = (c._room_seen[first][0], now - timedelta(hours=5))
    _, used = c._room_temperature(now)
    assert used == 3
    hass.states.async_set(first, "25.5")  # meldet sich wieder mit neuem Wert
    _, used = c._room_temperature(now)
    assert used == 4


async def test_room_stable_value_alive_by_last_seen(hass: HomeAssistant) -> None:
    _fill(hass)
    entry = await _setup(hass)
    c = entry.runtime_data
    now = dt_util.utcnow()
    first = DEFAULT_ROOM_SENSORS[0]
    seen_id = first[: -len("_temperature")] + "_last_seen"
    c._room_temperature(now)
    # ruhiger Raum: Wert seit 13 h gleich, Gerät aber vor 5 min gesehen → zählt
    c._room_seen[first] = (c._room_seen[first][0], now - timedelta(hours=13))
    hass.states.async_set(seen_id, (now - timedelta(minutes=5)).isoformat())
    assert c._room_value(first, now) is not None
    # Gerät seit 5 h nicht gesehen → fällt heraus
    hass.states.async_set(seen_id, (now - timedelta(hours=5)).isoformat())
    assert c._room_value(first, now) is None
    # gesehen, aber Wert seit 40 h gleich → verdächtig
    hass.states.async_set(seen_id, (now - timedelta(minutes=5)).isoformat())
    c._room_seen[first] = (c._room_seen[first][0], now - timedelta(hours=40))
    assert c._room_value(first, now) is None


def test_room_reference() -> None:
    from custom_components.ems_mw4.thermal import room_reference
    wz = lambda v: (v, 20.5)  # noqa: E731
    assert room_reference([21.0, 21.1, 22.0, 22.2], [wz(21.0)]) == 21.55  # Median der vier
    assert room_reference([21.0, 21.1, 22.0, 25.0], [wz(21.0)]) == 21.55  # Küche beim Kochen fällt heraus
    assert room_reference([20.3, 21.1, 22.0, 22.2], [wz(20.3)]) == 20.3  # Wohnzimmer zu kalt: zählt
    assert room_reference([21.0, 21.4], []) == 21.2
    assert room_reference([21.0, 21.4, 22.0], [wz(21.0)]) == 21.4
    assert room_reference([], []) is None
    # Bad OG (Roy 23.10.): voll offen, Mindestwert 21 – liegt es darunter, bestimmt es die Referenz
    assert room_reference([21.0, 21.4, 22.0], [wz(21.0), (20.4, 21.0)]) == 20.4
    assert room_reference([21.0, 21.4, 22.0], [wz(21.0), (21.2, 21.0)]) == 21.4  # warm genug: Median
    assert room_reference([20.2, 21.4, 22.0], [wz(20.2), (20.4, 21.0)]) == 20.2  # kältester Mindestraum
    assert room_reference([], [(20.4, 21.0)]) == 20.4  # nur Bad OG gültig


def test_sunny_tomorrow() -> None:
    from datetime import datetime as _dt, timedelta as _td
    from custom_components.ems_mw4.thermal import sunny_tomorrow
    start = _dt(2026, 6, 1)
    slots = [start + _td(minutes=15 * i) for i in range(192)]
    tomorrow = (start + _td(days=1)).date()
    pv = [8.0 if 10 <= s.hour < 16 and s.date() == tomorrow else 0.0 for s in slots]  # 48 kWh
    assert sunny_tomorrow(slots, pv, [0.5] * 192, tomorrow, 12.5) is True  # 48 - 12 = 36 kWh übrig
    assert sunny_tomorrow(slots, [v / 4 for v in pv], [0.5] * 192, tomorrow, 12.5) is False  # 12 - 12


async def test_watch_ignores_forecast_gaps(hass: HomeAssistant) -> None:
    _fill(hass)
    entry = await _setup(hass)
    c = entry.runtime_data
    c.plan_status = "ok"
    c.missing = ["pv_fc_day_after", "car_soc"]
    await c._async_watch()
    assert c._trouble_since is None  # Prognose und Auto-Daten: keine Störung
    c.missing = ["battery_soc"]
    await c._async_watch()
    assert c._trouble_since is not None


async def test_charge_reminder_only_in_evening(hass: HomeAssistant) -> None:
    from datetime import datetime as _dt, timedelta as _td
    from homeassistant.util import dt as dt_util
    _fill(hass)
    entry = await _setup(hass)
    c = entry.runtime_data
    calls = async_mock_service(hass, "notify", "mobile_app_iphone_von_roy")
    tz = dt_util.get_default_time_zone()
    morning = _dt(2026, 10, 15, 7, 30, tzinfo=tz)
    trip = {"abfahrt": (morning + _td(hours=26)).isoformat(), "rueckkehr": (morning + _td(hours=34)).isoformat(),
            "fehlt_kwh": 15.0}
    c.plan = {"trips": [trip]}
    c.data["car_connected"] = 0.0
    with patch("custom_components.ems_mw4.coordinator.dt_util.now", return_value=morning):
        await c._async_reminder()
    assert calls == []  # morgens keine Erinnerung
    evening = morning.replace(hour=19)
    with patch("custom_components.ems_mw4.coordinator.dt_util.now", return_value=evening):
        await c._async_reminder()
        await c._async_reminder()
    await hass.async_block_till_done()
    assert len(calls) == 1 and "15.0 kWh" in calls[0].data["message"]


async def test_trip_reminder_same_day(hass: HomeAssistant) -> None:
    """Roy 31.10.: Abfahrt am selben Abend – Erinnerung schon tagsüber, einmal je Fahrt."""
    from datetime import datetime as _dt, timedelta as _td
    from homeassistant.util import dt as dt_util
    _fill(hass)
    entry = await _setup(hass)
    c = entry.runtime_data
    calls = async_mock_service(hass, "notify", "mobile_app_iphone_von_roy")
    tz = dt_util.get_default_time_zone()
    now = _dt(2026, 10, 31, 14, 45, tzinfo=tz)
    trip = {"abfahrt": now.replace(hour=20, minute=16).isoformat(),
            "rueckkehr": now.replace(hour=22, minute=51).isoformat(), "fehlt_kwh": 3.1}
    c.plan = {"trips": [trip]}
    c.data["car_connected"], c.data["car_soc"] = 0.0, 29.0
    with patch("custom_components.ems_mw4.coordinator.dt_util.now", return_value=now - _td(hours=2)):
        await c._async_reminder()  # 12:45: Abfahrt mehr als 6 h entfernt
    with patch("custom_components.ems_mw4.coordinator.dt_util.now", return_value=now):
        await c._async_reminder()
        await c._async_reminder()
    await hass.async_block_till_done()
    assert len(calls) == 1 and "20:16" in calls[0].data["message"] and "3.1 kWh" in calls[0].data["message"]
    c.data["car_connected"] = 1.0
    with patch("custom_components.ems_mw4.coordinator.dt_util.now", return_value=now + _td(hours=1)):
        await c._async_reminder()
    await hass.async_block_till_done()
    assert len(calls) == 1  # angesteckt: nichts mehr


async def test_room_reference_absence_coldest_room(hass: HomeAssistant) -> None:
    """Abwesenheit (Roy 05.11.2026): kein Raum unter 17 °C – der kälteste aller Räume zählt."""
    from custom_components.ems_mw4.const import ABSENCE_ROOM_SENSORS

    _fill(hass)
    entry = await _setup(hass)
    c = entry.runtime_data
    for e in ABSENCE_ROOM_SENSORS:
        hass.states.async_set(e, "18.0")
    hass.states.async_set("sensor.temperatursensor_schlafzimmer_temperature", "15.7")
    now = dt_util.utcnow()
    ref, _ = c._room_temperature(now)
    assert ref == 18.0  # ohne Abwesenheit zählt das Schlafzimmer nicht
    local = dt_util.now()
    c.absence = {
        "naechte": 5,
        "abfahrt": local - timedelta(days=1),
        "rueckkehr": local + timedelta(days=3),
        "absenken_ab": local - timedelta(days=1),
        "aufheizen_ab": local + timedelta(days=2),
    }
    ref, used = c._room_temperature(now)
    assert ref == 15.7
    assert used == len(ABSENCE_ROOM_SENSORS)
    hass.states.async_set("sensor.temperatursensor_schlafzimmer_temperature", "17.2")
    ref, _ = c._room_temperature(now)
    assert ref == 18.0  # alle mindestens 17: wieder Median der Führungsräume


async def test_reheat_boost(hass: HomeAssistant) -> None:
    """Aufheiz-Boost (Roy 09.11.2026): ab Wiederaufheizen, endet nahe Ziel oder 24 h vor Rückkehr, startet nicht neu."""
    _fill(hass)
    entry = await _setup(hass)
    c = entry.runtime_data
    now = dt_util.now()
    c.absence = {
        "naechte": 9, "abfahrt": now - timedelta(days=8), "rueckkehr": now + timedelta(hours=40),
        "absenken_ab": now - timedelta(days=8, hours=12), "aufheizen_ab": now - timedelta(hours=10),
    }
    assert not c.away_active(now)
    assert c.boost_active(now, room=19.0) is True
    # 24 h vor Rückkehr ist Schluss
    assert c.boost_active(now + timedelta(hours=17), room=19.0) is False
    # fast am Ziel (21 − 0,5): Boost endet und startet nicht neu, auch wenn es wieder kühler wird
    assert c.boost_active(now, room=20.6) is False
    assert c.boost_active(now, room=19.0) is False
    # vor dem Wiederaufheizen kein Boost
    c._boost_done = None
    assert c.boost_active(now - timedelta(hours=11), room=19.0) is False


async def test_room_frozen_temp_and_humidity(hass: HomeAssistant) -> None:
    """Temperatur und Feuchte seit über 8 h gleich bei frischem last_seen: Messung hängt (19.11.2026)."""
    _fill(hass)
    entry = await _setup(hass)
    c = entry.runtime_data
    now = dt_util.utcnow()
    first = DEFAULT_ROOM_SENSORS[0]
    base = first[: -len("_temperature")]
    hass.states.async_set(base + "_last_seen", (now - timedelta(minutes=2)).isoformat())
    hass.states.async_set(base + "_humidity", "41.5")
    assert c._room_value(first, now) is not None
    # 9 h später: beides unverändert -> hängt
    later = now + timedelta(hours=9)
    hass.states.async_set(base + "_last_seen", later.isoformat())
    assert c._room_value(first, later) is None
    assert first in c.rooms_frozen
    # Feuchte bewegt sich, Temperatur ruht -> ruhiger Raum, zählt wieder
    hass.states.async_set(base + "_humidity", "41.0")
    assert c._room_value(first, later) is not None
    assert first not in c.rooms_frozen


async def test_price_shift_in_comfort_and_reheat_model(hass: HomeAssistant) -> None:
    """0.25.0: Preisstufe geht in die Komforttemperatur ein; Aufheizbeginn kommt aus dem Modell und steht dann fest."""
    from custom_components.ems_mw4.const import SWITCH_HEAT_PRICE

    _fill(hass)
    entry = await _setup(hass)
    c = entry.runtime_data
    assert c.switches[SWITCH_HEAT_PRICE] is True
    c.data["room_temp"] = 21.0
    prices = [45.0] * 7 + [55.0] * 8 + [65.0] * 5 + [52.0] * 4
    c._update_proactive([5.0] * 96, None, prices)
    base = c.params.heat_comfort_base_c
    assert c.proactive["preis"]["shift_k"] == 0.5
    assert c.proactive["comfort_target_c"] == round(base + c.proactive["shift_k"] + 0.5, 1)
    c.switches[SWITCH_HEAT_PRICE] = False
    c._update_proactive([5.0] * 96, None, prices)
    assert c.proactive["preis"]["shift_k"] == 0.0
    # Aufheizbeginn aus dem Modell
    now = dt_util.now()
    c.response_model = {"gueltig": True, "a": 0.025, "b": 0.006, "g": 0.06, "verzoegerung_h": 2}
    c.data["room_temp"] = 17.5
    back = now + timedelta(days=4)
    c.absence = {"naechte": 7, "abfahrt": now - timedelta(days=3), "rueckkehr": back,
                 "absenken_ab": now - timedelta(days=3, hours=12), "aufheizen_ab": back - timedelta(hours=72)}
    c._apply_reheat_model(now, [8.0] * 192)
    assert c.absence["aufheizen_nach"] == "Modell"
    assert c.absence["aufheizen_ab"] > back - timedelta(hours=72)
    assert c.away_active(now)
    # begonnen: steht fest, auch wenn das Modell später anders rechnen würde
    later = c.absence["aufheizen_ab"] + timedelta(minutes=1)
    c._apply_reheat_model(later, [8.0] * 192)
    fixed = c.absence["aufheizen_ab"]
    c.absence["aufheizen_ab"] = back - timedelta(hours=72)
    c._apply_reheat_model(later, [-10.0] * 192)
    assert c.absence["aufheizen_ab"] == fixed and not c.away_active(later)
