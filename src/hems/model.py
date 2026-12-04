"""The next hours modelled from now (#1039 phase 1): solar, home load, the battery and the
grid, hour by hour, with cost and credit, under the gateway's mode or a Smart Dispatch plan.

- **One battery model.** Each step's energy is :func:`hems.dispatch.battery_step`, the step
  Smart Dispatch's self-consumption uses: the power limits, the SoC band (the reserve up to
  ``max_soc_pct``) and the round trip.
- **Modes.** ``self_consumption`` (store surplus solar, cover the home, down to the reserve);
  ``backup`` (Emergency Backup: charge back up to the reserve from solar and the grid, store
  surplus solar, never discharge); ``tou`` (each window's ``action``, self-consumption
  outside them); ``plan`` (a Smart Dispatch plan's battery kW, self-consumption after it).
- **Steps.** 15 minutes inside each hour, so a window or a plan step that starts on the
  half hour counts from there; the hour's row is their mean.

Pure: the caller supplies the forecasts, the prices and the battery, and stores nothing.
"""
from __future__ import annotations

import math

from .dispatch import battery_step

#: The modes, value → label (the FranklinWH app's names).
MODES = {"self_consumption": "Self-Consumption", "tou": "Time-of-Use",
         "backup": "Emergency Backup", "plan": "Smart Dispatch plan"}
#: What a Time-of-Use window has the battery do, value → label. The FranklinWH app's TOU
#: dispatches map onto these: aPower to home, on standby, charges from solar,
#: self-consumption, to home/grid, charges from solar/grid.
ACTIONS = {"discharge_home": "aPower to home", "standby": "aPower on standby",
           "charge_solar": "aPower charges from solar", "self_consumption": "Self-Consumption",
           "discharge_grid": "aPower to home/grid", "charge_grid": "aPower charges from solar/grid"}
#: Round trip used until one is measured (as Smart Dispatch).
DEFAULT_ROUND_TRIP = 0.9
#: Steps inside an hour.
SUBSTEP_S = 900


def _f(v) -> float | None:
    try:
        return None if v is None else float(v)
    except (TypeError, ValueError):
        return None


def _windows(windows: list[dict] | None) -> list[dict]:
    out = []
    for w in windows or []:
        if w.get("action") not in ACTIONS:
            raise ValueError(f"window action: one of {', '.join(ACTIONS)}")
        out.append({"start": float(w["start"]), "end": float(w["end"]), "action": w["action"]})
    return out


def _plan_steps(plan) -> list[dict]:
    steps = plan.get("steps") if isinstance(plan, dict) else plan
    return [{"start": float(s["start"]), "end": float(s["start"]) + float(s.get("duration_s") or 1800),
             "kw": float(s.get("battery_kw") or 0.0)} for s in steps or []]


def _at(spans: list[dict], t: float) -> dict | None:
    return next((s for s in spans if s["start"] <= t < s["end"]), None)


def run(hours: list[dict], battery: dict, *, mode: str = "self_consumption",
        windows: list[dict] | None = None, plan: dict | list | None = None,
        round_trip: float | None = None, efficiency: dict | None = None,
        max_soc_pct: float = 100.0) -> dict:
    """Model ``hours`` from now, each ``{start, duration_s (3600), solar_kw, load_kw,
    import_price, export_price, temp_c, cloud_pct}`` (a missing solar or load is taken as
    0 and counted; a missing price leaves that hour's cost or credit out).

    ``battery``: ``capacity_kwh`` (usable), ``soc_pct`` now, ``max_charge_kw``,
    ``max_discharge_kw``, ``reserve_pct`` (the lowest SoC; 0 when not given).
    ``windows`` (``tou``): ``[{start, end, action}]`` in epoch seconds, ``action`` from
    ``ACTIONS``. ``plan`` (``plan``): ``hems.dispatch.plan_24h``'s result or its ``steps``.
    ``round_trip``: the battery's; else ``efficiency``'s median (``hems.wear.efficiency``);
    else ``DEFAULT_ROUND_TRIP``.

    Each hour: ``solar_kw``, ``load_kw``, ``battery_kw`` (**+ charge / − discharge**, at the
    battery's terminals), ``soc_pct`` at the hour's end, ``grid_import_kw`` and
    ``grid_export_kw`` (the hour's means), ``import_kwh``, ``export_kwh``, ``cost``
    (import × buy price), ``credit`` (export × sell price), ``action``, and the weather given.
    Also ``totals`` and the ``assumptions`` used."""
    if mode not in MODES:
        raise ValueError(f"mode: one of {', '.join(MODES)}")
    cap = _f(battery.get("capacity_kwh")) or 0.0
    if cap <= 0:
        raise ValueError("battery capacity_kwh must be above 0")
    pc = _f(battery.get("max_charge_kw")) or 5.0
    pd = _f(battery.get("max_discharge_kw")) or 5.0
    reserve = _f(battery.get("reserve_pct")) or 0.0
    hi = max(reserve, float(max_soc_pct))
    soc0 = _f(battery.get("soc_pct"))
    assumptions = []
    if soc0 is None:
        soc0 = reserve
        assumptions.append(f"SoC now not known: started at the reserve, {reserve:g}%")
    if round_trip:
        rt, rt_src = float(round_trip), "given"
    elif efficiency and efficiency.get("median"):
        rt, rt_src = float(efficiency["median"]), "measured (battery wear)"
    else:
        rt, rt_src = DEFAULT_ROUND_TRIP, "until measured"
    eta = math.sqrt(rt)
    wins = _windows(windows) if mode == "tou" else []
    steps = _plan_steps(plan) if mode == "plan" else []
    lim = {"capacity_kwh": cap, "min_soc_pct": reserve, "max_soc_pct": hi,
           "max_charge_kw": pc, "max_discharge_kw": pd, "eta": eta}

    e = cap * soc0 / 100
    rows = []
    no_solar = no_load = unpriced = unsold = past_plan = 0
    for hr in hours:
        start, dur = int(hr["start"]), int(hr.get("duration_s") or 3600)
        solar, load = _f(hr.get("solar_kw")), _f(hr.get("load_kw"))
        no_solar += solar is None
        no_load += load is None
        solar, load = solar or 0.0, load or 0.0
        surplus = solar - load
        n = max(1, round(dur / SUBSTEP_S))
        h = dur / n / 3600
        b_sum = imp_sum = exp_sum = 0.0
        acts: dict[str, int] = {}
        for k in range(n):
            t = start + k * dur / n
            act = mode
            if mode == "self_consumption":
                kw = surplus
            elif mode == "backup":
                need = max(0.0, cap * reserve / 100 - e) / eta / h
                kw = max(min(pc, need), surplus, 0.0)
            elif mode == "tou":
                w = _at(wins, t)
                act = w["action"] if w else "self_consumption"
                kw = {"self_consumption": surplus, "discharge_home": min(0.0, surplus),
                      "standby": 0.0, "charge_solar": max(0.0, surplus),
                      "discharge_grid": -pd, "charge_grid": pc}[act]
            else:
                s = _at(steps, t)
                if s is None:
                    act, kw = "self_consumption", surplus
                    past_plan += 1
                else:
                    kw = s["kw"]
            de = battery_step(e, kw, h, **lim)
            e += de
            b = (de / eta if de > 0 else de * eta) / h
            net = load - solar + b
            b_sum += b
            imp_sum += max(0.0, net)
            exp_sum += max(0.0, -net)
            acts[act] = acts.get(act, 0) + 1
        hours_ = dur / 3600
        imp_kw, exp_kw = imp_sum / n, exp_sum / n
        pi, pe = _f(hr.get("import_price")), _f(hr.get("export_price"))
        unpriced += pi is None
        unsold += pe is None
        imp_kwh, exp_kwh = imp_kw * hours_, exp_kw * hours_
        row = {"start": start, "duration_s": dur, "solar_kw": round(solar, 4),
               "load_kw": round(load, 4), "battery_kw": round(b_sum / n, 4),
               "soc_pct": round(e / cap * 100, 2), "grid_import_kw": round(imp_kw, 4),
               "grid_export_kw": round(exp_kw, 4), "import_kwh": round(imp_kwh, 4),
               "export_kwh": round(exp_kwh, 4), "import_price": pi, "export_price": pe,
               "cost": None if pi is None else round(imp_kwh * pi, 4),
               "credit": None if pe is None else round(exp_kwh * pe, 4),
               "action": max(acts, key=lambda a: acts[a])}
        for k in ("temp_c", "cloud_pct"):
            if hr.get(k) is not None:
                row[k] = hr[k]
        rows.append(row)

    def tot(key, sign=None):
        vals = [r[key] * r["duration_s"] / 3600 for r in rows]
        if sign:
            vals = [max(0.0, sign * v) for v in vals]
        return round(sum(vals), 3)

    cost = sum(r["cost"] for r in rows if r["cost"] is not None)
    credit = sum(r["credit"] for r in rows if r["credit"] is not None)
    totals = {"hours": len(rows), "solar_kwh": tot("solar_kw"), "load_kwh": tot("load_kw"),
              "import_kwh": round(sum(r["import_kwh"] for r in rows), 3),
              "export_kwh": round(sum(r["export_kwh"] for r in rows), 3),
              "charge_kwh": tot("battery_kw", 1), "discharge_kwh": tot("battery_kw", -1),
              "cost": round(cost, 4), "credit": round(credit, 4),
              "net_cost": round(cost - credit, 4), "start_soc_pct": round(soc0, 2),
              "end_soc_pct": rows[-1]["soc_pct"] if rows else round(soc0, 2),
              "min_soc_pct": min((r["soc_pct"] for r in rows), default=round(soc0, 2)),
              "unpriced_hours": unpriced}

    assumptions = [
        f"Mode: {MODES[mode]}",
        f"Battery {cap:g} kWh usable, {pc:g} kW charge / {pd:g} kW discharge",
        f"Round trip {rt:.0%}, {rt_src}",
        f"SoC kept between the reserve, {reserve:g}%, and {hi:g}%",
    ] + assumptions
    if mode == "backup":
        assumptions.append("Emergency Backup: charges back up to the reserve from solar and "
                           "the grid, stores surplus solar, never discharges")
    if mode == "tou" and not wins:
        assumptions.append("Time-of-Use with no windows: self-consumption throughout")
    if mode == "plan" and past_plan:
        assumptions.append("After the Smart Dispatch plan ends: self-consumption")
    if no_solar:
        assumptions.append(f"No solar forecast for {no_solar} of {len(rows)} hours: taken as 0")
    if no_load:
        assumptions.append(f"No load forecast for {no_load} of {len(rows)} hours: taken as 0")
    if unpriced:
        assumptions.append(f"No buy price for {unpriced} of {len(rows)} hours: their import "
                           "isn't costed")
    if unsold:
        assumptions.append(f"No sell price for {unsold} of {len(rows)} hours: their export "
                           "isn't credited")
    return {"mode": mode, "hours": rows, "totals": totals, "round_trip": rt,
            "assumptions": assumptions}
