"""The weather on a solar forecast, with pvlib (#1039 phase 1). Optional: ``pip install
"hems[pv]"``. Without pvlib this module still imports, and :func:`adjust` returns the
forecast unchanged with a note in ``assumptions``.

With pvlib and the array known (``latitude``, ``longitude``, ``tilt``, ``azimuth``, ``kwp``;
``altitude_m`` optional), each hour of the forecast:

- **has a forecast kW and a temperature:** the cell temperature is pvlib's Faiman model
  (air temperature, plane-of-array irradiance, wind; 1 m/s when not given) in place of the
  simple NOCT model :func:`hems.forecast.solar` uses, so the kW is scaled by the ratio of
  the two temperature losses. The irradiance is the forecast's own (it already has the
  cloud in it), worked back from the kW;
- **has no forecast kW but a cloud cover:** the kW is modelled: clear-sky irradiance
  (Ineichen) reduced linearly by the cloud (Larson et al. 2016, as pvlib's former forecast
  module), split into direct and diffuse (Erbs), turned onto the panels (isotropic sky),
  then the cell temperature (Faiman) and PVWatts DC × the derate;
- **has neither:** stays missing.

``azimuth`` is Open-Meteo's, as everywhere in hems: 0 = south, −90 = east, 90 = west,
±180 = north.
"""
from __future__ import annotations

import importlib.util

from . import forecast as hforecast

#: The array fields needed (``altitude_m`` is optional: pvlib looks it up).
REQUIRED = ("latitude", "longitude", "tilt", "azimuth", "kwp")
#: Wind speed (m/s) when the hour has none.
WIND_MS = 1.0
#: Linear cloud → irradiance: GHI = clear-sky GHI × (OFFSET + (1 − OFFSET) × (1 − cloud)).
CLOUD_OFFSET = 0.35


def available() -> bool:
    """pvlib is installed (the ``pv`` extra)."""
    return importlib.util.find_spec("pvlib") is not None


def _f(v) -> float | None:
    try:
        return None if v is None else float(v)
    except (TypeError, ValueError):
        return None


def _loss(cell_c: float, coeff_pct: float) -> float:
    return 1.0 + coeff_pct / 100.0 * (cell_c - 25.0)


def adjust(hours: list[dict], array: dict, *, derate: float = hforecast.DERATE,
           temp_coeff_pct: float = hforecast.TEMP_COEFF_PCT,
           noct_c: float = hforecast.NOCT_C) -> dict:
    """``hours``: ``[{start, duration_s (3600), solar_kw, temp_c, cloud_pct, wind_ms}]``.
    Returns ``{"hours", "assumptions", "pvlib"}``: copies of the rows, ``solar_kw`` adjusted
    where pvlib could, each changed row with ``solar_method`` (``forecast_pvlib_temperature``
    or ``pvlib_cloud``); ``pvlib`` says whether it was used."""
    rows = [dict(h) for h in hours]
    if not available():
        return {"hours": rows, "pvlib": False, "assumptions": [
            "pvlib not installed (hems[pv]): the solar forecast is used as it is"]}
    missing = [k for k in REQUIRED if _f(array.get(k)) is None]
    if missing:
        return {"hours": rows, "pvlib": False, "assumptions": [
            f"pvlib not used: the array's {', '.join(missing)} not known"]}
    if not rows:
        return {"hours": rows, "pvlib": True, "assumptions": []}

    import pandas as pd
    from pvlib import irradiance, location, pvsystem, temperature

    kwp, tilt = float(array["kwp"]), float(array["tilt"])
    az = (float(array["azimuth"]) + 180.0) % 360.0           # pvlib: 180 = south
    alt = _f(array.get("altitude_m"))
    loc = location.Location(float(array["latitude"]), float(array["longitude"]), altitude=alt)
    mids = pd.DatetimeIndex([pd.Timestamp(int(r["start"]) + int(r.get("duration_s") or 3600) / 2,
                                          unit="s", tz="UTC") for r in rows])
    sp = loc.get_solarposition(mids)
    cs = loc.get_clearsky(mids, solar_position=sp)

    n_temp = n_cloud = 0
    for i, r in enumerate(rows):
        kw, t_air = _f(r.get("solar_kw")), _f(r.get("temp_c"))
        wind = _f(r.get("wind_ms"))
        wind = WIND_MS if wind is None else wind
        cloud = _f(r.get("cloud_pct"))
        if kw is not None:
            if t_air is None or kw <= 0:
                continue
            # The forecast's irradiance, worked back from its kW through its NOCT loss.
            g = kw * 1000.0 / (kwp * derate)
            for _ in range(3):
                old = _loss(t_air + (noct_c - 20.0) / 800.0 * g, temp_coeff_pct)
                g = kw * 1000.0 / (kwp * derate * max(old, 0.05))
            cell = float(temperature.faiman(g, t_air, wind_speed=wind))
            new = _loss(cell, temp_coeff_pct)
            r["solar_kw"] = round(max(0.0, kw * new / max(old, 0.05)), 3)
            r["solar_method"] = "forecast_pvlib_temperature"
            n_temp += 1
        elif cloud is not None:
            zen, sazi = float(sp["apparent_zenith"].iloc[i]), float(sp["azimuth"].iloc[i])
            ghi = float(cs["ghi"].iloc[i]) * (CLOUD_OFFSET + (1 - CLOUD_OFFSET)
                                              * (1 - min(100.0, max(0.0, cloud)) / 100))
            parts = irradiance.erbs(ghi, zen, mids[i].day_of_year)
            poa = irradiance.get_total_irradiance(tilt, az, zen, sazi, float(parts["dni"]),
                                                  ghi, float(parts["dhi"]))["poa_global"]
            poa = max(0.0, float(poa)) if poa == poa else 0.0
            cell = float(temperature.faiman(poa, 25.0 if t_air is None else t_air,
                                            wind_speed=wind))
            dc = float(pvsystem.pvwatts_dc(poa, cell, kwp, temp_coeff_pct / 100.0))
            r["solar_kw"] = round(max(0.0, dc * derate), 3)
            r["solar_method"] = "pvlib_cloud"
            n_cloud += 1
    notes = []
    if n_temp:
        notes.append(f"pvlib: cell temperature from the forecast air temperature (Faiman) "
                     f"for {n_temp} hour{'s' if n_temp != 1 else ''}")
    if n_cloud:
        notes.append(f"pvlib: solar modelled from the cloud cover (clear sky × cloud) for "
                     f"{n_cloud} hour{'s' if n_cloud != 1 else ''} with no solar forecast")
    if alt is None and (n_temp or n_cloud):
        notes.append("Altitude not given: pvlib looked it up")
    return {"hours": rows, "pvlib": True, "assumptions": notes}
