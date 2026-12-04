"""hems.solar_pv: the pvlib weather adjustment of a solar forecast (#1039 phase 1). pvlib is
an optional extra (``hems[pv]``): without it the forecast comes back unchanged and says so."""
import datetime as dt
import importlib.util

import pytest

from hems import solar_pv

HAS_PVLIB = importlib.util.find_spec("pvlib") is not None
needs_pvlib = pytest.mark.skipif(not HAS_PVLIB, reason="pvlib not installed (hems[pv])")

# A made-up site (no real address): 34° S, north-facing (Open-Meteo azimuth 180 = north).
ARRAY = {"latitude": -34.0, "longitude": 151.0, "altitude_m": 50.0, "tilt": 20.0,
         "azimuth": 180.0, "kwp": 6.0}
NOON = int(dt.datetime(2026, 12, 21, 2, 0, tzinfo=dt.timezone.utc).timestamp())  # 13:00 local


def test_imports_without_pvlib_and_says_so(monkeypatch):
    monkeypatch.setattr(solar_pv, "available", lambda: False)
    rows = [{"start": NOON, "solar_kw": 4.0, "temp_c": 35.0, "cloud_pct": 50}]
    out = solar_pv.adjust(rows, ARRAY)
    assert out["pvlib"] is False
    assert out["hours"] == rows and out["hours"][0] is not rows[0]   # a copy, unchanged
    assert any("pvlib" in a for a in out["assumptions"])


@needs_pvlib
def test_incomplete_array_leaves_the_forecast():
    out = solar_pv.adjust([{"start": NOON, "solar_kw": 4.0}], {"kwp": 6.0})
    assert out["hours"][0]["solar_kw"] == 4.0
    assert out["pvlib"] is False
    assert any("array" in a for a in out["assumptions"])


def test_available_matches_the_install():
    assert solar_pv.available() is HAS_PVLIB


@needs_pvlib
def test_hot_day_derates_more_than_the_simple_model():
    hot = solar_pv.adjust([{"start": NOON, "solar_kw": 4.0, "temp_c": 40.0, "wind_ms": 0.5}],
                          ARRAY)
    mild = solar_pv.adjust([{"start": NOON, "solar_kw": 4.0, "temp_c": 10.0, "wind_ms": 6.0}],
                           ARRAY)
    assert hot["pvlib"] is True
    assert hot["hours"][0]["solar_kw"] < 4.0 < mild["hours"][0]["solar_kw"]
    assert hot["hours"][0]["solar_method"] == "forecast_pvlib_temperature"
    assert any("Faiman" in a for a in hot["assumptions"])


@needs_pvlib
def test_cloud_fills_an_hour_with_no_forecast():
    clear = solar_pv.adjust([{"start": NOON, "solar_kw": None, "cloud_pct": 0, "temp_c": 25}],
                            ARRAY)["hours"][0]
    cloudy = solar_pv.adjust([{"start": NOON, "solar_kw": None, "cloud_pct": 100, "temp_c": 25}],
                             ARRAY)["hours"][0]
    assert clear["solar_method"] == "pvlib_cloud"
    assert 3.0 < clear["solar_kw"] <= 6.0
    assert 0 < cloudy["solar_kw"] < clear["solar_kw"] * 0.5


@needs_pvlib
def test_night_is_zero_and_no_data_stays_missing():
    night = NOON + 12 * 3600
    out = solar_pv.adjust([{"start": night, "solar_kw": None, "cloud_pct": 0},
                           {"start": NOON, "solar_kw": None}], ARRAY)
    assert out["hours"][0]["solar_kw"] == 0.0
    assert out["hours"][1]["solar_kw"] is None
    assert out["hours"][1].get("solar_method") is None


@needs_pvlib
def test_an_hour_without_temperature_is_left_alone():
    out = solar_pv.adjust([{"start": NOON, "solar_kw": 4.0}], ARRAY)
    assert out["hours"][0]["solar_kw"] == 4.0
