"""Tests du modèle sans Neo4j (données fictives).  Lancer : python -m pytest test_optimize.py  (ou python test_optimize.py)"""
from dataclasses import replace
from datetime import datetime, timedelta, timezone

from optimize import Params, baseline, optimize_port_order, payoff_table, solve

T0 = datetime(2026, 2, 6, 17, tzinfo=timezone.utc)
SHIP = {"max_speed_kn": 22.7, "service_speed_kn": 21.8, "propulsion_power_kw": 50000,
        "bsec_gas_mode_kj_per_kwh_85pct": 7530, "pilot_fuel_g_per_kwh": 1.2}


def zone(zid, d, hs, pssa=False):
    return {"zone_id": zid, "distance_nm": d, "hs_max": hs, "hs_mean": hs, "risk_max": None,
            "regulation_ids": ["REG_NWMED_PSSA"] if pssa else []}


def fake_data():
    calls = [{"seq": 1, "port_id": "A", "arrival": None, "departure": T0},
             {"seq": 2, "port_id": "B", "arrival": T0 + timedelta(hours=14), "departure": T0 + timedelta(hours=24)},
             {"seq": 3, "port_id": "A", "arrival": T0 + timedelta(hours=44), "departure": None}]
    legs = [{"seq": 1, "leg_id": "L1", "origin": "A", "destination": "B", "distance_nm": 200,
             "available_h": 14, "min_speed_kn": 200 / 14, "hs_max": 1, "risk_max": None, "regulation_ids": [],
             "zones": [zone("Z1", 100, 1.0, pssa=True), zone("Z2", 100, 1.0)]},
            {"seq": 2, "leg_id": "L2", "origin": "B", "destination": "A", "distance_nm": 300,
             "available_h": 20, "min_speed_kn": 15, "hs_max": 6, "risk_max": "ELEVE", "regulation_ids": [],
             "zones": [zone("Z3", 150, 6.0), zone("Z4", 150, 0.5)]}]
    matrix = [{"origin": a, "destination": b, "distance_nm": 200, "bonifacio": False, "messina": False}
              for a, b in [("A", "B"), ("B", "A")]]
    return {"ship": SHIP, "calls": calls, "legs": legs, "leg_matrix": matrix}


def test_schedule_and_safety():
    data = fake_data()
    r = solve(data, Params())
    assert r["status"] == "OPTIMAL"
    for leg, call in zip(r["legs"], data["calls"][1:]):
        assert leg["arrival_utc"] <= call["arrival"] - timedelta(hours=0.5) + timedelta(seconds=1)
    heavy = [s for s in r["segments"] if s["hs_m"] >= 4]
    assert all(s["speed_kn"] <= 18 for s in heavy)
    # en mer forte on ralentit et on rattrape en mer calme
    l2 = [s["speed_kn"] for s in r["segments"] if s["leg_id"] == "L2"]
    assert l2[0] < l2[1]


def test_optimum_beats_baseline():
    data = fake_data()
    r = solve(data, Params())
    assert r["totals"]["cost_eur"] <= baseline(data)["cost_eur"] + 1e-6


def test_payoff_and_hard_pssa():
    data = fake_data()
    table, norm = payoff_table(data)
    assert table["sea_time_h"]["sea_time_h"] <= table["cost_eur"]["sea_time_h"]
    r = solve(data, replace(Params(), pssa_mode="hard"))
    assert all(s["speed_kn"] <= 13 for s in r["segments"] if s["pssa"])


def test_port_order():
    assert optimize_port_order(fake_data(), start="A")["routing"]["order"] == ["A", "B", "A"]


if __name__ == "__main__":
    for name, f in list(globals().items()):
        if name.startswith("test_"):
            f()
            print("OK", name)
