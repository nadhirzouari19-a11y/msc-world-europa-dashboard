"""Exporte un instantané des données lues dans Neo4j, pour faire tourner le tableau de bord en ligne
sans base Neo4j (Streamlit Community Cloud).

Lancer après import_graph.py :  python export_snapshot.py
Résultat : snapshot/snapshot.json (données du modèle pour chaque marge sous quille + requêtes météo).
"""
import json
from datetime import date, datetime
from pathlib import Path

from config import NEO4J_DATABASE, get_driver
from extraction import get_model_data

HERE = Path(__file__).resolve().parent
OUT = HERE / "snapshot" / "snapshot.json"


def _enc(v):
    """JSON avec dates balisées, relues par decode() dans app.py."""
    if isinstance(v, dict):
        return {k: _enc(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_enc(x) for x in v]
    if isinstance(v, datetime):
        return {"__dt__": v.isoformat()}
    if isinstance(v, date):
        return {"__d__": v.isoformat()}
    if isinstance(v, (str, int, float, bool)) or v is None:
        return v
    return str(v)

# Mêmes requêtes que dans app.py
ZONES_Q = """
        MATCH (z:WeatherZone)
        OPTIONAL MATCH (w:WeatherObs)-[:OBSERVED_IN]->(z)
        RETURN z.id AS id, z.name AS name, z.lon_min AS lon_min, z.lon_max AS lon_max,
               z.lat_min AS lat_min, z.lat_max AS lat_max, max(w.wave_hs_m) AS hs_max,
               max(w.wind_gust_kn) AS gust_max,
               CASE WHEN 'ELEVE' IN collect(w.risk_level) THEN 'ELEVE'
                    WHEN 'MODERE' IN collect(w.risk_level) THEN 'MODERE' ELSE 'FAIBLE' END AS risk"""
WX_Q = """
        MATCH (w:WeatherObs)-[:OBSERVED_IN]->(z:WeatherZone)
        RETURN z.id AS zone, z.name AS name, w.ts AS ts, w.wave_hs_m AS hs, w.wind_speed_kn AS wind,
               w.wind_gust_kn AS gust, w.risk_level AS risk ORDER BY zone, ts"""

UKC_VALUES = [round(0.5 + 0.1 * i, 1) for i in range(26)]  # curseur 0.5 → 3.0 par pas de 0.1


def main():
    drv = get_driver()
    model = {ukc: get_model_data(drv, ukc_margin_m=ukc) for ukc in UKC_VALUES}
    with drv.session(database=NEO4J_DATABASE) as s:
        zones = [r.data() for r in s.run(ZONES_Q)]
        wx = [r.data() for r in s.run(WX_Q)]
    for r in wx:  # types Neo4j → chaîne ISO (relue par pandas dans app.py)
        r["ts"] = str(r["ts"])
    OUT.parent.mkdir(exist_ok=True)
    # Seuls compatible / issues des ports dépendent de la marge sous quille : on garde un modèle de base
    # (marge 1.0) et, pour chaque marge, ces deux champs.
    base = model[1.0]
    by_ukc = {str(k): {pid: {"compatible": p["compatible"], "issues": p["issues"]} for pid, p in m["ports"].items()}
              for k, m in model.items()}
    wx_cols = {c: [r[c] for r in wx] for c in wx[0]}  # format colonnes, plus compact
    snap = {"base": base, "ports_by_ukc": by_ukc, "queries": {"zones": zones, "wx": wx_cols}}
    OUT.write_text(json.dumps(_enc(snap), ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"Instantané écrit : {OUT} ({OUT.stat().st_size / 1024:.0f} Ko, {len(model)} marges sous quille)")


if __name__ == "__main__":
    main()
