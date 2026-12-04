# Changelog

## [Unreleased]

## [0.4.0] — 2026-12-05

### Added
- `hems.model.run`: the next hours modelled from now (#1039 phase 1, FranklinWH Direct
  Connect Bridge). Per hour: solar, load, battery kW (+ charge / − discharge), SoC at the
  hour's end, grid import and export (kW and kWh), cost (import × buy price) and credit
  (export × sell price); `totals` and the `assumptions` used. Modes: Self-Consumption,
  Time-of-Use (windows with the FranklinWH app's six dispatches, `ACTIONS`), Emergency
  Backup (charges back up to the reserve, never discharges) and a Smart Dispatch plan
  (self-consumption after it). It keeps the reserve, the power limits and the round trip
  (given, else `hems.wear.efficiency`'s median, else 90 %). Steps of 15 minutes inside
  each hour, so a window that starts on the half hour counts from there.
- `hems.dispatch.battery_step`: one battery step (power limits, SoC band, round trip),
  now used by Smart Dispatch's self-consumption and by `hems.model`: one battery model.
- `hems.solar_pv` and the optional `pv` extra (`pvlib>=0.16`, BSD-3-Clause): with the array
  known, an hour with a forecast and a temperature gets pvlib's Faiman cell temperature in
  place of the NOCT one; an hour with no forecast and a cloud cover is modelled (Ineichen
  clear sky × cloud, Erbs, isotropic sky, PVWatts). Without pvlib it imports, and
  `adjust` returns the forecast unchanged with a note. CI runs the tests with and without
  the extra.
- `hems.adapters.open_meteo`: the forecast asks for `cloud_cover`, parsed as `cloud_pct`
  (the archive request is unchanged; a reply without it parses as before).

## [0.3.4] — 2026-12-01

### Changed
- `billing.bill`: an interval charge's formula says how many kWh had no price: "6.000 kWh
  with no price" when none did (was "0.000 kWh × prices (0 intervals)"), else "… ,
  3.000 kWh with no price" after the priced part. A dynamic plan billed without a
  `PriceBook` for its intervals shows this.

## [0.3.3] — 2026-12-01

### Fixed
- `profile_v1.from_tariff_profile`: a dynamic profile (`pricing.kind: dynamic`, no seasons or
  default rate) became a plan with no tariffs, so `dispatch.step_prices` ignored a `PriceBook`
  and priced every step at 0 (#7). It now has import and export tariffs priced from the series
  (`basis: series`; provider `aemo` every 5 min for AusNEM, `ha_entity` every 30 min for Home
  Assistant); its fixed, demand and export charges still apply. `plan_facts` reports it as
  dynamic. Without a `PriceBook` its energy is unpriced, as for any series tariff.

### Added
- `dispatch.step_prices`: each step has `price_kind`, where its import price came from: the
  series' kind (`forecast`, `actual`, or `estimate` when the last price is carried forward),
  `static` for the plan's own rates, `missing` when a series has no price.

## [0.3.2] — 2026-11-25

### Added
- `hems.loads`: a run window may carry `days`, weekday numbers with Monday = 0 (`DAYS` are
  their labels); without it the window runs every day. `expected_hourly` follows them, with a
  window's hours after midnight on the next day, and returns `{}` on a day the load doesn't
  run. `check` reports bad `days`.

## [0.3.1] — 2026-11-25

### Added
- `hems.forecast.predict_load(…, baseline_kwh=)`: where the model and the cold start have no
  value for an hour, the hour-of-day median of the history (`method: hour_of_day`, from one
  day of history), then `baseline_kwh`, e.g. the user's always-on load (`method: baseline`).
  The model keeps the hour-of-day medians as `hourly`. Without either, kwh stays None.

## [0.3.0] — 2026-11-24

### Added
- `hems.dispatch` (#612 §7, Smart Dispatch):
  - `questions(plan)`: once a utility plan is entered, the user's target (`OBJECTIVES`:
    Emergency Backup only, TOU, lowest cost including demand charges, self-consumption, most
    export earnings), the SoC band for it, solar size, grid charging and export (allowed,
    limited to a kW size, or prohibited), export from the battery, demand-peak shaving and an
    export-penalty note. Only the questions the plan and site need; pre-filled answers are
    "please confirm". `plan_facts`, `DEFAULTS` per target, `check`.
  - `step_prices(plan, …)`: import price, export value (credits less export charges) and
    demand rate per step, from the plan and a price series.
  - `plan_24h(steps, battery, values)`: dynamic programming over SoC (1 % × 30 min) with
    power limits, round trip, wear per kWh, the SoC band, grid-charge and export limits,
    negative feed-in, the demand charge on the window's peak (lowest feasible cap searched),
    Emergency Backup holding and filling first, off grid = no grid actions. Never worse than
    self-consumption. Each step: action (`self`, `charge`, `discharge`, `hold`), kW, SoC,
    grid flows, cost and reason; the result: cost, baseline, saving, value of stored energy,
    cost per 10 %, assumptions.
  - `decide(result, now)`: the action now, until when, its target SoC and why.

## [0.2.1] — 2026-11-24

### Changed
- `hems.loads.DEVICE_TYPES`: the device types as a fixed list, value → label (EV charger,
  hot water, heat pump, air conditioning, pool pump, spa, well pump, dryer, washing machine,
  dishwasher, oven, other). `check()` refuses any other value, so a typed "EV charger" no
  longer silently loses the EV fields.

## [0.2.0] — 2026-11-17

### Added
- `hems.wear` (#612 §6): warranty inputs as setup fields the cloud only pre-fills (please
  confirm); wear cost per kWh = (replacement − end-of-warranty value) ÷ warranted throughput,
  with its formula; the throughput pace budget and its rising (never blocking) penalty; pace
  ratio; cycles and the optional daily cap; usable capacity from SoH; dispatch events from
  samples (returned, never stored); round-trip efficiency from SoC-matched cycles as a rolling
  30-day median, banded by power and temperature once a band has 5 cycles; daily records.
- `hems.forecast` (#612 §4): solar from plane-of-array irradiance × kWp × derate with a
  cell-temperature loss and self-calibration against measured days (P10/P50/P90 from ensemble
  members); the load model (time of day × day type × season, heating and cooling around a
  learned comfort band, direct per-hour prediction, cold start from the weekday-hour median of
  the last 11 weeks, declared loads taken out); the battery temperature limit from a setup
  table; a walk-forward backtest against the cold start and persistence; the 7-day declared
  load check; HAEO-format 30-minute publishing.
- `hems.loads` (#612 §5): the opt-in notice; always-on load and usage periods pre-filled to
  confirm; heavy loads (measurement best first, units summed and converted, run times or
  "follows the weather", circuit), deferrable, sheddable and soak control, the EV charger, all
  checked against the bridge's capabilities; a load's expected hours; the soak trigger.
- `hems.adapters.open_meteo`: forecast and archive requests and parsing (UTC rows).

### Changed
- `tzdata` is a dependency (#612 design, point 7), so time zones work on images without one.

## [0.1.2] — 2026-11-15

### Fixed
- Rates in bill formulas read `$0.30`, `$1.10`, not `$0.3`, `$1.1` (two to four decimals).

## [0.1.1] — 2026-11-15

### Added
- `ledger.open_interval(state)`: the interval still open, so far, so a provisional bill includes the current five minutes.

### Fixed
- A v1 fixed charge with no description was labelled with its raw type (`supply`); it is now `Supply`, `Metering fee`.

## [0.1.0] — 2026-11-15

### Added
- `hems` 0.1.0, an OUTUS v1 engine: ledger, prices, billing (interval and period charges, explainable line items, provisional bills with projection), billing periods, plan checks, setup steps, and v1 tariff-profile import. Moved out of the OUTUS repo so the spec is published on its own.
