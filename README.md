# hems

An engine for [OUTUS](https://github.com/david2069/outus), the Open Utility Tariff & Usage
Specification. It reads OUTUS plans and price series, keeps the usage ledger, and writes
OUTUS bills with every line explained.

- **Implements:** OUTUS v1 (electricity). The spec is published separately; hems is one
  implementation of it.
- **Python ≥ 3.11, no I/O.** One dependency, `tzdata`, so time zones work on any image.
  One optional extra, `pv` (`pip install "hems[pv]"`), adds pvlib for `hems.solar_pv`.
  Callers supply readings, prices and the plan, and store the results. I/O adapters (such as
  Open-Meteo) are separate modules under `hems.adapters`.
- **Used by:** the FranklinWH Direct Connect and Modbus bridges.

| Module | Job |
|---|---|
| `hems.ledger` | grid readings from the devices behind a meter → 5-minute usage intervals |
| `hems.prices` | a price series: price at an interval's start, later kinds replace earlier ones |
| `hems.billing` | an OUTUS bill from a plan and the ledger, with formulas; provisional bills project to the period's end; `now_rates` for the live band and rate |
| `hems.periods` | billing period bounds (monthly, bimonthly, quarterly) |
| `hems.plans` | checks a schema can't express (overlapping plans, wrong charge class, unpriced gaps) |
| `hems.setup` | setup steps in order: site → meter → plan → tariffs |
| `hems.profile_v1` | imports a `franklinwh-bridge/tariff-profile` v1 file as an OUTUS plan; a dynamic profile is priced from a price series (`PriceBook`) |
| `hems.wear` | battery wear: warranty setup fields, wear cost per kWh, throughput pace budget, dispatch events, round-trip efficiency from SoC-matched cycles |
| `hems.forecast` | solar (irradiance × kWp, cell temperature, self-calibration), the load model (calendar × season, comfort band, cold start, hour-of-day and baseline fallbacks), battery temperature limit, walk-forward backtest, HAEO publishing |
| `hems.loads` | HEMS setup: device types (value → label), always-on load and usage periods to confirm, heavy loads and EV charger checked against capabilities, expected hours, soak trigger |
| `hems.dispatch` | Smart Dispatch: the questions to ask once a plan is entered (target: Emergency Backup only, TOU, lowest cost with demand charges, self-consumption, most export earnings; SoC band; grid charging and export allowed, limited or prohibited), prices per step from a plan (and a `PriceBook` for a dynamic plan, with where each price came from), a 24-hour SoC plan by dynamic programming (never worse than self-consumption), the action now |
| `hems.model` | the next hours from now, hour by hour: solar, load, battery kW (+ charge / − discharge) and SoC, grid import and export, cost and credit, under Self-Consumption, Time-of-Use windows, Emergency Backup or a Smart Dispatch plan; totals and the assumptions used. One battery model with `hems.dispatch` (`battery_step`) |
| `hems.solar_pv` | optional, with the `pv` extra (pvlib): the weather on a solar forecast, the cell temperature from the air temperature (Faiman) and, for hours with no forecast, solar from the cloud cover (clear sky × cloud). Without pvlib the forecast is returned unchanged, with a note |
| `hems.adapters.open_meteo` | Open-Meteo forecast and archive: irradiance and temperature rows, and the forecast's cloud cover (does network I/O) |

```
pip install -e ".[test]"        # add ,pv to run the pvlib tests too
pytest
```

The tests check every bill hems writes against the OUTUS v1 schemas, copied in
`tests/outus-v1/`.

## Licence
MIT
