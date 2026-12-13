"""Optimisation de la vitesse par étape et par zone météo (MILP OR-Tools).

Modèle
------
Chaque étape de l'itinéraire est découpée en segments (un par zone météo traversée,
longueur dans CROSSES.distance_nm). Sur chaque segment s on choisit UNE vitesse dans une
grille discrète V (variable binaire x[s,k]). Tout ce qui dépend de la vitesse (temps,
énergie, carburant, CO2e, confort) est précalculé pour chaque couple (s, k) : le modèle
reste donc linéaire, même si la puissance suit une loi cubique.

Contraintes
  - une seule vitesse par segment ;
  - temps : arrivée(j+1) = départ(j) + somme des temps de segment ;
  - fenêtres horaires : arrivée <= heure publiée + retard toléré, départ dans
    [heure publiée ± flex], durée d'escale >= durée publiée − flex ;
  - sécurité : si Hs du segment >= hs_safe_m, vitesse <= v_max_heavy_kn ;
  - option PSSA « hard » : vitesse <= pssa_speed_kn dans la zone Pelagos/PSSA.

Objectifs (somme pondérée normalisée par le tableau des gains)
  cost_eur      carburant LNG + MGO pilote + quotas ETS sur le CO2e
  co2e_t        CO2 + glissement de méthane × PRG100
  sea_time_h    temps passé en mer (moins = plus de temps à quai pour les passagers)
  comfort       inconfort = distance × max(0, Hs − hs_comfort)² × v / v_ref
  pssa_nm       milles parcourus dans la PSSA au-dessus de la vitesse recommandée

Toutes les valeurs par défaut de Params sont des HYPOTHÈSES à justifier dans le rapport.
"""
from __future__ import annotations

import csv
import itertools
import json
import time
from dataclasses import asdict, dataclass, field, replace
from datetime import timedelta
from pathlib import Path

from ortools.linear_solver import pywraplp

OBJECTIVES = ["cost_eur", "co2e_t", "sea_time_h", "comfort", "pssa_nm"]
OBJ_LABELS = {"cost_eur": "Coût (€)", "co2e_t": "CO2e (t)", "sea_time_h": "Temps en mer (h)",
              "comfort": "Inconfort", "pssa_nm": "NM rapides en PSSA"}


@dataclass
class Params:
    # grille de vitesses (nœuds)
    v_min_kn: float = 8.0
    v_step_kn: float = 0.5
    # propulsion : P(v) = P_max · (v / v_max)³ · (1 + k_wave · Hs²)
    prop_scale: float = 1.0            # facteur de calibration MRV (1 = valeurs catalogue)
    eta_electric: float = 0.92         # rendement générateurs → hélice (diesel-électrique)
    k_wave: float = 0.01               # résistance ajoutée par m² de Hs (+36 % à Hs = 6 m)
    # carburant et émissions
    lng_lhv_mj_kg: float = 49.0        # PCI du LNG
    cf_lng: float = 2.750              # t CO2 / t LNG (MRV / FuelEU)
    cf_mgo: float = 3.206              # t CO2 / t MGO
    methane_slip: float = 0.031        # part de LNG non brûlé (défaut FuelEU, moteur Otto 4T)
    gwp_ch4: float = 28.0              # PRG100 du méthane
    price_lng_eur_t: float = 600.0
    price_mgo_eur_t: float = 800.0
    ets_eur_t: float = 75.0            # prix du quota EU ETS
    ets_share: float = 1.0             # 100 % en 2026 pour un voyage intra-UE
    # météo
    weather_stat: str = "max"          # "max" (prudent) ou "mean" sur la fenêtre de l'étape
    hs_safe_m: float = 4.0             # au-delà : vitesse plafonnée (sécurité)
    v_max_heavy_kn: float = 18.0
    hs_comfort_m: float = 2.0          # au-delà : pénalité d'inconfort
    # PSSA Nord-Ouest Méditerranée (cétacés)
    pssa_speed_kn: float = 13.0
    pssa_mode: str = "penalty"         # "penalty", "hard" ou "off"
    # plafonds de vitesse par zone, ex. {"WZ_DETROIT_MESSINE": 15.0} (dispositif de séparation du trafic)
    zone_speed_caps: dict = field(default_factory=dict)
    # horaires
    late_max_h: float = 0.0            # retard toléré à l'arrivée
    buffer_h: float = 0.5              # marge de sécurité : arrivée visée avant l'heure publiée
    flex_h: float = 0.0                # décalage autorisé des heures publiées (escales)
    # poids de la somme pondérée (objectifs normalisés entre 0 et 1)
    weights: dict = field(default_factory=lambda: {"cost_eur": 1.0})
    time_limit_s: int = 30


SCENARIOS = {
    "economique": {"cost_eur": 1.0},
    "rapide": {"sea_time_h": 1.0, "cost_eur": 0.1},   # arriver tôt = plus de temps à quai
    "confort": {"comfort": 1.0, "cost_eur": 0.2},
    "environnement": {"co2e_t": 1.0, "pssa_nm": 1.0, "comfort": 0.1},
}


# --------------------------------------------------------------------------- données
def speed_grid(ship, p: Params) -> list[float]:
    vmax = ship["max_speed_kn"]
    n = int((vmax - p.v_min_kn) / p.v_step_kn + 1e-9)
    grid = [round(p.v_min_kn + i * p.v_step_kn, 2) for i in range(n + 1)]
    return grid if grid[-1] == vmax else grid + [vmax]


def build_segments(data: dict, p: Params) -> list[dict]:
    """Un segment par (étape, zone) avec une longueur > 0."""
    segs = []
    for leg in data["legs"]:
        zones = [z for z in leg["zones"] if (z.get("distance_nm") or 0) > 0.05]
        if not zones:  # pas de découpage disponible : un seul segment
            zones = [{"zone_id": None, "distance_nm": leg["distance_nm"], "hs_max": leg["hs_max"],
                      "hs_mean": leg["hs_max"], "regulation_ids": leg["regulation_ids"], "risk_max": leg["risk_max"]}]
        for z in zones:
            hs = z["hs_max"] if p.weather_stat == "max" else z["hs_mean"]
            segs.append({"leg_seq": leg["seq"], "leg_id": leg["leg_id"], "zone_id": z["zone_id"],
                         "distance_nm": z["distance_nm"], "hs_m": hs or 0.0,
                         "risk": z.get("risk_max"),
                         "pssa": "REG_NWMED_PSSA" in (z.get("regulation_ids") or [])})
    return segs


def segment_coeffs(seg, v, ship, p: Params) -> dict:
    """Valeurs des objectifs si le segment est parcouru à la vitesse v."""
    d, hs = seg["distance_nm"], seg["hs_m"]
    t = d / v
    p_max = ship["propulsion_power_kw"] * p.prop_scale
    shaft_kwh = p_max * (v / ship["max_speed_kn"]) ** 3 * (1 + p.k_wave * hs ** 2) * t
    engine_kwh = shaft_kwh / p.eta_electric
    lng_t = engine_kwh * ship["bsec_gas_mode_kj_per_kwh_85pct"] / (p.lng_lhv_mj_kg * 1e3) / 1e3
    mgo_t = engine_kwh * ship["pilot_fuel_g_per_kwh"] / 1e6
    co2e = lng_t * p.cf_lng + mgo_t * p.cf_mgo + lng_t * p.methane_slip * p.gwp_ch4
    cost = lng_t * p.price_lng_eur_t + mgo_t * p.price_mgo_eur_t + co2e * p.ets_eur_t * p.ets_share
    return {"time_h": t, "energy_kwh": engine_kwh, "lng_t": lng_t, "mgo_t": mgo_t,
            "cost_eur": cost, "co2e_t": co2e, "sea_time_h": t,
            "comfort": d * max(0.0, hs - p.hs_comfort_m) ** 2 * v / ship["service_speed_kn"],
            "pssa_nm": d if (seg["pssa"] and v > p.pssa_speed_kn + 1e-9) else 0.0}


def allowed(seg, v, p: Params) -> bool:
    if seg["hs_m"] >= p.hs_safe_m and v > p.v_max_heavy_kn + 1e-9:
        return False
    cap = p.zone_speed_caps.get(seg["zone_id"])
    if cap is not None and v > cap + 1e-9:
        return False
    if p.pssa_mode == "hard" and seg["pssa"] and v > p.pssa_speed_kn + 1e-9:
        return False
    return True


# --------------------------------------------------------------------------- modèle
def solve(data: dict, p: Params | None = None, name: str = "", norm: dict | None = None,
          bounds: dict | None = None) -> dict:
    """Résout le MILP. norm = {obj: (ideal, nadir)} ; bounds = {obj: valeur max} (epsilon-contrainte)."""
    p = p or Params()
    ship, calls, legs = data["ship"], data["calls"], data["legs"]
    grid = speed_grid(ship, p)
    segs = build_segments(data, p)
    t0 = calls[0]["departure"]
    hrs = lambda dt: (dt - t0) / timedelta(hours=1)

    solver = pywraplp.Solver.CreateSolver("SCIP") or pywraplp.Solver.CreateSolver("CBC")
    solver.SetTimeLimit(p.time_limit_s * 1000)
    inf = solver.infinity()

    x, coef = {}, {}
    for s, seg in enumerate(segs):
        for k, v in enumerate(grid):
            if allowed(seg, v, p):
                x[s, k] = solver.BoolVar(f"x_{s}_{k}")
                coef[s, k] = segment_coeffs(seg, v, ship, p)
        ks = [k for k in range(len(grid)) if (s, k) in x]
        if not ks:
            return {"name": name, "status": "INFAISABLE", "reason": f"aucune vitesse permise sur {seg}"}
        solver.Add(sum(x[s, k] for k in ks) == 1)

    # heures (depuis le départ de Barcelone) d'arrivée A[j] et de départ D[j] par escale
    A, D = {}, {}
    for c in calls:
        j = c["seq"]
        if c["arrival"] is not None:
            last = j == calls[-1]["seq"]
            A[j] = solver.NumVar(0, hrs(c["arrival"]) - p.buffer_h + p.late_max_h + (0 if last else p.flex_h), f"A{j}")
        if c["departure"] is not None:
            dep = hrs(c["departure"])
            lo = dep if j == calls[0]["seq"] else dep - p.flex_h
            D[j] = solver.NumVar(lo, dep + p.flex_h if j != calls[0]["seq"] else dep, f"D{j}")
        if c["arrival"] is not None and c["departure"] is not None:
            stay = (c["departure"] - c["arrival"]) / timedelta(hours=1)
            solver.Add(D[j] - A[j] >= stay - p.flex_h)
    for leg in legs:
        i = leg["seq"]
        sail = sum(coef[s, k]["time_h"] * x[s, k] for (s, k) in x if segs[s]["leg_seq"] == i)
        solver.Add(A[i + 1] == D[i] + sail)

    expr = {o: sum(coef[sk][o] * x[sk] for sk in x) for o in OBJECTIVES}
    for o, ub in (bounds or {}).items():
        solver.Add(expr[o] <= ub)

    obj = 0
    for o, w in p.weights.items():
        if not w:
            continue
        if norm and o in norm:
            lo, hi = norm[o]
            obj += w * (expr[o] - lo) / (hi - lo if hi - lo > 1e-9 else 1.0)
        else:
            obj += w * expr[o]
    solver.Minimize(obj)

    start = time.time()
    status = solver.Solve()
    elapsed = time.time() - start
    if status not in (pywraplp.Solver.OPTIMAL, pywraplp.Solver.FEASIBLE):
        return {"name": name, "status": "INFAISABLE", "solve_s": round(elapsed, 3)}

    # ---- lecture de la solution
    seg_out = []
    for s, seg in enumerate(segs):
        k = next(k for k in range(len(grid)) if (s, k) in x and x[s, k].solution_value() > 0.5)
        seg_out.append({**seg, "speed_kn": grid[k], **{kk: round(v, 4) for kk, v in coef[s, k].items()}})
    leg_out = []
    for leg in legs:
        i = leg["seq"]
        ss = [s for s in seg_out if s["leg_seq"] == i]
        sail = sum(s["time_h"] for s in ss)
        dep = t0 + timedelta(hours=D[i].solution_value())
        arr = t0 + timedelta(hours=A[i + 1].solution_value())
        sched_arr = calls[i]["arrival"]
        leg_out.append({
            "seq": i, "leg_id": leg["leg_id"], "origin": leg["origin"], "destination": leg["destination"],
            "distance_nm": leg["distance_nm"], "departure_utc": dep, "arrival_utc": arr,
            "scheduled_arrival_utc": sched_arr,
            "margin_h": round((sched_arr - arr) / timedelta(hours=1), 2),
            "sail_h": round(sail, 2), "avg_speed_kn": round(leg["distance_nm"] / sail, 2),
            "speeds_kn": [s["speed_kn"] for s in ss], "zones": [s["zone_id"] for s in ss],
            **{o: round(sum(s[o] for s in ss), 3) for o in OBJECTIVES + ["lng_t", "mgo_t", "energy_kwh"]}})
    totals = {o: round(sum(l[o] for l in leg_out), 3) for o in OBJECTIVES + ["lng_t", "mgo_t", "energy_kwh"]}
    return {"name": name, "status": "OPTIMAL" if status == pywraplp.Solver.OPTIMAL else "REALISABLE",
            "objective": solver.Objective().Value(), "solve_s": round(elapsed, 3),
            "n_binaries": len(x), "totals": totals, "legs": leg_out, "segments": seg_out,
            "params": asdict(p)}


# --------------------------------------------------------------------------- multi-objectif
def payoff_table(data, p: Params | None = None) -> tuple[dict, dict]:
    """Optimise chaque objectif seul → tableau des gains + (idéal, nadir) pour normaliser."""
    p = p or Params()
    table = {}
    for o in OBJECTIVES:
        # petit poids secondaire sur le coût pour départager les optimums ex aequo
        w = {o: 1.0} if o == "cost_eur" else {o: 1.0, "cost_eur": 1e-6}
        r = solve(data, replace(p, weights=w), name=f"min_{o}")
        if r["status"] == "INFAISABLE":
            raise RuntimeError(f"Modèle infaisable en minimisant {o} : vérifier les paramètres")
        table[o] = r["totals"]
    norm = {o: (min(table[a][o] for a in table), max(table[a][o] for a in table)) for o in OBJECTIVES}
    return table, norm


def run_scenarios(data, p: Params | None = None, scenarios: dict | None = None) -> dict:
    p = p or Params()
    table, norm = payoff_table(data, p)
    results = {}
    for name, w in (scenarios or SCENARIOS).items():
        results[name] = solve(data, replace(p, weights=w), name=name, norm=norm)
    return {"payoff": table, "norm": norm, "scenarios": results}


def pareto_front(data, x_obj="comfort", y_obj="cost_eur", n=8, p: Params | None = None, table=None):
    """Front de Pareto par epsilon-contrainte : min y_obj sous x_obj <= epsilon.

    epsilon va de l'optimum de x_obj à la valeur de x_obj dans la solution optimale de y_obj.
    """
    p = p or Params()
    if table is None:
        table, _ = payoff_table(data, p)
    lo, hi = table[x_obj][x_obj], table[y_obj][x_obj]
    pts = []
    for i in range(n):
        eps = lo + (hi - lo) * i / (n - 1)
        r = solve(data, replace(p, weights={y_obj: 1.0, x_obj: 1e-6}), name=f"eps_{i}",
                  bounds={x_obj: eps + 1e-6})
        if r["status"] != "INFAISABLE":
            pts.append({"epsilon": round(eps, 3), x_obj: r["totals"][x_obj], y_obj: r["totals"][y_obj],
                        **{o: r["totals"][o] for o in OBJECTIVES}})
    return pts


def baseline(data, p: Params | None = None) -> dict:
    """Plan naïf de référence : vitesse constante par étape = vitesse minimale qui tient l'horaire
    publié (avec la même marge buffer_h), arrondie à la grille. Sert à mesurer le gain de l'optimisation."""
    p = p or Params()
    ship = data["ship"]
    grid = speed_grid(ship, p)
    segs = build_segments(data, p)
    tot = {o: 0.0 for o in OBJECTIVES + ["lng_t", "mgo_t", "energy_kwh"]}
    for leg in data["legs"]:
        v_req = leg["distance_nm"] / (leg["available_h"] - p.buffer_h)
        v = next((g for g in grid if g >= v_req - 1e-9), grid[-1])
        for seg in (s for s in segs if s["leg_seq"] == leg["seq"]):
            c = segment_coeffs(seg, v, ship, p)
            for o in tot:
                tot[o] += c[o]
    return {o: round(v, 3) for o, v in tot.items()}


def calibrate_from_mrv(fuel_t: float, distance_nm: float, hours_at_sea: float, hotel_kw: float,
                       data: dict, p: Params | None = None) -> float:
    """Facteur prop_scale à partir du rapport annuel THETIS-MRV du navire.

    fuel_t, distance_nm, hours_at_sea : valeurs MRV « en mer » ; hotel_kw : charge hôtelière
    supposée (souvent 10-15 MW sur ce type de navire, à justifier).
    """
    p = p or Params()
    ship = data["ship"]
    v = distance_nm / hours_at_sea
    sfc_t_per_kwh = ship["bsec_gas_mode_kj_per_kwh_85pct"] / (p.lng_lhv_mj_kg * 1e3) / 1e3
    engine_kwh = fuel_t / sfc_t_per_kwh
    prop_kwh = engine_kwh - hotel_kw * hours_at_sea
    model_kwh = ship["propulsion_power_kw"] * (v / ship["max_speed_kn"]) ** 3 * hours_at_sea / p.eta_electric
    return prop_kwh / model_kwh


# --------------------------------------------------------------------------- ordre des escales
def optimize_port_order(data, start="ESBCN", bonifacio_penalty_nm=100.0, messina_penalty_nm=0.0,
                        time_limit_s=5) -> dict:
    """Tournée la plus courte (OR-Tools routing) passant une fois par chaque port, retour au départ.

    Pénalités en milles équivalents pour les liaisons près de Bonifacio / par le détroit de Messine.
    Comparée à l'ordre publié, puis vérifiée par énumération exhaustive (5! = 120 ordres).
    """
    from ortools.constraint_solver import pywrapcp, routing_enums_pb2

    ports = sorted({l["origin"] for l in data["leg_matrix"]})
    ports.remove(start)
    nodes = [start] + ports
    m = {(l["origin"], l["destination"]): l for l in data["leg_matrix"]}

    def cost(a, b):
        if a == b:
            return 0.0
        l = m[a, b]
        return l["distance_nm"] + bonifacio_penalty_nm * bool(l["bonifacio"]) + messina_penalty_nm * bool(l["messina"])

    mgr = pywrapcp.RoutingIndexManager(len(nodes), 1, 0)
    routing = pywrapcp.RoutingModel(mgr)
    cb = routing.RegisterTransitCallback(
        lambda i, j: int(round(cost(nodes[mgr.IndexToNode(i)], nodes[mgr.IndexToNode(j)]) * 10)))
    routing.SetArcCostEvaluatorOfAllVehicles(cb)
    prm = pywrapcp.DefaultRoutingSearchParameters()
    prm.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC
    prm.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    prm.time_limit.seconds = time_limit_s
    sol = routing.SolveWithParameters(prm)
    idx, order = routing.Start(0), []
    while not routing.IsEnd(idx):
        order.append(nodes[mgr.IndexToNode(idx)])
        idx = sol.Value(routing.NextVar(idx))
    order.append(start)

    def tour_stats(seq):
        pairs = list(zip(seq, seq[1:]))
        return {"order": seq, "distance_nm": round(sum(m[a, b]["distance_nm"] for a, b in pairs), 1),
                "cost": round(sum(cost(a, b) for a, b in pairs), 1),
                "bonifacio_legs": sum(bool(m[a, b]["bonifacio"]) for a, b in pairs),
                "messina_legs": sum(bool(m[a, b]["messina"]) for a, b in pairs)}

    ref = [c["port_id"] for c in data["calls"]]
    best_enum = min(([start, *perm, start] for perm in itertools.permutations(ports)),
                    key=lambda s: sum(cost(a, b) for a, b in zip(s, s[1:])))
    return {"routing": tour_stats(order), "reference": tour_stats(ref),
            "exhaustive_best": tour_stats(best_enum)}


# --------------------------------------------------------------------------- export / CLI
def _ser(v):
    return v.isoformat() if hasattr(v, "isoformat") else v


def save_results(res: dict, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = []
    for name, r in res["scenarios"].items():
        rows.append({"scenario": name, "status": r["status"], **r.get("totals", {})})
        if r["status"] != "INFAISABLE":
            with open(out_dir / f"plan_{name}.csv", "w", newline="", encoding="utf-8") as f:
                cols = ["leg_seq", "leg_id", "zone_id", "distance_nm", "hs_m", "speed_kn", "time_h",
                        "lng_t", "co2e_t", "cost_eur", "comfort", "pssa_nm"]
                w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
                w.writeheader()
                w.writerows(r["segments"])
    with open(out_dir / "scenarios.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    (out_dir / "results.json").write_text(json.dumps(res, default=_ser, ensure_ascii=False, indent=1),
                                          encoding="utf-8")


def main():
    import argparse

    from config import HERE, get_driver
    from extraction import get_model_data

    ap = argparse.ArgumentParser(description="Optimisation des vitesses (OR-Tools)")
    ap.add_argument("--flex", type=float, default=0.0, help="flexibilité des horaires d'escale (h)")
    ap.add_argument("--pssa", choices=["penalty", "hard", "off"], default="penalty")
    ap.add_argument("--weather", choices=["max", "mean"], default="max")
    ap.add_argument("--out", type=Path, default=HERE / "results")
    a = ap.parse_args()

    drv = get_driver()
    data = get_model_data(drv)
    drv.close()
    p = Params(flex_h=a.flex, pssa_mode=a.pssa, weather_stat=a.weather)

    try:
        res = run_scenarios(data, p)
    except RuntimeError as e:
        print(f"ERREUR : {e}")
        for leg in data["legs"]:
            v_req = leg["distance_nm"] / (leg["available_h"] - p.buffer_h)
            print(f"  étape {leg['seq']} {leg['origin']}→{leg['destination']} : vitesse moyenne requise "
                  f"{v_req:.2f} kn ; PSSA : {leg['in_pssa']}")
        print("Piste : PSSA en mode 'penalty', ou --flex > 0, ou réduire buffer_h.")
        raise SystemExit(1)
    res["baseline"] = baseline(data, p)
    res["pareto_comfort_cost"] = pareto_front(data, p=p, table=res["payoff"])
    res["port_order"] = optimize_port_order(data)
    save_results(res, a.out)

    print(f"Grille de vitesses : {len(speed_grid(data['ship'], p))} valeurs, "
          f"{res['scenarios']['economique'].get('n_binaries')} variables binaires\n")
    print("Tableau des gains (ligne = objectif optimisé seul) :")
    print(f"{'':<14}" + "".join(f"{OBJ_LABELS[o]:>20}" for o in OBJECTIVES))
    for o, tot in res["payoff"].items():
        print(f"min {o:<10}" + "".join(f"{tot[c]:>20,.1f}" for c in OBJECTIVES))
    print(f"{'référence':<14}" + "".join(f"{res['baseline'][c]:>20,.1f}" for c in OBJECTIVES))
    print("\nScénarios :")
    for name, r in res["scenarios"].items():
        if r["status"] == "INFAISABLE":
            print(f"  {name}: INFAISABLE")
            continue
        t = r["totals"]
        print(f"  {name:<13} {r['status']:<9} coût {t['cost_eur']:>10,.0f} €  CO2e {t['co2e_t']:>7.1f} t  "
              f"mer {t['sea_time_h']:>6.1f} h  inconfort {t['comfort']:>8.1f}  PSSA {t['pssa_nm']:>6.1f} NM  "
              f"({r['solve_s']} s)")
        for l in r["legs"]:
            print(f"      {l['seq']} {l['origin']}→{l['destination']}  vitesses {l['speeds_kn']}  "
                  f"arrivée {l['arrival_utc']:%d/%m %H:%M} UTC  avance {l['margin_h']} h")
    print("\nFront de Pareto inconfort / coût :")
    for pt in res["pareto_comfort_cost"]:
        print(f"  inconfort <= {pt['epsilon']:>8.1f} → coût {pt['cost_eur']:>10,.0f} €")
    po = res["port_order"]
    print("\nOrdre des escales :")
    for k in ("reference", "routing", "exhaustive_best"):
        s = po[k]
        print(f"  {k:<16} {' → '.join(s['order'])}  {s['distance_nm']} NM "
              f"(Bonifacio {s['bonifacio_legs']}, Messine {s['messina_legs']})")
    print(f"\nRésultats écrits dans {a.out}")


if __name__ == "__main__":
    main()
