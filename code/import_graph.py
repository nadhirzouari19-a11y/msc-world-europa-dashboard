"""Import des CSV MSC World Europa dans Neo4j (relançable sans doublons).

Usage :
    python import_graph.py            # import / mise à jour (MERGE)
    python import_graph.py --reset    # vide d'abord les nœuds du projet, puis importe

Les types des colonnes (float, integer, boolean, liste « ; », date...) sont lus dans
data_dictionary.csv : modifier le dictionnaire suffit pour changer un type.
"""
from __future__ import annotations

import argparse
import csv
import sys
from datetime import date, datetime
from pathlib import Path

from config import DATA_DIR, NEO4J_DATABASE, NEO4J_URI, get_driver
from geometry import leg_zone_distances

LABELS = ["Ship", "Port", "Route", "Leg", "WeatherZone", "WeatherObs", "Regulation", "Source"]
warnings: list[str] = []


# --------------------------------------------------------------------------- lecture
def load_types(data_dir: Path) -> dict[tuple[str, str], str]:
    types = {}
    with open(data_dir / "data_dictionary.csv", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            types[(row["file"], row["column"])] = row["type"].strip()
    return types


def cast(value: str, typ: str, where: str):
    v = (value or "").strip()
    if v == "":
        return [] if typ.startswith("list") else None
    try:
        if typ == "float":
            return float(v)
        if typ == "integer":
            return int(float(v))
        if typ == "boolean":
            if v not in ("True", "False"):
                raise ValueError(v)
            return v == "True"
        if typ.startswith("list"):
            return [x.strip() for x in v.split(";") if x.strip()]
        if typ == "date":
            return date.fromisoformat(v)
        if typ == "datetime":
            return datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        warnings.append(f"{where} : « {v} » n'est pas un {typ} → null (texte gardé dans *_raw)")
        return ValueError
    return v


def read_csv(name: str, types: dict, data_dir: Path) -> list[dict]:
    rows = []
    with open(data_dir / name, encoding="utf-8") as f:
        for i, raw in enumerate(csv.DictReader(f), start=2):
            row = {}
            for col, val in raw.items():
                typ = types.get((name, col), "string")
                out = cast(val, typ, f"{name}:{i}:{col}")
                if out is ValueError:
                    row[col] = None
                    row[col + "_raw"] = val.strip()
                else:
                    row[col] = out
            rows.append(row)
    return rows


# --------------------------------------------------------------------------- Cypher
CONSTRAINTS = [f"CREATE CONSTRAINT {l.lower()}_id IF NOT EXISTS FOR (n:{l}) REQUIRE n.id IS UNIQUE"
               for l in LABELS] + [
    "CREATE INDEX weatherobs_ts IF NOT EXISTS FOR (o:WeatherObs) ON (o.ts)",
]

Q_SOURCES = """
UNWIND $rows AS r
MERGE (s:Source {id: r.source_id})
SET s += r
"""

Q_SHIPS = """
UNWIND $rows AS r
MERGE (s:Ship {id: r.ship_id})
SET s += r
WITH s, r
UNWIND r.source_ids AS sid
MATCH (src:Source {id: sid}) MERGE (s)-[:SOURCED_FROM]->(src)
"""

Q_PORTS = """
UNWIND $rows AS r
MERGE (p:Port {id: r.port_id})
SET p += r,
    p.location = point({latitude: r.latitude, longitude: r.longitude})
WITH p, r
UNWIND r.source_ids AS sid
MATCH (src:Source {id: sid}) MERGE (p)-[:SOURCED_FROM]->(src)
"""

Q_ZONES = """
UNWIND $rows AS r
MERGE (z:WeatherZone {id: r.zone_id})
SET z.name = r.zone_name,
    z.lon_min = r.lon_min, z.lon_max = r.lon_max, z.lat_min = r.lat_min, z.lat_max = r.lat_max,
    z.centroid = point({latitude: r.centroid_lat, longitude: r.centroid_lon})
"""

Q_WEATHER = """
UNWIND $rows AS r
MATCH (z:WeatherZone {id: r.zone_id})
MERGE (o:WeatherObs {id: r.record_id})
SET o += r.props,
    o.ts = datetime(r.date + 'T' + r.time_utc + ':00Z')
MERGE (o)-[:OBSERVED_IN]->(z)
"""

Q_LEGS = """
UNWIND $rows AS r
MATCH (o:Port {id: r.origin_port_id}), (d:Port {id: r.destination_port_id})
MERGE (l:Leg {id: r.leg_id})
SET l += r.props
MERGE (l)-[:DEPARTS_FROM]->(o)
MERGE (l)-[:ARRIVES_AT]->(d)
WITH l, r
UNWIND r.crosses_zone_ids AS zid
MATCH (z:WeatherZone {id: zid})
MERGE (l)-[c:CROSSES]->(z)
SET c.order = r.zone_order[zid],   // ordre de traversée (1 = première zone)
    c.distance_nm = r.zone_nm[zid]   // longueur de la liaison dans la zone (geometry.py)
"""

Q_ROUTE_LEGS = """
UNWIND $rows AS r
MERGE (rt:Route {id: r.route_id})
WITH rt, r
MATCH (l:Leg {id: r.leg_id})
MERGE (rt)-[h:HAS_LEG]->(l)
SET h.seq = r.itinerary_seq
"""

Q_PORT_CALLS = """
UNWIND $rows AS r
MERGE (rt:Route {id: r.route_id})
WITH rt, r
MATCH (p:Port {id: r.port_id})
MERGE (rt)-[c:CALLS_AT {seq: r.call_seq}]->(p)
SET c.arrival = r.arrival_utc, c.departure = r.departure_utc,
    c.arrival_local = r.arrival_local, c.departure_local = r.departure_local,
    c.day = r.day, c.notes = r.notes
"""

Q_ROUTE_META = """
MATCH (rt:Route {id: 'RT_WESTMED_7N_BCN'})
SET rt.name = 'Méditerranée occidentale 7 nuits au départ de Barcelone',
    rt.departure_date = date('2026-02-06'), rt.source_ids = ['S09']
WITH rt
MATCH (s:Ship {id: 'IMO9837420'})
MERGE (s)-[:SAILS]->(rt)
"""

Q_REGULATIONS = """
UNWIND $rows AS r
MERGE (g:Regulation {id: r.regulation_id})
SET g += r
WITH g, r
UNWIND r.applies_to_ids AS tid
OPTIONAL MATCH (p:Port {id: tid})
OPTIONAL MATCH (z:WeatherZone {id: tid})
OPTIONAL MATCH (s:Ship {id: tid})
FOREACH (_ IN CASE WHEN p IS NULL THEN [] ELSE [1] END | MERGE (g)-[:APPLIES_TO]->(p))
FOREACH (_ IN CASE WHEN z IS NULL THEN [] ELSE [1] END | MERGE (g)-[:APPLIES_TO]->(z))
FOREACH (_ IN CASE WHEN s IS NULL THEN [] ELSE [1] END | MERGE (s)-[:SUBJECT_TO]->(g))
"""

Q_UNMATCHED_REG_TARGETS = """
UNWIND $rows AS r
UNWIND r.applies_to_ids AS tid
WITH r.regulation_id AS reg, tid
WHERE NOT EXISTS { MATCH (n {id: tid}) WHERE n:Port OR n:WeatherZone OR n:Ship }
RETURN reg, tid
"""


# --------------------------------------------------------------------------- étapes
def run(session, query, rows=None, **params):
    return session.run(query, rows=rows, **params).consume()


def import_all(driver, data_dir: Path, reset: bool = False) -> dict:
    types = load_types(data_dir)
    with driver.session(database=NEO4J_DATABASE) as s:
        if reset:
            for label in LABELS:
                s.run(f"MATCH (n:{label}) DETACH DELETE n").consume()
        for q in CONSTRAINTS:
            s.run(q).consume()

        run(s, Q_SOURCES, read_csv("sources.csv", types, data_dir))
        run(s, Q_SHIPS, read_csv("ships.csv", types, data_dir))
        run(s, Q_PORTS, read_csv("ports.csv", types, data_dir))

        weather = read_csv("weather.csv", types, data_dir)
        zones = {r["zone_id"]: r for r in weather}
        run(s, Q_ZONES, list(zones.values()))
        zone_cols = {"zone_id", "zone_name", "lon_min", "lon_max", "lat_min", "lat_max",
                     "centroid_lat", "centroid_lon", "record_id"}
        wrows = [{"record_id": r["record_id"], "zone_id": r["zone_id"], "date": str(r["date"]),
                  "time_utc": r["time_utc"],
                  "props": {k: (str(v) if isinstance(v, date) else v) for k, v in r.items()
                            if k not in zone_cols}} for r in weather]
        for i in range(0, len(wrows), 500):
            run(s, Q_WEATHER, wrows[i:i + 500])

        routes = read_csv("routes.csv", types, data_dir)
        geo_file = data_dir / "routes_geometry.geojson"
        zone_nm = leg_zone_distances(geo_file, routes, zones) if geo_file.exists() else {}
        if not zone_nm:
            warnings.append("routes_geometry.geojson absent : CROSSES.distance_nm non renseigné")
        leg_rows = []
        for r in routes:
            props = {k: v for k, v in r.items() if k not in ("route_id", "itinerary_seq")}
            leg_rows.append({**r, "props": props,
                             "zone_order": {z: i + 1 for i, z in enumerate(r["crosses_zone_ids"])},
                             "zone_nm": zone_nm.get(r["leg_id"], {})})
        run(s, Q_LEGS, leg_rows)
        run(s, Q_ROUTE_LEGS, [r for r in routes if r["route_id"] and r["route_id"] != "CANDIDATE"])

        calls_file = data_dir / "port_calls.csv"
        if calls_file.exists():
            run(s, Q_PORT_CALLS, read_csv("port_calls.csv", types, data_dir))
        run(s, Q_ROUTE_META)

        regs = read_csv("regulations.csv", types, data_dir)
        run(s, Q_REGULATIONS, regs)
        for rec in s.run(Q_UNMATCHED_REG_TARGETS, rows=regs):
            warnings.append(f"Règle {rec['reg']} : cible {rec['tid']} introuvable dans le graphe")

        counts = {}
        for label in LABELS:
            counts[label] = s.run(f"MATCH (n:{label}) RETURN count(n) AS c").single()["c"]
        for rel in s.run("MATCH ()-[r]->() RETURN type(r) AS t, count(r) AS c ORDER BY t"):
            counts[rel["t"]] = rel["c"]
    return counts


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--reset", action="store_true", help="supprime d'abord les nœuds du projet")
    ap.add_argument("--data-dir", type=Path, default=DATA_DIR)
    args = ap.parse_args(argv)

    print(f"Connexion à {NEO4J_URI} (base {NEO4J_DATABASE})...")
    driver = get_driver()
    try:
        counts = import_all(driver, args.data_dir, reset=args.reset)
    finally:
        driver.close()
    print("Import terminé :")
    for k, v in counts.items():
        print(f"  {k:<14} {v}")
    if warnings:
        print(f"\n{len(warnings)} avertissement(s) de typage / cohérence :")
        for w in warnings:
            print("  -", w)
    return 0


if __name__ == "__main__":
    sys.exit(main())
