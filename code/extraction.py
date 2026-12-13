"""Extraction des paramètres du modèle d'optimisation depuis Neo4j.

Une seule fonction publique principale : get_model_data(). L'optimiseur OR-Tools et le
tableau de bord Streamlit l'appellent tous les deux, ce qui garantit des chiffres identiques.

    from config import get_driver
    from extraction import get_model_data
    data = get_model_data(get_driver())
"""
from __future__ import annotations

from datetime import timedelta

from config import NEO4J_DATABASE

RISK_RANK = {"FAIBLE": 0, "MODERE": 1, "ELEVE": 2}
RISK_NAME = {v: k for k, v in RISK_RANK.items()}


def _native(v):
    """Convertit les types temporels Neo4j en types Python."""
    if hasattr(v, "to_native"):
        return v.to_native()
    if isinstance(v, list):
        return [_native(x) for x in v]
    if isinstance(v, dict):
        return {k: _native(x) for k, x in v.items()}
    return v


Q_SHIP = """
MATCH (s:Ship {id: $ship_id})
OPTIONAL MATCH (s)-[:SUBJECT_TO]->(g:Regulation)
RETURN s {.id, .name, .imo, .draught_m, .beam_m, .length_overall_m, .air_draft_m,
          .service_speed_kn, .max_speed_kn, .propulsion_power_kw, .total_installed_power_kw,
          .main_engine_count, .main_engine_power_kw_each, .bsec_gas_mode_kj_per_kwh_85pct,
          .pilot_fuel_g_per_kwh, .primary_fuel, .secondary_fuel, .shore_power_ready,
          .estimated_fields, .unverified_fields} AS ship,
       collect(g {.id, .name, .parameter, .limit_value, .unit, .model_impact,
                  .verification_status}) AS regs
"""

Q_CALLS = """
MATCH (:Route {id: $route_id})-[c:CALLS_AT]->(p:Port)
RETURN c.seq AS seq, p.id AS port_id, p.name AS port_name,
       c.arrival AS arrival, c.departure AS departure
ORDER BY seq
"""

Q_PORTS = """
MATCH (p:Port)
OPTIONAL MATCH (g:Regulation)-[:APPLIES_TO]->(p)
RETURN p {.id, .name, .country, .berth_depth_min_m, .berth_depth_max_m, .max_draught_allowed_m,
          .max_ship_length_m, .max_ship_length_m_raw, .max_ship_beam_m, .max_ship_beam_m_raw,
          .shore_power_status, .in_med_soxeca, .notes, .data_status,
          lat: p.location.latitude, lon: p.location.longitude} AS port,
       collect(g.id) AS regulation_ids
ORDER BY port.id
"""

# Toutes les liaisons (30) : matrice pour le choix de l'ordre des escales.
Q_ALL_LEGS = """
MATCH (o:Port)<-[:DEPARTS_FROM]-(l:Leg)-[:ARRIVES_AT]->(d:Port)
OPTIONAL MATCH (l)-[c:CROSSES]->(z:WeatherZone)
WITH l, o, d, z, c ORDER BY c.order
RETURN l.id AS leg_id, o.id AS origin, d.id AS destination, l.distance_nm AS distance_nm,
       l.transits_strait_of_messina AS messina, l.near_strait_of_bonifacio AS bonifacio,
       l.is_reference_leg AS is_reference, collect(z.id) AS zones
"""

# Étapes ordonnées d'un itinéraire + fenêtres horaires + météo agrégée sur la fenêtre.
Q_ROUTE_LEGS = """
MATCH (rt:Route {id: $route_id})-[h:HAS_LEG]->(l:Leg),
      (l)-[:DEPARTS_FROM]->(o:Port), (l)-[:ARRIVES_AT]->(d:Port)
OPTIONAL MATCH (rt)-[co:CALLS_AT {seq: h.seq}]->(o)
OPTIONAL MATCH (rt)-[cd:CALLS_AT {seq: h.seq + 1}]->(d)
WITH l, h, o, d, co.departure AS dep, cd.arrival AS arr
OPTIONAL MATCH (l)-[c:CROSSES]->(z:WeatherZone)
OPTIONAL MATCH (z)<-[:OBSERVED_IN]-(w:WeatherObs)
  WHERE dep IS NOT NULL AND arr IS NOT NULL
    AND w.ts >= dep - duration({hours: $pad_h}) AND w.ts <= arr + duration({hours: $pad_h})
WITH l, h, o, d, dep, arr, z, c,
     max(w.wave_hs_m) AS hs_max, avg(w.wave_hs_m) AS hs_mean, max(w.swell_hs_m) AS swell_max,
     max(w.wind_speed_kn) AS wind_max, max(w.wind_gust_kn) AS gust_max,
     max(w.current_speed_kn) AS current_max, max(w.sea_state_douglas) AS douglas_max,
     collect(DISTINCT w.risk_level) AS risks, count(w) AS n_obs
OPTIONAL MATCH (g:Regulation)-[:APPLIES_TO]->(z)
WITH l, h, o, d, dep, arr, z, c, hs_max, hs_mean, swell_max, wind_max, gust_max, current_max,
     douglas_max, risks, n_obs, collect(g.id) AS zone_regs
ORDER BY c.order
WITH l, h, o, d, dep, arr,
     collect(CASE WHEN z IS NULL THEN NULL ELSE {zone_id: z.id, zone_name: z.name, order: c.order,
       distance_nm: c.distance_nm,
       hs_max: hs_max, hs_mean: hs_mean, swell_max: swell_max, wind_max_kn: wind_max,
       gust_max_kn: gust_max, current_max_kn: current_max, douglas_max: douglas_max,
       risks: risks, n_obs: n_obs, regulation_ids: zone_regs} END) AS zones
RETURN h.seq AS seq, l.id AS leg_id, o.id AS origin, d.id AS destination,
       l.distance_nm AS distance_nm, l.transits_strait_of_messina AS messina,
       l.near_strait_of_bonifacio AS bonifacio, l.in_med_soxeca AS in_seca,
       dep AS earliest_departure, arr AS latest_arrival, zones
ORDER BY seq
"""

Q_ROUTE_REGULATIONS = """
MATCH (s:Ship {id: $ship_id})-[:SAILS]->(rt:Route {id: $route_id})
WITH [(s)-[:SUBJECT_TO]->(g:Regulation) | g]
   + COLLECT { MATCH (rt)-[:HAS_LEG]->(:Leg)-[:CROSSES]->(:WeatherZone)<-[:APPLIES_TO]-(g:Regulation)
               RETURN g }
   + COLLECT { MATCH (rt)-[:CALLS_AT]->(:Port)<-[:APPLIES_TO]-(g:Regulation) RETURN g } AS all_regs
UNWIND all_regs AS g
WITH DISTINCT g
RETURN g {.id, .name, .category, .scope_type, .parameter, .limit_value, .unit, .model_impact,
          .verification_status} AS reg
ORDER BY reg.category, reg.id
"""


def _worst_risk(risks):
    ranks = [RISK_RANK[r] for r in risks if r in RISK_RANK]
    return RISK_NAME[max(ranks)] if ranks else None


def get_model_data(driver, route_id: str = "RT_WESTMED_7N_BCN", ship_id: str = "IMO9837420",
                   ukc_margin_m: float = 1.0, weather_pad_h: int = 3) -> dict:
    """Renvoie tous les paramètres du modèle d'optimisation, prêts pour OR-Tools.

    Clés du dictionnaire renvoyé :
      ship        : caractéristiques du navire (tirant d'eau, vitesses, puissance, BSEC...)
      calls       : escales ordonnées avec heures d'arrivée / départ (UTC, datetime Python)
      legs        : étapes ordonnées ; pour chacune distance, fenêtre [départ au plus tôt,
                    arrivée au plus tard], heures disponibles, vitesse minimale requise,
                    zones traversées avec météo agrégée sur la fenêtre (±weather_pad_h)
      ports       : compatibilité navire/port (profondeur, marge sous quille, longueur, largeur)
      leg_matrix  : les 30 liaisons orientées (pour optimiser l'ordre des escales)
      regulations : règles qui s'appliquent au navire, aux zones et aux ports de l'itinéraire
    """
    with driver.session(database=NEO4J_DATABASE) as s:
        rec = s.run(Q_SHIP, ship_id=ship_id).single()
        if rec is None:
            raise ValueError(f"Navire {ship_id} absent du graphe (lancer import_graph.py)")
        ship = _native(rec["ship"])
        calls = [_native(r.data()) for r in s.run(Q_CALLS, route_id=route_id)]
        ports_raw = [_native(r.data()) for r in s.run(Q_PORTS)]
        legs = [_native(r.data()) for r in s.run(Q_ROUTE_LEGS, route_id=route_id, pad_h=weather_pad_h)]
        leg_matrix = [_native(r.data()) for r in s.run(Q_ALL_LEGS)]
        regs = [_native(r["reg"]) for r in s.run(Q_ROUTE_REGULATIONS, route_id=route_id, ship_id=ship_id)]

    if not legs:
        raise ValueError(f"Itinéraire {route_id} sans étapes (relation HAS_LEG manquante)")

    draught, beam, loa = ship.get("draught_m"), ship.get("beam_m"), ship.get("length_overall_m")
    ports = {}
    for row in ports_raw:
        p = row["port"]
        depth = p.get("berth_depth_max_m")
        ukc = None if depth is None or draught is None else round(depth - draught, 2)
        issues = []
        if ukc is None:
            issues.append("profondeur inconnue")
        elif ukc < ukc_margin_m:
            issues.append(f"marge sous quille {ukc} m < {ukc_margin_m} m")
        if p.get("max_ship_length_m") is not None and loa and loa > p["max_ship_length_m"]:
            issues.append(f"longueur {loa} m > {p['max_ship_length_m']} m")
        if p.get("max_ship_beam_m") is not None and beam and beam > p["max_ship_beam_m"]:
            issues.append(f"largeur {beam} m > {p['max_ship_beam_m']} m (donnée à vérifier)")
        p.update(ukc_m=ukc, compatible=not issues, issues=issues,
                 regulation_ids=row["regulation_ids"])
        ports[p["id"]] = p

    for leg in legs:
        dep, arr = leg["earliest_departure"], leg["latest_arrival"]
        hours = (arr - dep) / timedelta(hours=1) if dep and arr else None
        leg["available_h"] = round(hours, 2) if hours else None
        leg["min_speed_kn"] = round(leg["distance_nm"] / hours, 2) if hours else None
        leg["feasible_at_max_speed"] = (leg["min_speed_kn"] is None
                                        or leg["min_speed_kn"] <= (ship.get("max_speed_kn") or 99))
        zones = [z for z in leg["zones"] if z]
        leg["zones"] = zones
        for z in zones:
            z["risk_max"] = _worst_risk(z.pop("risks"))
        hs = [z["hs_max"] for z in zones if z["hs_max"] is not None]
        wind = [z["wind_max_kn"] for z in zones if z["wind_max_kn"] is not None]
        leg["hs_max"] = max(hs) if hs else None
        leg["wind_max_kn"] = max(wind) if wind else None
        leg["risk_max"] = _worst_risk([z["risk_max"] for z in zones if z["risk_max"]])
        leg["in_pssa"] = any("REG_NWMED_PSSA" in z["regulation_ids"] for z in zones)
        leg["regulation_ids"] = sorted({g for z in zones for g in z["regulation_ids"]})

    return {"route_id": route_id, "ship": ship, "calls": calls, "legs": legs, "ports": ports,
            "leg_matrix": leg_matrix, "regulations": regs,
            "params": {"ukc_margin_m": ukc_margin_m, "weather_pad_h": weather_pad_h}}


def get_weather_series(driver, zone_id: str, start=None, end=None) -> list[dict]:
    """Série temporelle météo d'une zone (pour les graphiques Streamlit)."""
    q = """
    MATCH (w:WeatherObs)-[:OBSERVED_IN]->(:WeatherZone {id: $zone_id})
    WHERE ($start IS NULL OR w.ts >= $start) AND ($end IS NULL OR w.ts <= $end)
    RETURN w.ts AS ts, w.wave_hs_m AS hs, w.swell_hs_m AS swell, w.wind_speed_kn AS wind_kn,
           w.wind_gust_kn AS gust_kn, w.current_speed_kn AS current_kn, w.risk_level AS risk
    ORDER BY ts
    """
    with driver.session(database=NEO4J_DATABASE) as s:
        return [_native(r.data()) for r in s.run(q, zone_id=zone_id, start=start, end=end)]


if __name__ == "__main__":
    from config import get_driver

    drv = get_driver()
    d = get_model_data(drv)
    drv.close()
    sh = d["ship"]
    print(f"{sh['name']} – tirant d'eau {sh['draught_m']} m, vitesse service {sh['service_speed_kn']} kn,"
          f" max {sh['max_speed_kn']} kn\n")
    print(f"{'#':>2} {'étape':<18} {'NM':>6} {'h dispo':>7} {'v min':>6} {'Hs max':>6} {'vent':>5} risque  PSSA")
    for l in d["legs"]:
        print(f"{l['seq']:>2} {l['origin']}→{l['destination']:<11} {l['distance_nm']:>6.1f} "
              f"{l['available_h']:>7} {l['min_speed_kn']:>6} {l['hs_max'] or '-':>6} "
              f"{l['wind_max_kn'] or '-':>5} {l['risk_max'] or '-':<7} {'oui' if l['in_pssa'] else ''}")
    print("\nPorts :")
    for p in d["ports"].values():
        print(f"  {p['id']}  marge sous quille {p['ukc_m']} m  "
              f"{'OK' if p['compatible'] else 'ATTENTION : ' + '; '.join(p['issues'])}")
    print(f"\n{len(d['regulations'])} règles applicables, {len(d['leg_matrix'])} liaisons dans la matrice.")
