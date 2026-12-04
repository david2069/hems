"""hems.model: the next 48 hours modelled from now (#1039 phase 1, owner 2026-12-05). One
battery model with Smart Dispatch: the energy steps are ``dispatch.battery_step``."""
import pytest

from hems import dispatch, model

START = 1_800_000_000
BATTERY = {"capacity_kwh": 10.0, "soc_pct": 50.0, "max_charge_kw": 5.0,
           "max_discharge_kw": 5.0, "reserve_pct": 20.0}


def hours(n=48, *, solar=0.0, load=1.0, imp=0.30, exp=0.05, start=START):
    f = lambda x, i: x(i) if callable(x) else x  # noqa: E731
    return [{"start": start + i * 3600, "solar_kw": f(solar, i), "load_kw": f(load, i),
             "import_price": f(imp, i), "export_price": f(exp, i)} for i in range(n)]


def test_shape_and_sign_convention():
    r = model.run(hours(4, solar=3.0, load=1.0), BATTERY, round_trip=1.0)
    assert len(r["hours"]) == 4
    h = r["hours"][0]
    for k in ("start", "duration_s", "solar_kw", "load_kw", "battery_kw", "soc_pct",
              "grid_import_kw", "grid_export_kw", "cost", "credit", "action"):
        assert k in h, k
    assert h["battery_kw"] == pytest.approx(2.0)        # + is charge
    assert h["soc_pct"] == pytest.approx(70.0)
    assert h["grid_import_kw"] == 0 and h["grid_export_kw"] == 0
    assert "+ charge" in model.run.__doc__ and "− discharge" in model.run.__doc__


def test_self_consumption_discharges_to_the_reserve_then_imports():
    r = model.run(hours(10, load=2.0), BATTERY, round_trip=1.0)
    socs = [h["soc_pct"] for h in r["hours"]]
    assert socs[0] == pytest.approx(30.0) and socs[1] == pytest.approx(20.0)
    assert min(socs) == pytest.approx(20.0)              # never below the reserve
    assert r["hours"][0]["battery_kw"] == pytest.approx(-2.0)
    assert r["hours"][0]["grid_import_kw"] == pytest.approx(0.0)
    assert r["hours"][2]["grid_import_kw"] == pytest.approx(2.0)
    assert r["hours"][2]["cost"] == pytest.approx(0.60)


def test_power_limits_and_max_soc():
    r = model.run(hours(3, solar=9.0, load=1.0), BATTERY, round_trip=1.0)
    h = r["hours"][0]
    assert h["battery_kw"] == pytest.approx(5.0)         # the charge limit
    assert h["grid_export_kw"] == pytest.approx(3.0)
    assert h["credit"] == pytest.approx(0.15)
    assert r["hours"][1]["soc_pct"] == pytest.approx(100.0)
    assert r["hours"][1]["battery_kw"] == pytest.approx(0.0)    # full


def test_round_trip_losses():
    r = model.run(hours(1, solar=3.0, load=1.0), BATTERY, round_trip=0.81)
    # 2 kW in for an hour stores 2 × √0.81 = 1.8 kWh of 10 kWh
    assert r["hours"][0]["soc_pct"] == pytest.approx(68.0)
    assert r["round_trip"] == pytest.approx(0.81)


def test_round_trip_from_wear_then_default():
    r = model.run(hours(1), BATTERY, efficiency={"median": 0.88, "n": 12})
    assert r["round_trip"] == pytest.approx(0.88)
    assert any("measured" in a for a in r["assumptions"])
    r = model.run(hours(1), BATTERY)
    assert r["round_trip"] == pytest.approx(model.DEFAULT_ROUND_TRIP)
    assert any("until measured" in a for a in r["assumptions"])


def test_emergency_backup_holds_the_reserve_and_never_discharges():
    b = {**BATTERY, "soc_pct": 90.0, "reserve_pct": 100.0}
    r = model.run(hours(4, load=2.0), b, mode="backup", round_trip=1.0)
    assert r["hours"][0]["battery_kw"] == pytest.approx(1.0)       # back up to the reserve
    assert r["hours"][0]["soc_pct"] == pytest.approx(100.0)       # and no further
    assert r["hours"][0]["grid_import_kw"] == pytest.approx(3.0)  # the home and the charge
    assert all(h["battery_kw"] >= 0 for h in r["hours"])
    assert r["hours"][2]["grid_import_kw"] == pytest.approx(2.0)


def test_tou_windows_charge_from_grid_and_discharge():
    w = [{"start": START, "end": START + 2 * 3600, "action": "charge_grid"},
         {"start": START + 2 * 3600, "end": START + 4 * 3600, "action": "discharge_grid"},
         {"start": START + 4 * 3600, "end": START + 5 * 3600, "action": "standby"}]
    r = model.run(hours(6, load=1.0), BATTERY, mode="tou", windows=w, round_trip=1.0)
    hs = r["hours"]
    assert hs[0]["battery_kw"] == pytest.approx(5.0) and hs[0]["grid_import_kw"] == pytest.approx(6.0)
    assert hs[1]["soc_pct"] == pytest.approx(100.0)
    assert hs[2]["battery_kw"] == pytest.approx(-5.0) and hs[2]["grid_export_kw"] == pytest.approx(4.0)
    assert hs[4]["battery_kw"] == pytest.approx(0.0) and hs[4]["action"] == "standby"
    assert hs[5]["action"] == "self_consumption"                   # outside every window


def test_tou_window_boundary_inside_an_hour():
    w = [{"start": START + 1800, "end": START + 3600, "action": "charge_grid"}]
    r = model.run(hours(1, load=0.0), BATTERY, mode="tou", windows=w, round_trip=1.0)
    assert r["hours"][0]["battery_kw"] == pytest.approx(2.5)       # half the hour


def test_solar_only_actions():
    w = [{"start": START, "end": START + 3600, "action": "charge_solar"},
         {"start": START + 3600, "end": START + 7200, "action": "discharge_home"}]
    r = model.run(hours(2, solar=lambda i: 3.0 if i == 0 else 0.0, load=1.0), BATTERY,
                  mode="tou", windows=w, round_trip=1.0)
    assert r["hours"][0]["battery_kw"] == pytest.approx(2.0)
    assert r["hours"][1]["battery_kw"] == pytest.approx(-1.0)
    w2 = [{"start": START, "end": START + 3600, "action": "charge_solar"}]
    r = model.run(hours(1, solar=0.0, load=1.0), BATTERY, mode="tou", windows=w2, round_trip=1.0)
    assert r["hours"][0]["battery_kw"] == pytest.approx(0.0)       # no discharge
    w3 = [{"start": START, "end": START + 3600, "action": "discharge_home"}]
    r = model.run(hours(1, solar=3.0, load=1.0), BATTERY, mode="tou", windows=w3, round_trip=1.0)
    assert r["hours"][0]["battery_kw"] == pytest.approx(0.0)       # solar surplus exports
    assert r["hours"][0]["grid_export_kw"] == pytest.approx(2.0)


def test_follows_a_smart_dispatch_plan_then_self_consumption():
    plan = {"steps": [{"start": START + i * 1800, "duration_s": 1800, "battery_kw": 4.0}
                      for i in range(2)]}
    r = model.run(hours(3, load=1.0), BATTERY, mode="plan", plan=plan, round_trip=1.0)
    assert r["hours"][0]["battery_kw"] == pytest.approx(4.0)
    assert r["hours"][0]["action"] == "plan"
    assert r["hours"][1]["battery_kw"] == pytest.approx(-1.0)      # past the plan
    assert any("plan" in a.lower() and "self-consumption" in a.lower() for a in r["assumptions"])


def test_the_plan_is_clipped_by_the_limits():
    plan = [{"start": START, "duration_s": 3600, "battery_kw": -9.0}]
    r = model.run(hours(1, load=0.0), BATTERY, mode="plan", plan=plan, round_trip=1.0)
    assert r["hours"][0]["battery_kw"] == pytest.approx(-3.0)      # 50 % → 20 % of 10 kWh


def test_missing_inputs_are_counted_and_unpriced_hours_cost_nothing():
    hs = hours(3, load=1.0)
    hs[0]["solar_kw"] = None
    hs[1]["load_kw"] = None
    hs[2]["import_price"] = None
    r = model.run(hs, {**BATTERY, "reserve_pct": 50.0}, round_trip=1.0)
    assert r["hours"][2]["cost"] is None
    text = " ".join(r["assumptions"])
    assert "solar" in text and "load" in text and "price" in text
    assert r["totals"]["unpriced_hours"] == 1


def test_totals():
    r = model.run(hours(24, solar=lambda i: 4.0 if 8 <= i < 16 else 0.0, load=1.0), BATTERY,
                  round_trip=1.0)
    t = r["totals"]
    assert t["solar_kwh"] == pytest.approx(32.0)
    assert t["load_kwh"] == pytest.approx(24.0)
    assert t["solar_kwh"] + t["import_kwh"] + t["discharge_kwh"] == pytest.approx(
        t["load_kwh"] + t["export_kwh"] + t["charge_kwh"])
    assert t["net_cost"] == pytest.approx(t["cost"] - t["credit"])
    assert t["start_soc_pct"] == 50.0 and t["end_soc_pct"] == r["hours"][-1]["soc_pct"]
    assert t["hours"] == 24


def test_weather_passes_through():
    hs = hours(1)
    hs[0].update(temp_c=31.0, cloud_pct=40)
    h = model.run(hs, BATTERY)["hours"][0]
    assert h["temp_c"] == 31.0 and h["cloud_pct"] == 40


def test_bad_inputs():
    with pytest.raises(ValueError):
        model.run(hours(1), BATTERY, mode="nope")
    with pytest.raises(ValueError):
        model.run(hours(1), {**BATTERY, "capacity_kwh": 0})
    with pytest.raises(ValueError):
        model.run(hours(1), BATTERY, mode="tou",
                  windows=[{"start": START, "end": START + 60, "action": "x"}])


def test_dispatch_uses_the_same_battery_step():
    """Smart Dispatch's self-consumption and the model are one battery model."""
    e = dispatch.battery_step(5.0, 3.0, 1.0, capacity_kwh=10.0, min_soc_pct=20.0,
                              max_soc_pct=100.0, max_charge_kw=5.0, max_discharge_kw=5.0,
                              eta=1.0)
    assert e == pytest.approx(3.0)
    assert dispatch.battery_step(2.5, -5.0, 1.0, capacity_kwh=10.0, min_soc_pct=20.0,
                                 max_soc_pct=100.0, max_charge_kw=5.0, max_discharge_kw=5.0,
                                 eta=1.0) == pytest.approx(-0.5)
    steps = [{"start": START + i * 1800, "duration_s": 1800, "import": 0.3, "export": 0.05,
              "solar_kw": 3.0 if i < 4 else 0.0, "load_kw": 1.0} for i in range(8)]
    plan = dispatch.plan_24h(steps, {"capacity_kwh": 10.0, "soc_pct": 50.0,
                                     "max_charge_kw": 5.0, "max_discharge_kw": 5.0,
                                     "round_trip": 1.0},
                             {"objective": "self_consumption", "min_soc_pct": 20.0})
    hs = [{"start": START + i * 3600, "solar_kw": 3.0 if i < 2 else 0.0, "load_kw": 1.0,
           "import_price": 0.3, "export_price": 0.05} for i in range(4)]
    r = model.run(hs, {**BATTERY, "reserve_pct": 20.0}, round_trip=1.0)
    assert r["hours"][-1]["soc_pct"] == pytest.approx(plan["baseline"]["end_soc_pct"])
