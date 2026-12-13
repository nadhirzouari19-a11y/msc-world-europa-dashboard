"""Longueur de chaque liaison dans chaque zone météo (à partir de routes_geometry.geojson).

Le tracé searoute est échantillonné tous les ~0,5 NM ; chaque point est affecté à une des
zones traversées par la liaison (crosses_zone_ids) :
  - zone dont la boîte contient le point (si plusieurs : la plus petite boîte) ;
  - sinon la zone traversée dont le centre est le plus proche.
Les longueurs sont ensuite remises à l'échelle pour que leur somme = distance_nm du CSV.
Résultat stocké dans le graphe : (Leg)-[:CROSSES {distance_nm}]->(WeatherZone).
"""
from __future__ import annotations

import json
import math
from pathlib import Path

R_NM = 3440.065  # rayon terrestre moyen en milles nautiques


def haversine_nm(lon1, lat1, lon2, lat2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R_NM * math.asin(math.sqrt(a))


def _zone_of(lon, lat, zones):
    inside = [z for z in zones
              if z["lon_min"] <= lon <= z["lon_max"] and z["lat_min"] <= lat <= z["lat_max"]]
    if inside:
        return min(inside, key=lambda z: (z["lon_max"] - z["lon_min"]) * (z["lat_max"] - z["lat_min"]))["zone_id"]
    return min(zones, key=lambda z: haversine_nm(lon, lat, z["centroid_lon"], z["centroid_lat"]))["zone_id"]


def leg_zone_distances(geojson_path: Path, legs: list[dict], zones: dict[str, dict],
                       step_nm: float = 0.5) -> dict[str, dict[str, float]]:
    """{leg_id: {zone_id: distance_nm}} ; legs = lignes de routes.csv, zones = {zone_id: ligne météo}."""
    geo = json.loads(Path(geojson_path).read_text(encoding="utf-8"))
    coords = {f["properties"]["leg_id"]: f["geometry"]["coordinates"] for f in geo["features"]}
    out = {}
    for leg in legs:
        crossed = [zones[z] for z in leg["crosses_zone_ids"] if z in zones]
        line = coords.get(leg["leg_id"])
        if not crossed or not line:
            continue
        acc = {z["zone_id"]: 0.0 for z in crossed}
        for (lon1, lat1), (lon2, lat2) in zip(line, line[1:]):
            seg = haversine_nm(lon1, lat1, lon2, lat2)
            n = max(1, math.ceil(seg / step_nm))
            for k in range(n):
                f = (k + 0.5) / n
                zid = _zone_of(lon1 + f * (lon2 - lon1), lat1 + f * (lat2 - lat1), crossed)
                acc[zid] += seg / n
        total = sum(acc.values())
        scale = leg["distance_nm"] / total if total else 0
        out[leg["leg_id"]] = {z: round(d * scale, 2) for z, d in acc.items()}
    return out
