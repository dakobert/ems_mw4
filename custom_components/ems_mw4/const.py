"""Konstanten für EMS MW4."""

from __future__ import annotations

from dataclasses import dataclass

DOMAIN = "ems_mw4"
NAME = "EMS MW4"

UPDATE_INTERVAL_S = 60
SAMPLE_MINUTES = (0, 15, 30, 45)
STORE_VERSION = 1
STORE_KEY = f"{DOMAIN}.messreihe"
MAX_SAMPLES = 120 * 96  # 120 Tage im 15-Minuten-Raster
ROOM_MAX_AGE_S = 3 * 3600
ROOM_FROZEN_S = 4 * 3600  # so lange exakt derselbe Wert: Fühler gilt als stumm
ROOM_FROZEN_SEEN_S = 36 * 3600  # Gerät lebt (last_seen frisch), Wert trotzdem so lange gleich: verdächtig
# Temperatur UND Feuchte desselben Geräts so lange exakt gleich: Messung hängt (Tuya bei schwacher
# Batterie, 18./19.11.2026: Wohnzimmer 23 h, Bad EG 27 h eingefroren, last_seen trotzdem frisch)
ROOM_PAIR_FROZEN_S = 8 * 3600
# Grob auflösende Fühler (0,5 K / 1 %, melden nur bei Änderung): Stillstand ist dort normal
# (Küche/EG 1, ZTH05, 20./21.11.2026) – die Paar-Regel gilt für sie nicht
ROOM_COARSE_MODELS = ("ZTH05",)
# Hängender Fühler wird erst nach so langer Zeit gemeldet (Roy 21.11.: nur mehrtägige Probleme)
ROOM_FROZEN_PUSH_S = 48 * 3600
# Auto-Ladestand gilt als veraltet, wenn das Auto so lange nichts meldet (BMW-Störung 23.–25.10.2026)
CAR_SOC_STALE_S = 6 * 3600
# Zeitpunkt des letzten erfolgreichen Abrufs bei BMW (CarData), sonst zählt der Ladestand-Sensor selbst
CAR_DATA_TIME_ENTITY = "sensor.cardata_debug_device_last_telematics_api_call"
# Bis 05.10.2026 abends waren die Heizkreise abgesperrt: Tage davor taugen nicht zum Lernen der Heizlast.
HEAT_DATA_FROM = "2026-10-06"

CONF_ROOM_SENSORS = "room_sensors"

# Räume, die Roy auf 21 °C haben will (11.10.2026). Der erste Fühler ist der Führungsraum.
# Schlafzimmer, Büro, Wohnen/Kochen, Gäste und Empfang regelt Roy am Verteiler bewusst anders (Bad OG: MIN_ROOMS).
DEFAULT_ROOM_SENSORS = [
    "sensor.temperatursensor_wohnzimmer_temperature",
    "sensor.temperatursensor_bad_eg_temperature",
    "sensor.temperatursensor_kuche_temperature",
    "sensor.temperatursensor_eg_1_temperature",  # Flur
]
# Mindesträume (Roy 23.10.2026): Bad OG ist am Verteiler voll offen und bekommt am wenigsten Wärme.
# Fällt es unter seinen Mindestwert, bestimmt es die Raumreferenz. Die anderen Räume drosselt Roy am Verteiler.
MIN_ROOMS = {"sensor.temperatursensor_bad_og_temperature": 20.7}  # Roy 28.11.2026: 20,7 statt 21, nicht tiefer
# Abwesenheit (Roy 05.11.2026): Kein Raum soll unter away_room_c fallen – dann zählt der kälteste aller Räume.
ABSENCE_ROOM_SENSORS = DEFAULT_ROOM_SENSORS + [
    "sensor.temperatursensor_bad_og_temperature",
    "sensor.temperatursensor_buro_temperature",
    "sensor.temperatursensor_kochen_temperature",
    "sensor.temperatursensor_wohnen_temperature",
    "sensor.temperatursensor_schlafzimmer_temperature",
    "sensor.temperatursensor_gaste_temperature",
    "sensor.temperatursensor_empfang_temperature",
]
# Frühere Vorgaben; eine so gespeicherte Auswahl wird durch die aktuelle ersetzt
LEGACY_ROOM_SENSORS = [
    [
        "sensor.temperatursensor_buro_temperature",
        "sensor.temperatursensor_bad_og_temperature",
        "sensor.temperatursensor_bad_eg_temperature",
        "sensor.temperatursensor_kuche_temperature",
        "sensor.temperatursensor_wohnzimmer_temperature",
    ],
    [
        "sensor.temperatursensor_wohnzimmer_temperature",
        "sensor.temperatursensor_bad_eg_temperature",
        "sensor.temperatursensor_bad_og_temperature",
        "sensor.temperatursensor_empfang_temperature",
        "sensor.temperatursensor_wohnen_temperature",
    ],
]


@dataclass(frozen=True)
class Source:
    """Eine Datenquelle: fremde Entität, die EMS MW4 nur liest."""

    key: str
    name: str
    default: str
    unit: str | None = None
    device_class: str | None = None
    factor: float = 1.0
    debounce: bool = False
    precision: int | None = None


# Plausible Bereiche (29.10.2026: die Stiebel meldete per Modbus kurz -3276,6 °C Außentemperatur, Fehlerwert)
VALID_RANGE: dict[str, tuple[float, float]] = {
    "outdoor_temp": (-40.0, 50.0),
    "dhw_temp": (0.0, 95.0),
    "flow_temp": (0.0, 90.0),
    "flow_wp": (0.0, 90.0),
    "return_wp": (0.0, 90.0),
    "flow_target": (0.0, 90.0),
}

# Spreizung Heizung (0.25.2, Roy 25.11.2026): Vorlauf − Rücklauf der Wärmepumpe im Heizbetrieb. Soll am Gerät 5 K;
# dauerhaft deutlich mehr heißt zu wenig Durchfluss (Schlamm, zugedrehte Kreise, Luft).
APPLIANCE_RUN_H = 2.0  # Laufzeit Spül-/Waschmaschine für das günstigste Startfenster
APPLIANCE_EXPORT_KW = 0.5  # Plan speist mindestens so viel ein: Gerät läuft mit PV-Überschuss
SPREAD_ALARM_K = 8.0
SPREAD_MIN_VALUES = 8  # Messpunkte (15 min) mit laufendem Verdichter in 24 h
SPREAD_MAX_FLOW_C = 45.0  # darüber lädt sie Warmwasser
SPREAD_MIN_POWER_W = 300.0

SOURCES: tuple[Source, ...] = (
    Source("pv_power", "PV-Leistung", "sensor.hostname_scb_4fa5bb_sum_power_of_all_pv_dc_inputs", "W", "power", precision=0),
    Source("grid_power", "Netzleistung", "sensor.hostname_scb_4fa5bb_grid_power", "W", "power", precision=0),
    Source("home_power", "Hausverbrauch", "sensor.hostname_scb_4fa5bb_home_power", "W", "power", precision=0),
    Source("battery_power", "Speicherleistung", "sensor.hostname_scb_4fa5bb_battery_power", "W", "power", precision=0),
    Source("battery_soc", "Speicher Ladestand", "sensor.hostname_scb_4fa5bb_battery_soc", "%", "battery", precision=0),
    Source("hp_power", "Wärmepumpe Leistung", "sensor.heizung_stiebel_eltron_wpmsystem_inverter_aufnahmeleistung", "W", "power", factor=1000.0, debounce=True, precision=0),
    Source("dhw_temp", "Warmwasser Temperatur", "sensor.stiebel_eltron_isg_actual_temperature_water", "°C", "temperature", debounce=True, precision=1),
    Source("outdoor_temp", "Außentemperatur", "sensor.stiebel_eltron_isg_outdoor_temperature", "°C", "temperature", debounce=True, precision=1),
    Source("flow_temp", "Heizkreis Temperatur", "sensor.stiebel_eltron_isg_actual_temperature_hk_1", "°C", "temperature", debounce=True, precision=1),
    Source("flow_wp", "Vorlauf Wärmepumpe", "sensor.stiebel_eltron_isg_flow_temperature_wp1", "°C", "temperature", debounce=True, precision=1),
    Source("return_wp", "Rücklauf Wärmepumpe", "sensor.stiebel_eltron_isg_return_temperature_wp1", "°C", "temperature", debounce=True, precision=1),
    Source("flow_target", "Vorlauf Soll", "sensor.stiebel_eltron_isg_target_temperature_hk_1", "°C", "temperature", debounce=True, precision=1),
    Source("sg_ready", "SG-Ready-Zustand", "sensor.stiebel_eltron_isg_sg_ready_state", debounce=True, precision=0),
    Source("compressor", "Verdichter", "binary_sensor.stiebel_eltron_isg_compressor", debounce=True, precision=0),
    # Haushaltsgeräte (0.25.4, Roy 28.11.2026): nur gemessen, nicht gesteuert
    Source("washer_power", "Waschmaschine Leistung", "sensor.shellyplusplugs_e86beae7d958_switch_0_power", "W", "power", precision=0),
    Source("dishwasher_power", "Spülmaschine Leistung", "sensor.spulmaschine_leistung", "W", "power", precision=0),
    Source("wallbox_power", "Wallbox Leistung", "sensor.go_echarger_216292_nrg_12", "W", "power", precision=0),
    Source("car_connected", "Auto angesteckt", "binary_sensor.go_echarger_216292_car", precision=0),
    Source("car_soc", "Auto Ladestand", "sensor.ix1_xdrive30_battery_hv_state_of_charge", "%", "battery", precision=0),
    Source("car_mileage", "Auto Kilometerstand", "sensor.ix1_xdrive30_vehicle_mileage", "km", "distance", precision=0),
    Source("price", "Strompreis", "sensor.zuhause_aktueller_strompreis", "ct/kWh", precision=2),
    Source("pv_fc_today", "PV-Prognose heute", "sensor.none_prognose_heute", "kWh", "energy", precision=1),
    Source("pv_fc_tomorrow", "PV-Prognose morgen", "sensor.none_prognose_morgen", "kWh", "energy", precision=1),
    Source("pv_fc_day_after", "PV-Prognose übermorgen", "sensor.none_prognose_ubermorgen", "kWh", "energy", precision=1),
)

SOURCE_BY_KEY = {s.key: s for s in SOURCES}

KEY_ROOM_TEMP = "room_temp"
KEY_SOURCES_OK = "sources_ok"
KEY_SAMPLES = "samples"

# --- Phase 2: Prognose, Planer, Kosten ---
SLOT_MIN = 15
SLOT_H = SLOT_MIN / 60
HORIZON_SLOTS = 48 * 4
PLAN_MINUTES = (0, 15, 30, 45)
COST_STORE_KEY = f"{DOMAIN}.kosten"
ACCURACY_STORE_KEY = f"{DOMAIN}.plangenauigkeit"

CONF_WEATHER = "weather_entity"
DEFAULT_WEATHER = "weather.menslage"
PV_FORECAST_KEYS = ("pv_fc_today", "pv_fc_tomorrow", "pv_fc_day_after")

KEY_PLAN = "plan"


@dataclass(frozen=True)
class Params:
    """Startwerte des Planers. Werden in Phase 3 zu Einstellungen."""

    battery_kwh: float = 12.5
    battery_min_soc: float = 5.0
    battery_charge_kw: float = 5.0
    battery_charge_kw_high: float = 3.5  # oberhalb von 80 %
    battery_discharge_kw: float = 5.0
    battery_eff_charge: float = 0.906  # hin und zurück rund 82 %
    battery_eff_discharge: float = 0.906
    battery_wear_ct: float = 2.0  # je entladener kWh
    battery_step_kwh: float = 0.02
    feed_in_ct: float = 6.9
    heat_limit_c: float = 15.0
    # Heizlast-Prognose, gemessen in der Nacht 06./07.10.2026: rund 390 W im Mittel bei 15 °C außen.
    # Die Wärmepumpe läuft also schon weit über der Heizgrenze von 15 °C; der Bezugspunkt liegt bei 19 °C.
    heat_load_base_c: float = 19.0
    heat_w_per_k: float = 90.0  # elektrisch je Kelvin unter dem Bezugspunkt, Startwert bis genug Tage vorliegen
    dhw_kwh: float = 1.5
    dhw_kw: float = 2.0
    dhw_skip_above_c: float = 48.0
    dhw_base_c: float = 40.0  # Sollwert außerhalb einer Ladung; Sicherheitsnetz, darunter heizt die Stiebel selbst
    dhw_charge_c: float = 57.0  # Sollwert während einer geplanten Ladung
    dhw_pv_soc: float = 95.0  # Warmwasser mit PV-Überschuss: Hausspeicher mindestens so voll
    dhw_pv_export_w: float = 1500.0  # und mindestens so viel Einspeisung
    dhw_pv_start_below_c: float = 52.0  # Überschuss-Ladung nur starten, wenn der Speicher darunter liegt
    dhw_pv_max_min: float = 45.0  # längste Dauer einer Überschuss-Ladung
    dhw_hot_c: float = 55.0  # ab hier zählt eine Ladung als Hochladung (Legionellenschutz)
    dhw_max_min: float = 90.0  # begonnene Ladung läuft bis zur Schwelle, höchstens so lange
    dhw_hot_force_days: float = 6.0  # so lange ohne Hochladung: nächste Tagesladung wird nicht ausgelassen
    dhw_hot_warn_days: float = 8.0  # so lange ohne Hochladung: Push
    dhw_force: bool = False
    car_kwh: float = 64.7
    car_kw: float = 11.0
    car_min_kw: float = 1.4
    car_target_soc: float = 100.0
    car_reserve_soc: float = 20.0
    pv_safety: float = 0.7  # Abschlag auf die PV-Prognose bei Auto-Entscheidungen
    pv_plan_pct: float = 80.0  # Roy 25.10.: PV-Prognose vorsichtig ansetzen, lieber günstig zukaufen
    car_after_battery_soc: float = 95.0  # PV-Überschuss: erst Speicher bis hier, dann Auto (Roy 12.10.: Speicher vorrangig)
    car_after_battery_soc_sunny: float = 50.0  # wenn morgen viel PV-Überschuss erwartet wird (Sommer): Speicher nur bis hier vorrangig
    car_battery_to_car: bool = False  # vom Coordinator gesetzt: Speicher darf ins Auto entladen (bis zur Schwelle)
    car_cheap_quantile: float = 0.10
    car_now: bool = False  # einmalig: sofort mit voller Leistung bis zum Ladeziel laden
    car_kwh_per_100km: float = 20.0
    car_pv_avg_s: float = 300.0  # PV-Laden: Mittel über 5 min
    car_pv_hold_s: float = 300.0  # PV-Laden: höchstens alle 5 min ändern
    trip_buffer_min: float = 20.0  # Roy 18.10.: ist immer früher da
    trip_ready_min: float = 30.0  # Auto soll so lange vor der Abfahrt fertig geladen sein (Roy 18.10., fest)
    trip_return_buffer_min: float = 20.0  # Nachlauf nach Terminende bis zur Abfahrt nach Hause
    trip_return_traffic: float = 1.3  # Heimfahrt dauert im Feierabendverkehr länger
    trip_home_stay_min: float = 60.0  # Kette, wenn zwischen zwei Terminen weniger Zeit zu Hause bliebe
    allday_depart_h: float = 7.0  # ganztägige Termine: angenommene Abwesenheit
    allday_back_h: float = 17.0
    # Abwesenheit (Roy 26.10.): ab so vielen Nächten am Stück („#übernachtung“) Heizung absenken, Warmwasser aus.
    # 0.25.0 (Roy 25.11.2026): 5 statt 3 – bei 3 Nächten blieben nur ~24 h Absenkung, danach heizte der Boost das
    # leere Haus zu Tagespreisen wieder auf; das kostete mehr, als die Absenkung sparte.
    away_min_nights: int = 5
    away_room_c: float = 17.0  # nicht darunter, gilt für den kältesten Raum
    # Der kälteste Raum liegt ~1,5 K unter den EG-Räumen: Komfortgrundwert bei Abwesenheit daher über dem Raumziel
    away_comfort_offset_k: float = 1.0
    away_dhw_c: float = 15.0  # Warmwasser praktisch aus; vor der Rückkehr wieder normal mit Hochladung
    away_setback_before_h: float = 12.0  # so lange vor der Abfahrt schon absenken (Restwärme nutzen)
    # so lange vor der Rückkehr wieder heizen (Fußbodenheizung ist träge; 06.–10.11.2026: die am Verteiler gedrosselten
    # Räume brauchten bei ~5 °C außen 3–4 Tage). 72 h, davon die ersten 48 h mit Aufheiz-Boost.
    away_reheat_before_h: float = 72.0
    # Aufheiz-Boost (Roy 09.11.2026): volle Anhebung ab Wiederaufheizen; endet, sobald die Referenz das Raumziel bis auf
    # away_boost_margin_k erreicht, spätestens away_boost_end_before_h vor der Rückkehr (Estrich heizt nach)
    away_boost_k: float = 2.5
    away_boost_end_before_h: float = 24.0
    away_boost_margin_k: float = 0.5
    away_min_setback_h: float = 24.0  # kürzer lohnt sich nicht
    # 0.25.0: Aufheizbeginn aus dem Trägheitsmodell (spätester Beginn, mit dem die Referenz das Ziel bis auf
    # away_boost_margin_k away_boost_end_before_h vor der Rückkehr erreicht), plus Puffer. away_reheat_before_h ist
    # dann die Obergrenze.
    away_reheat_buffer_h: float = 12.0
    trip_min_km: float = 5.0  # näher gelegene Ziele zählen nicht als Fahrt
    car_cheap_below_mean_ct: float = 6.0
    base_load_default_w: float = 350.0
    fixed_fee_eur_day: float = 0.46
    # Heizung
    room_target_c: float = 21.0
    room_band_up_c: float = 0.3  # Roy: 21 Grad, 20,5 ist in Ordnung, mehr soll es nicht sein
    room_band_down_c: float = 0.5
    heat_block_enabled: bool = False
    heat_block_max_h: float = 3.0
    heat_block_gap_h: float = 6.0
    heat_block_min_adv_ct: float = 8.0
    heat_block_frost_c: float = 0.0
    heat_block_frost_after_h: float = 6.0
    heat_preheat_h: float = 2.0
    heat_preheat_loss: float = 1.1  # Mehrverbrauch durch höhere Vorlauftemperatur beim Vorheizen
    # Vorausschauend heizen (Fußbodenheizung ist träge)
    heat_comfort_base_c: float = 21.0  # Komforttemperatur der Stiebel ohne Verschiebung
    heat_lookahead_h: float = 24.0
    heat_outdoor_coupling: float = 0.15  # K Raum je K Außentemperatur-Änderung über die Vorausschau
    heat_days_ahead: float = 1.0  # so weit voraus wird auf Kälte geschaut; gemessen 06.10.2026: der Estrich reagiert binnen Stunden
    heat_early_room_margin_c: float = 0.0  # Vorab-Anhebung nur, solange der Raum voraussichtlich nicht über Soll liegt
    heat_days_gain: float = 0.2  # K Anhebung je K, das es kälter wird
    heat_shift_gain: float = 1.5
    heat_shift_max_k: float = 4.0  # Modell (0.24) wählt selbst; bei 0 °C außen braucht es ~24,5
    heat_shift_min_k: float = 1.0
    heat_model_down_k: float = 2.0  # Modell darf so weit unter den Grundwert gehen (früh zurücknehmen)
    # Preisgeführtes Heizen (0.25.0, Roy 25.11.2026): der Estrich als Wärmespeicher. In den heat_price_hours
    # günstigsten Stunden der nächsten 24 h Komfort + heat_price_shift_k, in ebenso vielen teuersten − heat_price_shift_k
    # (energieneutral). Nur bei genug Preisspanne und solange die Referenz im Band Ziel ± heat_price_band_k liegt.
    heat_price_shift_k: float = 0.5
    heat_price_hours: int = 5
    heat_price_min_spread_ct: float = 6.0  # darunter frisst der schlechtere COP beim Vorheizen den Vorteil
    heat_price_band_k: float = 0.3  # Roy: 20,7–21,3 °C
    heat_curve_min: float = 0.35
    heat_curve_max: float = 0.50

# --- Phase 3/5: Einstellungen und Ausführer ---
EXEC_INTERVAL_S = 30
PLAN_MAX_AGE_S = 45 * 60
MODBUS_HUB = "Kostal-BYD"
MODBUS_SLAVE = 71
MODBUS_BATTERY_SETPOINT = 1034

CONF_SG_INPUT_1 = "switch.stiebel_eltron_isg_sg_ready_input_1"
CONF_SG_INPUT_2 = "switch.stiebel_eltron_isg_sg_ready_input_2"
CONF_SG_ACTIVE = "switch.stiebel_eltron_isg_sg_ready_active"
# Sperre ohne SG Ready (am ISG aus seit 07.10.2026): Betriebsart Warmwasserbetrieb = Heizung aus,
# Warmwasser läuft weiter. Roy 04.12.2026: darf das System nutzen.
CONF_OPMODE = "select.stiebel_eltron_isg_operation_mode"
OPMODE_BLOCK = "water_heating"
OPMODE_DEFAULT = "program"
CONF_GOE_FRC = "select.go_echarger_216292_frc"
CONF_GOE_AMP = "number.go_echarger_216292_amp"
CONF_GOE_PSM = "select.go_echarger_216292_psm"

SWITCH_MASTER = "master"
SWITCH_BATTERY = "auto_battery"
SWITCH_DHW = "auto_dhw"
SWITCH_WALLBOX = "auto_wallbox"
SWITCH_HEATING = "auto_heating"
SWITCH_HEAT_BLOCK = "heat_block"
SWITCH_QUIET = "quiet_once"
SWITCH_PROACTIVE = "heat_proactive"
SWITCH_CURVE = "heat_curve_auto"
SWITCH_CAR_NOW = "car_now"
SWITCH_HEAT_PRICE = "heat_price"
CONF_COMFORT_TEMP = "number.stiebel_eltron_isg_comfort_temperature_target_hk1"
# Warmwasser wird über die Sollwerte geladen, nicht über SG Ready: Das Energiemanagement des ISG
# verstellt bei Zustand 3 auch die Heizung und schreibt danach alte Sollwerte zurück (06./07.10.2026).
CONF_DHW_TARGETS = (
    "number.stiebel_eltron_isg_comfort_water_temperature_target",
    "number.stiebel_eltron_isg_eco_water_temperature_target",
)
CONF_HEAT_CURVE = "number.stiebel_eltron_isg_heating_curve_rise_hk1"
CONF_SUMMER_MODE = "binary_sensor.stiebel_eltron_isg_is_in_summer_mode"
COMFORT_WRITE_GAP_S = 3 * 3600
RESPONSE_FIT_GAP_S = 6 * 3600  # Trägheitsmodell alle 6 Stunden neu lernen
CONF_TRIP_CALENDAR = "calendar.roy_conbus"
CONF_ROUTE_DISTANCE = "sensor.here_travel_time_entfernung"
CONF_ROUTE_DURATION = "sensor.here_travel_time_dauer"
ROUTE_STORE_KEY = f"{DOMAIN}.strecken"
ROUTE_MAX_AGE_DAYS = 30
# Adresssuche für Termine ohne Koordinaten (Roy 30.11.2026): HERE-Schlüssel der Fahrzeit-Integration
GEOCODE_URL = "https://geocode.search.hereapi.com/v1/geocode"
GEOCODE_MIN_SCORE = 0.6
GEOCODE_RETRY_DAYS = 7
# Preisprognose über Tibber hinaus (Roy 30.11.2026): erst Anzeige und Schattenrechnung, keine Steuerung
PRICECAST_URL = "https://epexpredictor.batzill.com/prices"
PRICECAST_PARAMS = {"region": "DE", "unit": "CT_PER_KWH", "hourly": "true", "hours": "120",
                    "surcharge": "17.66", "taxPercent": "19"}  # feste Aufschläge netto laut Tibber-Rechnung
PRICECAST_EVERY_S = 3600
PRICECAST_STORE_KEY = f"{DOMAIN}.preisprognose"
CURVE_WRITE_GAP_S = 72 * 3600
BLOCK_LOG_STORE_KEY = f"{DOMAIN}.sperren"
NOTIFY_SERVICE = "mobile_app_iphone_von_roy"
CONF_PERSON = "person.roy"  # Erinnerung ans Anstecken nur, wenn Roy zu Hause ist (20.11.2026)


@dataclass(frozen=True)
class Setting:
    """Einstellbarer Parameter des Planers."""

    key: str  # Feldname in Params
    name: str
    minimum: float
    maximum: float
    step: float
    unit: str | None
    icon: str


SETTINGS: tuple[Setting, ...] = (
    Setting("battery_min_soc", "Speicher Mindest-Ladestand", 5, 50, 1, "%", "mdi:battery-low"),
    Setting("battery_wear_ct", "Speicher Verschleißansatz", 0, 10, 0.5, "ct/kWh", "mdi:battery-heart-variant"),
    Setting("pv_plan_pct", "PV-Prognose: Anteil für Planung", 50, 100, 5, "%", "mdi:solar-power-variant"),
    Setting("feed_in_ct", "Einspeisevergütung", 0, 20, 0.1, "ct/kWh", "mdi:transmission-tower-export"),
    Setting("car_target_soc", "Auto Ladeziel", 50, 100, 5, "%", "mdi:car-electric"),
    Setting("car_after_battery_soc", "Auto-PV-Laden erst ab Speicher", 50, 100, 5, "%", "mdi:home-battery"),
    Setting("car_reserve_soc", "Auto Grundreserve", 0, 50, 5, "%", "mdi:car-battery"),
    Setting("car_cheap_below_mean_ct", "Auto sehr günstig: Abstand zum Mittel", 0, 20, 0.5, "ct/kWh", "mdi:cash-minus"),
    Setting("car_kwh_per_100km", "Auto Verbrauch", 12, 30, 0.5, "kWh/100 km", "mdi:speedometer"),
    Setting("trip_buffer_min", "Fahrt: Puffer vor Abfahrt", 0, 60, 5, "min", "mdi:clock-start"),
    Setting("dhw_kwh", "Warmwasser Energie je Ladung", 0.5, 4, 0.1, "kWh", "mdi:water-boiler"),
    Setting("dhw_skip_above_c", "Warmwasser: heute keine Ladung ab", 38, 60, 1, "°C", "mdi:thermometer-water"),
    Setting("away_room_c", "Abwesenheit: Mindesttemperatur je Raum", 15, 20, 0.5, "°C", "mdi:home-thermometer-outline"),
    Setting("away_reheat_before_h", "Abwesenheit: Aufheizen höchstens vor Rückkehr", 12, 168, 6, "h", "mdi:radiator"),
    Setting("away_boost_k", "Abwesenheit: Anhebung beim Aufheizen", 0, 4, 0.5, "K", "mdi:arrow-up-bold-circle"),
    Setting("away_boost_end_before_h", "Abwesenheit: Boost endet vor Rückkehr", 6, 72, 6, "h", "mdi:timer-off"),
    Setting("heat_limit_c", "Heizgrenze", 10, 20, 0.5, "°C", "mdi:thermometer-lines"),
    Setting("room_target_c", "Raumtemperatur Soll", 18, 24, 0.5, "°C", "mdi:home-thermometer"),
    Setting("heat_comfort_base_c", "Heizung: Komforttemperatur Grundwert", 18, 25, 0.5, "°C", "mdi:thermometer"),
    Setting("heat_shift_max_k", "Heizung: größte Anhebung", 0, 6, 0.5, "K", "mdi:arrow-up-bold"),
    Setting("heat_curve_min", "Heizkurve: kleinste Steilheit", 0.2, 1.0, 0.05, None, "mdi:chart-bell-curve-cumulative"),
    Setting("heat_curve_max", "Heizkurve: größte Steilheit", 0.2, 1.0, 0.05, None, "mdi:chart-bell-curve-cumulative"),
    # 0.25.3: Versuchsreihe Estrich als Speicher (Roy 26.11.2026, bis April 2027)
    Setting("heat_price_shift_k", "Preisgeführt: Verschiebung", 0, 2, 0.25, "K", "mdi:swap-vertical"),
    Setting("heat_price_hours", "Preisgeführt: Stunden je Richtung", 2, 10, 1, "h", "mdi:clock-outline"),
    Setting("heat_price_band_k", "Preisgeführt: Band um Raumziel", 0.1, 0.8, 0.1, "K", "mdi:arrow-expand-vertical"),
    Setting("heat_price_min_spread_ct", "Preisgeführt: Mindest-Preisspanne", 2, 20, 1, "ct/kWh", "mdi:cash-check"),
    Setting("heat_block_max_h", "Sperre: längste Dauer", 0.5, 3, 0.25, "h", "mdi:timer-sand"),
    Setting("heat_block_gap_h", "Sperre: Mindestabstand", 2, 24, 1, "h", "mdi:timer-pause"),
    Setting("heat_block_min_adv_ct", "Sperre: Mindest-Preisvorteil", 2, 30, 0.5, "ct/kWh", "mdi:cash-check"),
    Setting("heat_block_frost_c", "Sperre: keine unter Außentemperatur", -10, 10, 0.5, "°C", "mdi:snowflake-alert"),
)
