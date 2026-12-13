"""Tableau de bord Streamlit – aide à la navigation MSC World Europa.

Lancer :  streamlit run app.py
Données : Neo4j (via extraction.get_model_data) + optimisation OR-Tools (optimize.py).
"""
from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import pydeck as pdk
import streamlit as st

from config import DATA_DIR, NEO4J_DATABASE, NEO4J_URI, get_driver
from extraction import get_model_data
from optimize import (OBJ_LABELS, OBJECTIVES, SCENARIOS, Params, baseline, optimize_port_order,
                      pareto_front, run_scenarios)

st.set_page_config(page_title="MSC World Europa – navigation", page_icon=":material/directions_boat:",
                   layout="wide")

# ---------------------------------------------------------------- jetons de design
# Couleurs sémantiques (contraste >= 4.5:1 sur blanc pour le texte), séries distinctes pour les graphiques.
NAVY, ACCENT = "#0B4F8A", "#0E9F8A"
SERIES = ["#1F6FD1", "#E0632B", "#0E9F8A", "#C98A00", "#7A4FD6", "#D6457E", "#2E8B3E", "#5B6B7F"]
SCEN_COLOR = {name: SERIES[i] for i, name in enumerate(SCENARIOS)}
SCEN_COLOR["référence"] = "#8A94A3"
STATUS = {"FAIBLE": "#1E8E3E", "MODERE": "#D98E04", "ELEVE": "#C62828", None: "#9AA5B1"}
RISK_LABEL = {"FAIBLE": "Faible", "MODERE": "Modéré", "ELEVE": "Élevé", None: "Inconnu"}
INK, INK2, GRID, LINE = "#0F172A", "#475569", "#E6EBF1", "#C5CED9"
SEQ_BLUE = [[0, "#E3F0FD"], [0.33, "#86B9F0"], [0.66, "#2A6FC9"], [1, "#0B2E5E"]]
FONT = "Inter, 'Segoe UI', system-ui, sans-serif"

st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500&display=swap');
html, body, [class*="css"] { font-size: 16px; line-height: 1.5; }
.block-container { padding-top: 3.2rem; padding-bottom: 3rem; max-width: 1440px; }
h1, h2, h3 { letter-spacing: -0.01em; color: #0F172A; }
h2 { font-size: 1.45rem !important; font-weight: 650 !important; margin-top: .6rem; }
h3 { font-size: 1.15rem !important; font-weight: 600 !important; }
/* bandeau d'en-tête */
.hero { background: linear-gradient(120deg, #0B2540 0%, #0B4F8A 70%, #0E6F8F 100%); color: #FFFFFF;
        border-radius: 14px; padding: 22px 28px; margin-bottom: 18px; display: flex; gap: 28px;
        align-items: center; justify-content: space-between; flex-wrap: wrap; }
.hero h1 { color: #FFFFFF; font-size: 1.75rem; margin: 0; padding: 0; font-weight: 700; }
.hero p { color: #D6E4F2; margin: 4px 0 0 0; font-size: .95rem; }
.hero .kpis { display: flex; gap: 12px; flex-wrap: wrap; }
.hero .kpi { background: rgba(255,255,255,.10); border: 1px solid rgba(255,255,255,.22); border-radius: 10px;
             padding: 10px 16px; min-width: 120px; }
.hero .kpi .v { font-size: 1.35rem; font-weight: 700; color: #FFFFFF; font-variant-numeric: tabular-nums; }
.hero .kpi .l { font-size: .8rem; color: #D6E4F2; text-transform: uppercase; letter-spacing: .04em; }
/* cartes de métriques */
[data-testid="stMetric"] { background: #FFFFFF; }
[data-testid="stMetricLabel"] p { color: #475569; font-weight: 500; font-size: .875rem; white-space: normal; }
[data-testid="stMetricLabel"] > div { overflow: visible; }
[data-testid="stMetricValue"] { font-variant-numeric: tabular-nums; font-weight: 650; color: #0F172A;
                                font-size: 1.55rem; }
[data-testid="stMetricValue"] > div { overflow: visible; text-overflow: clip; white-space: nowrap; }
/* onglets */
.stTabs [data-baseweb="tab-list"] { gap: 6px; border-bottom: 1px solid #D9E0E8; }
.stTabs [data-baseweb="tab"] { min-height: 44px; padding: 0 16px; font-weight: 600; font-size: 0.95rem; }
/* légende de carte */
.legend { display: flex; flex-wrap: wrap; gap: 18px; font-size: .9rem; color: #334155; margin: 6px 0 2px; }
.legend span { display: inline-flex; align-items: center; gap: 8px; }
.sw { width: 14px; height: 14px; border-radius: 3px; display: inline-block; border: 1px solid rgba(0,0,0,.15); }
.sw.dot { border-radius: 50%; }
.sw.line { height: 4px; width: 22px; border: none; border-radius: 2px; }
/* barre latérale */
section[data-testid="stSidebar"] .stCaption p, section[data-testid="stSidebar"] small { color: #C8D6E5 !important; }
@media (prefers-reduced-motion: reduce) { * { transition: none !important; animation: none !important; } }
</style>
""", unsafe_allow_html=True)


def style(fig, height=320, dates=False, **kw):
    title = kw.pop("title", None)
    if isinstance(title, str):
        title = dict(text=title)
    if title:
        title = {"x": 0, "xanchor": "left", "font": dict(size=15, color=INK, family=FONT), **title}
    fig.update_layout(height=height, margin=dict(l=8, r=8, t=48 if title else 16, b=8), plot_bgcolor="white",
                      paper_bgcolor="white", font=dict(color=INK, size=13, family=FONT), title=title,
                      hoverlabel=dict(bgcolor="white", font_color=INK, font_family=FONT, bordercolor=LINE),
                      **kw)
    if dates:
        fig.update_xaxes(tickformat="%d/%m", hoverformat="%d/%m %H:%M")
    fig.update_xaxes(gridcolor=GRID, linecolor=LINE, tickfont_color=INK2, title_font_color=INK2, zeroline=False)
    fig.update_yaxes(gridcolor=GRID, linecolor=LINE, tickfont_color=INK2, title_font_color=INK2, zeroline=False)
    return fig


def legend(items):
    """Légende HTML : (type, couleur, libellé) avec type dans {'box', 'dot', 'line'}."""
    html = "".join(f'<span><i class="sw {k if k != "box" else ""}" style="background:{c}"></i>{t}</span>'
                   for k, c, t in items)
    st.markdown(f'<div class="legend">{html}</div>', unsafe_allow_html=True)


# ---------------------------------------------------------------- accès aux données (en cache)
SNAPSHOT = Path(__file__).resolve().parent / "snapshot" / "snapshot.json"


def _dec(d):
    if "__dt__" in d:
        return datetime.fromisoformat(d["__dt__"])
    if "__d__" in d:
        return date.fromisoformat(d["__d__"])
    return d


@st.cache_resource(show_spinner=False)
def backend():
    """Neo4j si la base répond (local ou AuraDB), sinon l'instantané exporté par export_snapshot.py
    (version en ligne sur Streamlit Community Cloud)."""
    try:
        return "neo4j", get_driver()
    except Exception:
        if SNAPSHOT.exists():
            snap = json.loads(SNAPSHOT.read_text(encoding="utf-8"), object_hook=_dec)
            model = {}
            for k, ports_ukc in snap["ports_by_ukc"].items():
                m = copy.deepcopy(snap["base"])
                for pid, v in ports_ukc.items():
                    m["ports"][pid].update(v)
                m["params"]["ukc_margin_m"] = float(k)
                model[float(k)] = m
            snap["model"] = model
            return "snapshot", snap
        raise


def driver():
    return backend()[1]


# Vide les caches quand l'instantané change (mise à jour poussée sur GitHub sans redémarrer l'app)
DATA_VERSION = hashlib.md5(SNAPSHOT.read_bytes()).hexdigest() if SNAPSHOT.exists() else ""


@st.cache_resource(show_spinner=False)
def _data_version_box():
    return {"v": None}


_box = _data_version_box()
if _box["v"] != DATA_VERSION:
    st.cache_data.clear()
    backend.clear()
    _box["v"] = DATA_VERSION


@st.cache_data(ttl=600, show_spinner="Lecture du graphe Neo4j…")
def model_data(ukc_margin: float):
    mode, src = backend()
    if mode == "snapshot":
        key = min(src["model"], key=lambda k: abs(k - ukc_margin))
        return copy.deepcopy(src["model"][key])
    return get_model_data(src, ukc_margin_m=ukc_margin)


@st.cache_data(ttl=600, show_spinner=False)
def cypher(key: str, query: str, **params) -> pd.DataFrame:
    mode, src = backend()
    if mode == "snapshot":
        return pd.DataFrame(src["queries"][key])
    with src.session(database=NEO4J_DATABASE) as s:
        return pd.DataFrame([r.data() for r in s.run(query, **params)])


@st.cache_data(show_spinner="Optimisation OR-Tools en cours…")
def optimise(params_json: str, ukc_margin: float):
    data = model_data(ukc_margin)
    p = Params(**json.loads(params_json))
    res = run_scenarios(data, p)
    res["baseline"] = baseline(data, p)
    res["pareto"] = pareto_front(data, p=p, table=res["payoff"])
    return res


@st.cache_data(show_spinner=False)
def port_order(ukc_margin: float, bonif: float):
    return optimize_port_order(model_data(ukc_margin), bonifacio_penalty_nm=bonif)


@st.cache_data
def geometry():
    return json.loads((DATA_DIR / "routes_geometry.geojson").read_text(encoding="utf-8"))


# ---------------------------------------------------------------- barre latérale
st.sidebar.markdown("### :material/tune: Réglages")
st.sidebar.caption("Les résultats se recalculent à chaque changement.")
try:
    data = None
    with st.sidebar.expander("Paramètres du modèle", expanded=True, icon=":material/sailing:"):
        flex = st.slider("Flexibilité des horaires d'escale (h)", 0.0, 2.0, 0.0, 0.5,
                         help="0 = horaires publiés. ±x h sur les départs et arrivées, escales raccourcies d'au plus x h.")
        buffer_h = st.slider("Marge d'arrivée (h)", 0.0, 2.0, 0.5, 0.25)
        weather_stat = st.radio("Météo d'une étape", ["max", "mean"], horizontal=True,
                                format_func={"max": "pire cas", "mean": "moyenne"}.get)
        pssa_mode = st.radio("Zone des cétacés (PSSA, 13 kn)", ["penalty", "hard", "off"], horizontal=True,
                             format_func={"penalty": "pénalité", "hard": "obligatoire", "off": "ignorée"}.get)
        messina_cap = st.checkbox("Limiter à 15 kn dans le détroit de Messine (hypothèse)", value=False)
        hs_safe = st.slider("Houle de sécurité Hs (m)", 3.0, 6.0, 4.0, 0.5)
        v_heavy = st.slider("Vitesse max au-delà (kn)", 12.0, 22.0, 18.0, 0.5)
        ukc = st.slider("Marge sous quille minimale (m)", 0.5, 3.0, 1.0, 0.1)
    with st.sidebar.expander("Prix et émissions", icon=":material/euro:"):
        ets = st.number_input("Quota EU ETS (€/t CO2e)", 0.0, 300.0, 75.0, 5.0)
        lng = st.number_input("LNG (€/t)", 100.0, 2000.0, 600.0, 50.0)
        slip = st.number_input("Glissement de méthane (%)", 0.0, 10.0, 3.1, 0.1) / 100
        prop_scale = st.number_input("Calibration puissance (MRV)", 0.3, 2.0, 1.0, 0.05)
    params = dict(flex_h=flex, buffer_h=buffer_h, weather_stat=weather_stat, pssa_mode=pssa_mode,
                  hs_safe_m=hs_safe, v_max_heavy_kn=v_heavy, ets_eur_t=ets, price_lng_eur_t=lng,
                  methane_slip=slip, prop_scale=prop_scale,
                  zone_speed_caps={"WZ_DETROIT_MESSINE": 15.0} if messina_cap else {})
    data = model_data(ukc)
    if backend()[0] == "neo4j":
        st.sidebar.success(f"Neo4j connecté · {NEO4J_URI}", icon=":material/check_circle:")
    else:
        st.sidebar.info("Version en ligne : données lues dans un instantané du graphe Neo4j "
                        "(export_snapshot.py).", icon=":material/cloud_done:")
    if st.sidebar.button("Relire Neo4j", icon=":material/refresh:", width="stretch",
                         help="Vide le cache et relit le graphe"):
        st.cache_data.clear()
        st.rerun()
except Exception as e:  # connexion impossible
    st.sidebar.error(f"Neo4j inaccessible : {e}", icon=":material/error:")
    st.error("Impossible de lire le graphe. Vérifier que Neo4j tourne et que `python import_graph.py` a été lancé.",
             icon=":material/error:")
    st.stop()

ship, legs, ports, calls = data["ship"], data["legs"], data["ports"], data["calls"]
try:
    res = optimise(json.dumps(params, sort_keys=True), ukc)
    opt_error = None
except RuntimeError as e:
    res, opt_error = None, str(e)

# ---------------------------------------------------------------- alertes (calculées une fois)
alerts = []
for l in legs:
    name = f"Étape {l['seq']} {l['origin']}→{l['destination']}"
    if l["risk_max"] == "ELEVE":
        alerts.append(("error", f"{name} : risque météo ÉLEVÉ (Hs max {l['hs_max']} m, vent {l['wind_max_kn']} kn). "
                                f"Vitesse plafonnée à {v_heavy} kn quand Hs ≥ {hs_safe} m."))
    elif l["risk_max"] == "MODERE":
        alerts.append(("warning", f"{name} : risque météo modéré (Hs max {l['hs_max']} m)."))
    if l["in_pssa"]:
        alerts.append(("info", f"{name} : traverse la zone protégée des cétacés (PSSA, 13 kn recommandés), "
                               f"alors que l'horaire impose au moins {l['min_speed_kn']} kn de moyenne."))
    if l["messina"]:
        alerts.append(("info", f"{name} : passe par le dispositif de séparation du trafic du détroit de Messine (VTS)."))
    if l["bonifacio"]:
        alerts.append(("warning", f"{name} : passe près des Bouches de Bonifacio."))
    if l["min_speed_kn"] and l["min_speed_kn"] > ship["service_speed_kn"]:
        alerts.append(("error", f"{name} : vitesse requise {l['min_speed_kn']} kn > vitesse de service."))
for p in ports.values():
    if p["issues"]:
        alerts.append(("error", f"Port {p['name']} : " + "; ".join(p["issues"])))
    elif p["ukc_m"] is not None and p["ukc_m"] < 2:
        alerts.append(("warning", f"Port {p['name']} : marge sous quille faible ({p['ukc_m']} m)."))
n_err = sum(a[0] == "error" for a in alerts)
n_warn = sum(a[0] == "warning" for a in alerts)
n_info = sum(a[0] == "info" for a in alerts)

# ---------------------------------------------------------------- en-tête
total_nm = sum(l["distance_nm"] for l in legs)
eco_cost = (f"{res['scenarios']['economique']['totals']['cost_eur'] / 1000:,.0f} k€".replace(",", " ")
            if res else "–")
nm_txt = f"{total_nm:,.0f}".replace(",", " ")
st.markdown(f"""
<div class="hero" role="banner">
  <div>
    <h1>{ship['name']}</h1>
    <p>Croisière « Méditerranée occidentale 7 nuits » · départ de Barcelone le 6 février 2026 · IMO {ship['imo']}</p>
  </div>
  <div class="kpis">
    <div class="kpi"><div class="l">Distance</div><div class="v">{nm_txt} NM</div></div>
    <div class="kpi"><div class="l">Escales</div><div class="v">{len(calls) - 1}</div></div>
    <div class="kpi"><div class="l">Coût optimisé</div><div class="v">{eco_cost}</div></div>
    <div class="kpi"><div class="l">Alertes critiques</div><div class="v">{n_err}</div></div>
  </div>
</div>""", unsafe_allow_html=True)

tab_ship, tab_map, tab_alert, tab_opt = st.tabs(
    [":material/directions_boat: Navire", ":material/map: Carte et escales",
     f":material/thunderstorm: Météo et alertes ({n_err + n_warn})", ":material/insights: Optimisation"])

# ================================================================= NAVIRE
with tab_ship:
    st.subheader("Caractéristiques du navire")
    st.caption("Propulsion diesel-électrique LNG/MGO")
    ship_kpis = [
        ("Longueur", f"{ship['length_overall_m']} m", None),
        ("Largeur", f"{ship['beam_m']:.0f} m", None),
        ("Tirant d'eau", f"{ship['draught_m']} m", None),
        ("Vitesse de service", f"{ship['service_speed_kn']} kn", None),
        ("Vitesse max", f"{ship['max_speed_kn']} kn", None),
        ("Propulsion", f"{ship['propulsion_power_kw'] / 1000:.0f} MW", None),
        ("Moteurs (× 16 MW)", f"{ship['main_engine_count']}", None),
        ("Puissance installée", f"{ship['total_installed_power_kw'] / 1000:.0f} MW", None),
        ("Conso. gaz (kJ/kWh)", f"{ship['bsec_gas_mode_kj_per_kwh_85pct']}", None),
        ("Carburant", f"{ship['primary_fuel']}", f"secours : {ship['secondary_fuel']}"),
        ("Branchement à quai", "Oui" if ship["shore_power_ready"] else "Non", None),
        ("Distance (NM)", nm_txt, f"{len(legs)} étapes"),
    ]
    for i in range(0, len(ship_kpis), 4):
        for col, (lab, val, hlp) in zip(st.columns(4), ship_kpis[i:i + 4]):
            col.metric(lab, val, help=hlp, border=True)

    st.caption("Caractéristiques vérifiées le 13/12/2026 : rapport d'enquête MSIU (Malte, 2025), MSC Cruises "
               "et VesselFinder. Consommation spécifique en mode gaz et fioul pilote : valeurs du catalogue "
               "Wärtsilä 46DF, utilisées comme hypothèses du modèle.")
    if ship.get("unverified_fields"):
        st.warning("**Valeurs à vérifier** : " + ", ".join(ship["unverified_fields"]))
    st.subheader("Règles applicables")
    st.caption("Navire, zones et ports de l'itinéraire")
    regs = pd.DataFrame(data["regulations"])
    st.dataframe(regs[["id", "name", "category", "scope_type", "limit_value", "unit", "model_impact",
                       "verification_status"]],
                 hide_index=True, width="stretch",
                 column_config={"id": "Règle", "name": "Nom", "category": "Catégorie", "scope_type": "Portée",
                                "limit_value": "Limite", "unit": "Unité", "model_impact": "Effet sur le modèle",
                                "verification_status": "Statut"})

# ================================================================= CARTE
with tab_map:
    st.subheader("Itinéraire, liaisons possibles et zones météo")
    show_cand = st.toggle("Afficher les 24 liaisons non utilisées", value=False)
    ref_ids = {l["leg_id"] for l in legs}
    leg_info = {l["leg_id"]: l for l in legs}
    paths = []
    for f in geometry()["features"]:
        lid = f["properties"]["leg_id"]
        if lid in ref_ids:
            li = leg_info[lid]
            paths.append({"path": f["geometry"]["coordinates"], "name": lid, "ref": True,
                          "color": [11, 79, 138], "width": 4,
                          "tip": f"Étape {li['seq']} : {li['origin']} → {li['destination']}<br>"
                                 f"{li['distance_nm']} NM · vitesse min {li['min_speed_kn']} kn<br>"
                                 f"Hs max {li['hs_max']} m · risque {li['risk_max']}"})
        elif show_cand:
            paths.append({"path": f["geometry"]["coordinates"], "name": lid, "ref": False,
                          "color": [140, 140, 140, 120], "width": 1.5,
                          "tip": f"{lid} · {f['properties']['distance_nm']} NM (non utilisée)"})

    zones_df = cypher("zones", """
        MATCH (z:WeatherZone)
        OPTIONAL MATCH (w:WeatherObs)-[:OBSERVED_IN]->(z)
        RETURN z.id AS id, z.name AS name, z.lon_min AS lon_min, z.lon_max AS lon_max,
               z.lat_min AS lat_min, z.lat_max AS lat_max, max(w.wave_hs_m) AS hs_max,
               max(w.wind_gust_kn) AS gust_max,
               CASE WHEN 'ELEVE' IN collect(w.risk_level) THEN 'ELEVE'
                    WHEN 'MODERE' IN collect(w.risk_level) THEN 'MODERE' ELSE 'FAIBLE' END AS risk""")
    zone_polys = []
    for z in zones_df.to_dict("records"):
        hexc = STATUS[z["risk"]].lstrip("#")
        rgb = [int(hexc[i:i + 2], 16) for i in (0, 2, 4)]
        zone_polys.append({"polygon": [[z["lon_min"], z["lat_min"]], [z["lon_max"], z["lat_min"]],
                                       [z["lon_max"], z["lat_max"]], [z["lon_min"], z["lat_max"]]],
                           "fill": rgb + [34], "line": rgb + [170],
                           "tip": f"<b>{z['name']}</b><br>Hs max {z['hs_max']} m · rafales {z['gust_max']} kn<br>"
                                  f"risque max sur la semaine : {RISK_LABEL[z['risk']]}"})
    port_pts = [{"lon": p["lon"], "lat": p["lat"], "name": p["name"],
                 "color": [30, 142, 62] if p["compatible"] else [198, 40, 40],
                 "tip": f"{p['name']} ({p['id']})<br>marge sous quille {p['ukc_m']} m<br>"
                        f"branchement à quai : {p['shore_power_status']}"
                        + ("<br>⚠ " + "; ".join(p["issues"]) if p["issues"] else "")}
                for p in ports.values()]
    layers = [
        pdk.Layer("PolygonLayer", zone_polys, get_polygon="polygon", get_fill_color="fill",
                  get_line_color="line", line_width_min_pixels=1, pickable=True),
        pdk.Layer("PathLayer", paths, get_path="path", get_color="color", get_width="width",
                  width_scale=1500, width_min_pixels=1, width_max_pixels=5, pickable=True, cap_rounded=True, joint_rounded=True),
        pdk.Layer("ScatterplotLayer", port_pts, get_position=["lon", "lat"], get_fill_color="color",
                  get_line_color=[255, 255, 255], line_width_min_pixels=2, stroked=True,
                  get_radius=8000, radius_min_pixels=7, radius_max_pixels=12, pickable=True),
        pdk.Layer("TextLayer", port_pts, get_position=["lon", "lat"], get_text="name", get_size=13,
                  get_color=[25, 25, 25], get_pixel_offset=[0, -18], font_weight=600),
    ]
    st.pydeck_chart(pdk.Deck(layers=layers, map_style="light",
                             initial_view_state=pdk.ViewState(latitude=40.0, longitude=8.8, zoom=4.6),
                             tooltip={"html": "{tip}", "style": {"backgroundColor": "white", "color": INK,
                                                                 "fontSize": "13px", "fontFamily": FONT,
                                                                 "border": f"1px solid {LINE}",
                                                                 "borderRadius": "8px"}}),
                    height=540)
    legend([("line", NAVY, "Itinéraire publié"),
            ("dot", STATUS["FAIBLE"], "Port compatible"), ("dot", STATUS["ELEVE"], "Port : incompatibilité signalée"),
            ("box", STATUS["FAIBLE"], "Zone météo : risque faible"),
            ("box", STATUS["MODERE"], "modéré"), ("box", STATUS["ELEVE"], "élevé")])
    st.caption("Couleur des zones = pire risque de la semaine. Zones et tracés approximatifs (voir README §4 f-g).")

    st.subheader("Escales")
    calls_df = pd.DataFrame([{
        "Escale": c["seq"], "Port": c["port_name"],
        "Arrivée (heure locale)": (c["arrival"] + timedelta(hours=1)).strftime("%a %d/%m %H:%M") if c["arrival"] else "–",
        "Départ (heure locale)": (c["departure"] + timedelta(hours=1)).strftime("%a %d/%m %H:%M") if c["departure"] else "–",
        "Marge sous quille (m)": ports[c["port_id"]]["ukc_m"],
        "Compatibilité": "Oui" if ports[c["port_id"]]["compatible"]
        else "Non : " + "; ".join(ports[c["port_id"]]["issues"]),
        "Branchement à quai": ports[c["port_id"]]["shore_power_status"]} for c in calls])
    st.dataframe(calls_df, hide_index=True, width="stretch",
                 column_config={"Marge sous quille (m)": st.column_config.ProgressColumn(
                     "Marge sous quille (m)", format="%.1f m", min_value=0, max_value=10,
                     help="Profondeur disponible moins le tirant d'eau")})

# ================================================================= MÉTÉO ET ALERTES
with tab_alert:
    st.subheader("Alertes")
    c = st.columns(3)
    c[0].metric(":material/error: Critiques", n_err, border=True)
    c[1].metric(":material/warning: Avertissements", n_warn, border=True)
    c[2].metric(":material/info: Informations", n_info, border=True)
    icons = {"error": ":material/error:", "warning": ":material/warning:", "info": ":material/info:"}
    labels = {"error": "Critique", "warning": "Avertissement", "info": "Information"}
    order = {"error": 0, "warning": 1, "info": 2}
    for kind, msg in sorted(alerts, key=lambda a: order[a[0]]):
        if kind == "info":
            continue
        getattr(st, kind)(f"**{labels[kind]}** · {msg}", icon=icons[kind])
    with st.expander(f"Informations de navigation ({n_info})", icon=":material/info:"):
        for kind, msg in alerts:
            if kind == "info":
                st.info(msg, icon=icons[kind])

    st.subheader("Météo de la semaine")
    wx = cypher("wx", """
        MATCH (w:WeatherObs)-[:OBSERVED_IN]->(z:WeatherZone)
        RETURN z.id AS zone, z.name AS name, w.ts AS ts, w.wave_hs_m AS hs, w.wind_speed_kn AS wind,
               w.wind_gust_kn AS gust, w.risk_level AS risk ORDER BY zone, ts""")
    wx["ts"] = pd.to_datetime(wx["ts"].astype(str), utc=True)
    zone_order = [z["zone_id"] for l in legs for z in l["zones"]]
    zone_order = list(dict.fromkeys(zone_order + sorted(set(wx["zone"]) - set(zone_order))))
    names = wx.drop_duplicates("zone").set_index("zone")["name"]
    piv = wx.pivot(index="zone", columns="ts", values="hs").reindex(zone_order)
    fig = go.Figure(go.Heatmap(
        z=piv.values, x=piv.columns, y=[names[z] for z in piv.index], colorscale=SEQ_BLUE, zmin=0,
        xgap=2, ygap=2, colorbar=dict(title=dict(text="Hs (m)", font=dict(color=INK2)), thickness=12,
                                      outlinewidth=0, tickfont=dict(color=INK2)),
        hovertemplate="%{y}<br>%{x|%d/%m %H:%M} UTC<br>Hs %{z:.1f} m<extra></extra>"))
    for l in legs:  # bandes des étapes en mer
        fig.add_vrect(x0=l["earliest_departure"], x1=l["latest_arrival"], line_width=0,
                      fillcolor="rgba(0,0,0,0)", annotation_text=str(l["seq"]),
                      annotation_position="top left", annotation_font_color=INK2)
    with st.container(border=True):
        st.plotly_chart(style(fig, 400, dates=True, title="Hauteur significative des vagues par zone (pas de 6 h)",
                              yaxis=dict(autorange="reversed")), width="stretch")
        st.caption("Chiffres en haut : numéro de l'étape en mer pendant cette période. "
                   "Source : Open-Meteo Marine et ERA5 (point central de chaque zone).")

    with st.container(border=True):
        zsel = st.selectbox("Détail d'une zone", zone_order, format_func=lambda z: names[z],
                            index=zone_order.index("WZ_CORSE_SARDAIGNE_W") if "WZ_CORSE_SARDAIGNE_W" in zone_order else 0)
        wz = wx[wx["zone"] == zsel]
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=wz["ts"], y=wz["wind"], name="Vent moyen", mode="lines+markers",
                                 line=dict(color=SERIES[0], width=2.5), marker=dict(size=7, symbol="circle")))
        fig.add_trace(go.Scatter(x=wz["ts"], y=wz["gust"], name="Rafales", mode="lines+markers",
                                 line=dict(color=SERIES[1], width=2.5, dash="dash"),
                                 marker=dict(size=7, symbol="diamond")))
        fig.add_hline(y=34, line_dash="dot", line_color=STATUS["ELEVE"],
                      annotation_text="34 kn : seuil risque élevé", annotation_font_color=INK2)
        st.plotly_chart(style(fig, 320, dates=True, title=f"Vent – {names[zsel]} (nœuds)", hovermode="x unified",
                              legend=dict(orientation="h", y=1.14, x=1, xanchor="right")),
                        width="stretch")

# ================================================================= OPTIMISATION
with tab_opt:
    st.subheader("Scénarios d'optimisation des vitesses")
    if opt_error:
        st.error(f"Le modèle n'a pas de solution avec ces paramètres : {opt_error}", icon=":material/error:")
        req = pd.DataFrame([{"Étape": f"{l['seq']} {l['origin']}→{l['destination']}",
                             "Vitesse moyenne requise (kn)": round(l["distance_nm"] / (l["available_h"] - buffer_h), 2),
                             "Zone des cétacés": "oui" if l["in_pssa"] else ""} for l in legs])
        st.dataframe(req, hide_index=True)
        st.info("Piste : passer la zone des cétacés en « pénalité », augmenter la flexibilité ou réduire la marge.")
        st.stop()

    scen = res["scenarios"]
    base = res["baseline"]
    eco = scen["economique"]["totals"]
    c = st.columns(4)
    c[0].metric("Coût minimal (scénario économique)", f"{eco['cost_eur'] / 1000:,.0f} k€",
                f"{(eco['cost_eur'] / base['cost_eur'] - 1) * 100:+.1f} % vs vitesse constante", delta_color="inverse",
                border=True)
    c[1].metric("CO2e", f"{eco['co2e_t']:,.0f} t",
                f"{(eco['co2e_t'] / base['co2e_t'] - 1) * 100:+.1f} %", delta_color="inverse", border=True)
    c[2].metric("LNG consommé (propulsion)", f"{eco['lng_t']:,.0f} t", border=True)
    c[3].metric("Temps en mer", f"{eco['sea_time_h']:.1f} h",
                f"{eco['sea_time_h'] - base['sea_time_h']:+.1f} h", delta_color="off", border=True)
    st.caption("Référence : vitesse constante sur chaque étape, juste suffisante pour tenir l'horaire. "
               "Consommation de propulsion seulement (la charge hôtelière n'est pas modélisée).")

    rows = [{"Scénario": "référence", **{OBJ_LABELS[o]: base[o] for o in OBJECTIVES}}]
    for name, r in scen.items():
        rows.append({"Scénario": name, **{OBJ_LABELS[o]: r["totals"][o] for o in OBJECTIVES}})
    tab = pd.DataFrame(rows)
    st.dataframe(tab.style.format({OBJ_LABELS["cost_eur"]: "{:,.0f}", OBJ_LABELS["co2e_t"]: "{:,.1f}",
                                   OBJ_LABELS["sea_time_h"]: "{:.1f}", OBJ_LABELS["comfort"]: "{:,.0f}",
                                   OBJ_LABELS["pssa_nm"]: "{:.0f}"}),
                 hide_index=True, width="stretch")
    st.caption("Poids des scénarios : " + " · ".join(
        f"**{n}** " + ", ".join(f"{OBJ_LABELS[o]} {w}" for o, w in ws.items()) for n, ws in SCENARIOS.items()))

    # petits multiples : un graphique par objectif (une seule échelle chacun), barres horizontales lisibles
    names_s = ["référence"] + list(scen)
    with st.container(border=True):
        st.markdown("**Comparaison des scénarios, objectif par objectif**")
        cols = st.columns(len(OBJECTIVES))
        for i, (col, o) in enumerate(zip(cols, OBJECTIVES)):
            vals = [base[o]] + [scen[n]["totals"][o] for n in scen]
            fig = go.Figure(go.Bar(y=names_s, x=vals, orientation="h",
                                   marker_color=[SCEN_COLOR[n] for n in names_s],
                                   hovertemplate="%{y}<br>%{x:,.1f}<extra></extra>"))
            col.plotly_chart(style(fig, 250, title=dict(text=OBJ_LABELS[o], font=dict(size=13)), showlegend=False,
                                   bargap=0.3, yaxis=dict(autorange="reversed", showticklabels=(i == 0),
                                                          showgrid=False),
                                   xaxis=dict(nticks=2, tickformat="~s", tickangle=0)), width="stretch")
        legend([("box", SCEN_COLOR[n], n) for n in names_s])

    st.subheader("Profil de vitesse")
    pick = st.multiselect("Scénarios à comparer", list(scen), default=["economique", "confort", "rapide"],
                          max_selections=4)
    fig = go.Figure()
    for name in pick:
        segs = scen[name]["segments"]
        x, y, txt, dist = [], [], [], 0.0
        for s in segs:
            x += [dist, dist + s["distance_nm"]]
            y += [s["speed_kn"]] * 2
            txt += [f"Étape {s['leg_seq']} · {s['zone_id']}<br>Hs {s['hs_m']} m"] * 2
            dist += s["distance_nm"]
        fig.add_trace(go.Scatter(x=x, y=y, name=name, mode="lines", line=dict(color=SCEN_COLOR[name], width=2),
                                 text=txt, hovertemplate="%{text}<br>%{y} kn<extra>" + name + "</extra>"))
    dist = 0.0
    for l in legs:
        dist += l["distance_nm"]
        fig.add_vline(x=dist, line_color="#c2c2c2", line_width=1)
        fig.add_annotation(x=dist - l["distance_nm"] / 2, y=1.02, yref="paper", showarrow=False,
                           text=f"{l['origin'][2:]}→{l['destination'][2:]}", font=dict(color=INK2, size=11))
    fig.add_hline(y=v_heavy, line_dash="dot", line_color=STATUS["ELEVE"],
                  annotation_text=f"plafond par Hs ≥ {hs_safe} m", annotation_font_color=INK2,
                  annotation_position="bottom right")
    st.plotly_chart(style(fig, 380, xaxis_title="Distance parcourue depuis Barcelone (NM)",
                          yaxis_title="Vitesse (kn)", legend=dict(orientation="h", y=-0.22),
                          title="Vitesse choisie sur chaque segment (étape × zone météo)"),
                    width="stretch")

    st.subheader("Horaires obtenus")
    sel = st.segmented_control("Scénario", list(scen), default=list(scen)[0]) or list(scen)[0]
    lg = pd.DataFrame([{"Étape": f"{l['seq']} {l['origin']}→{l['destination']}",
                        "Départ (UTC)": l["departure_utc"].strftime("%d/%m %H:%M"),
                        "Arrivée (UTC)": l["arrival_utc"].strftime("%d/%m %H:%M"),
                        "Avance sur l'horaire (h)": l["margin_h"], "Durée (h)": l["sail_h"],
                        "Vitesse moyenne (kn)": l["avg_speed_kn"], "Vitesses par zone (kn)": l["speeds_kn"],
                        "LNG (t)": round(l["lng_t"], 1), "Coût (€)": round(l["cost_eur"])}
                       for l in scen[sel]["legs"]])
    st.dataframe(lg, hide_index=True, width="stretch",
                 column_config={"Coût (€)": st.column_config.NumberColumn(format="%d €"),
                                "Avance sur l'horaire (h)": st.column_config.NumberColumn(format="%.2f h")})

    with st.container(border=True):
        st.markdown("**Compromis confort / coût**")
        pf = pd.DataFrame(res["pareto"])
        fig = go.Figure(go.Scatter(x=pf["comfort"], y=pf["cost_eur"] / 1000, mode="lines+markers",
                                   line=dict(color=NAVY, width=2.5), marker=dict(size=10, line=dict(color="white", width=2)),
                                   hovertemplate="Inconfort %{x:,.0f}<br>Coût %{y:,.1f} k€<extra></extra>"))
        st.plotly_chart(style(fig, 340, xaxis_title="Inconfort (moins = mieux)", yaxis_title="Coût (k€)",
                              title="Front de Pareto (epsilon-contrainte)"), width="stretch")
    with st.container(border=True):
        st.markdown("**Ordre des escales**")
        bonif = st.slider("Pénalité Bonifacio (NM équivalents)", 0, 300, 100, 25)
        po = port_order(ukc, bonif)
        st.dataframe(pd.DataFrame([{"Méthode": k, "Ordre": " → ".join(v["order"]), "Distance (NM)": v["distance_nm"],
                                    "Près de Bonifacio": v["bonifacio_legs"], "Détroit de Messine": v["messina_legs"]}
                                   for k, v in {"Publié": po["reference"], "OR-Tools Routing": po["routing"],
                                                "Énumération (120 ordres)": po["exhaustive_best"]}.items()]),
                     hide_index=True, width="stretch")
        st.caption("Tournée la plus courte qui part de Barcelone, passe une fois par chaque port et revient.")

    with st.expander("Tableau des gains (chaque objectif optimisé seul)", icon=":material/table_chart:"):
        st.dataframe(pd.DataFrame(res["payoff"]).T.rename(columns=OBJ_LABELS), width="stretch")
    st.download_button("Télécharger les résultats (JSON)",
                       json.dumps(res, default=lambda v: v.isoformat() if hasattr(v, "isoformat") else str(v),
                                  ensure_ascii=False, indent=1), "resultats_optimisation.json", "application/json",
                       icon=":material/download:", type="primary")
