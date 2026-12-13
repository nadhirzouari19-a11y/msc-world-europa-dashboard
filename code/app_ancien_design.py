"""Tableau de bord Streamlit – aide à la navigation MSC World Europa.

Lancer :  streamlit run app.py
Données : Neo4j (via extraction.get_model_data) + optimisation OR-Tools (optimize.py).
"""
from __future__ import annotations

import json
from dataclasses import replace
from datetime import timedelta

import pandas as pd
import plotly.graph_objects as go
import pydeck as pdk
import streamlit as st

from config import DATA_DIR, NEO4J_DATABASE, NEO4J_URI, get_driver
from extraction import get_model_data
from optimize import (OBJ_LABELS, OBJECTIVES, SCENARIOS, Params, baseline, optimize_port_order,
                      pareto_front, run_scenarios)

st.set_page_config(page_title="MSC World Europa – navigation", page_icon="🚢", layout="wide")

# ---------------------------------------------------------------- palette (dataviz, palette de référence)
SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
SCEN_COLOR = {name: SERIES[i] for i, name in enumerate(SCENARIOS)}
SCEN_COLOR["référence"] = "#8c8c8c"
STATUS = {"FAIBLE": "#0aac23", "MODERE": "#fbb315", "ELEVE": "#dc3c3d", None: "#c2c2c2"}
RISK_ICON = {"FAIBLE": "🟢", "MODERE": "🟠", "ELEVE": "🔴", None: "⚪"}
INK, INK2, GRID = "#191919", "#666666", "#e7e7e7"
SEQ_BLUE = [[0, "#cce3fd"], [0.33, "#6aabf1"], [0.66, "#2370cd"], [1, "#0e3d7e"]]


def style(fig, height=320, dates=False, **kw):
    fig.update_layout(height=height, margin=dict(l=10, r=10, t=40, b=10), plot_bgcolor="white",
                      paper_bgcolor="white", font=dict(color=INK, size=12),
                      hoverlabel=dict(bgcolor="white", font_color=INK), **kw)
    if dates:
        fig.update_xaxes(tickformat="%d/%m", hoverformat="%d/%m %H:%M")
    fig.update_xaxes(gridcolor=GRID, linecolor="#c2c2c2", tickfont_color=INK2, title_font_color=INK2)
    fig.update_yaxes(gridcolor=GRID, linecolor="#c2c2c2", tickfont_color=INK2, title_font_color=INK2)
    return fig


# ---------------------------------------------------------------- accès aux données (en cache)
@st.cache_resource(show_spinner=False)
def driver():
    return get_driver()


@st.cache_data(ttl=600, show_spinner="Lecture du graphe Neo4j…")
def model_data(ukc_margin: float):
    return get_model_data(driver(), ukc_margin_m=ukc_margin)


@st.cache_data(ttl=600, show_spinner=False)
def cypher(query: str, **params) -> pd.DataFrame:
    with driver().session(database=NEO4J_DATABASE) as s:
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
st.sidebar.title("🚢 MSC World Europa")
st.sidebar.caption("Croisière « Méditerranée occidentale 7 nuits », départ du 6 février 2026")
try:
    data = None
    with st.sidebar.expander("Paramètres du modèle", expanded=True):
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
    with st.sidebar.expander("Prix et émissions"):
        ets = st.number_input("Quota EU ETS (€/t CO2e)", 0.0, 300.0, 75.0, 5.0)
        lng = st.number_input("LNG (€/t)", 100.0, 2000.0, 600.0, 50.0)
        slip = st.number_input("Glissement de méthane (%)", 0.0, 10.0, 3.1, 0.1) / 100
        prop_scale = st.number_input("Calibration puissance (MRV)", 0.3, 2.0, 1.0, 0.05)
    params = dict(flex_h=flex, buffer_h=buffer_h, weather_stat=weather_stat, pssa_mode=pssa_mode,
                  hs_safe_m=hs_safe, v_max_heavy_kn=v_heavy, ets_eur_t=ets, price_lng_eur_t=lng,
                  methane_slip=slip, prop_scale=prop_scale,
                  zone_speed_caps={"WZ_DETROIT_MESSINE": 15.0} if messina_cap else {})
    data = model_data(ukc)
    st.sidebar.success(f"Neo4j connecté ({NEO4J_URI})")
    if st.sidebar.button("Vider le cache et relire Neo4j"):
        st.cache_data.clear()
        st.rerun()
except Exception as e:  # connexion impossible
    st.sidebar.error(f"Neo4j inaccessible : {e}")
    st.error("Impossible de lire le graphe. Vérifier que Neo4j tourne et que `python import_graph.py` a été lancé.")
    st.stop()

ship, legs, ports, calls = data["ship"], data["legs"], data["ports"], data["calls"]
try:
    res = optimise(json.dumps(params, sort_keys=True), ukc)
    opt_error = None
except RuntimeError as e:
    res, opt_error = None, str(e)

tab_ship, tab_map, tab_alert, tab_opt = st.tabs(
    ["Navire", "Carte et escales", "Météo et alertes", "Optimisation"])

# ================================================================= NAVIRE
with tab_ship:
    st.header(ship["name"])
    st.caption(f"IMO {ship['imo']} · propulsion diesel-électrique LNG/MGO")
    c = st.columns(6)
    c[0].metric("Longueur", f"{ship['length_overall_m']} m")
    c[1].metric("Largeur", f"{ship['beam_m']:.0f} m")
    c[2].metric("Tirant d'eau", f"{ship['draught_m']} m")
    c[3].metric("Vitesse de service", f"{ship['service_speed_kn']} kn")
    c[4].metric("Vitesse max", f"{ship['max_speed_kn']} kn")
    c[5].metric("Propulsion", f"{ship['propulsion_power_kw'] / 1000:.0f} MW")
    c = st.columns(6)
    c[0].metric("Moteurs (× 16 MW)", f"{ship['main_engine_count']}")
    c[1].metric("Puissance installée", f"{ship['total_installed_power_kw'] / 1000:.0f} MW")
    c[2].metric("Conso. gaz (kJ/kWh)", f"{ship['bsec_gas_mode_kj_per_kwh_85pct']}")
    c[3].metric("Carburant", f"{ship['primary_fuel']}", help=f"secours : {ship['secondary_fuel']}")
    c[4].metric("Branchement à quai", "oui" if ship["shore_power_ready"] else "non")
    c[5].metric("Distance (NM)", f"{sum(l['distance_nm'] for l in legs):,.0f}".replace(",", " "),
                help=f"{len(legs)} étapes")

    col1, col2 = st.columns(2)
    col1.warning("**Valeurs estimées** : " + ", ".join(ship["estimated_fields"] or []))
    col2.warning("**Valeurs à vérifier** : " + ", ".join(ship["unverified_fields"] or []))
    st.subheader("Règles applicables (navire, zones et ports de l'itinéraire)")
    regs = pd.DataFrame(data["regulations"])
    st.dataframe(regs[["id", "name", "category", "scope_type", "limit_value", "unit", "model_impact",
                       "verification_status"]],
                 hide_index=True, width="stretch",
                 column_config={"id": "Règle", "name": "Nom", "category": "Catégorie", "scope_type": "Portée",
                                "limit_value": "Limite", "unit": "Unité", "model_impact": "Effet sur le modèle",
                                "verification_status": "Statut"})

# ================================================================= CARTE
with tab_map:
    st.header("Itinéraire, liaisons possibles et zones météo")
    show_cand = st.checkbox("Afficher les 24 liaisons non utilisées", value=False)
    ref_ids = {l["leg_id"] for l in legs}
    leg_info = {l["leg_id"]: l for l in legs}
    paths = []
    for f in geometry()["features"]:
        lid = f["properties"]["leg_id"]
        if lid in ref_ids:
            li = leg_info[lid]
            paths.append({"path": f["geometry"]["coordinates"], "name": lid, "ref": True,
                          "color": [37, 125, 224], "width": 4,
                          "tip": f"Étape {li['seq']} : {li['origin']} → {li['destination']}<br>"
                                 f"{li['distance_nm']} NM · vitesse min {li['min_speed_kn']} kn<br>"
                                 f"Hs max {li['hs_max']} m · risque {li['risk_max']}"})
        elif show_cand:
            paths.append({"path": f["geometry"]["coordinates"], "name": lid, "ref": False,
                          "color": [140, 140, 140, 120], "width": 1.5,
                          "tip": f"{lid} · {f['properties']['distance_nm']} NM (non utilisée)"})

    zones_df = cypher("""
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
                           "fill": rgb + [28], "line": rgb + [160],
                           "tip": f"{z['name']}<br>Hs max {z['hs_max']} m · rafales {z['gust_max']} kn<br>"
                                  f"risque max sur la semaine : {z['risk']}"})
    port_pts = [{"lon": p["lon"], "lat": p["lat"], "name": p["name"],
                 "color": [10, 172, 35] if p["compatible"] else [220, 60, 61],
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
                                                                 "fontSize": "12px"}}),
                    height=560)
    st.caption("Trait bleu : itinéraire publié. Rectangles : zones météo (couleur = pire risque de la semaine). "
               "Points : ports (vert = compatible, rouge = incompatibilité signalée). "
               "Zones et tracés approximatifs (voir README §4 f-g).")

    st.subheader("Escales")
    calls_df = pd.DataFrame([{
        "Escale": c["seq"], "Port": c["port_name"],
        "Arrivée (heure locale)": (c["arrival"] + timedelta(hours=1)).strftime("%a %d/%m %H:%M") if c["arrival"] else "–",
        "Départ (heure locale)": (c["departure"] + timedelta(hours=1)).strftime("%a %d/%m %H:%M") if c["departure"] else "–",
        "Marge sous quille (m)": ports[c["port_id"]]["ukc_m"],
        "Compatible": "✅" if ports[c["port_id"]]["compatible"] else "⚠️ " + "; ".join(ports[c["port_id"]]["issues"]),
        "Branchement à quai": ports[c["port_id"]]["shore_power_status"]} for c in calls])
    st.dataframe(calls_df, hide_index=True, width="stretch")

# ================================================================= MÉTÉO ET ALERTES
with tab_alert:
    st.header("Alertes")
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
    order = {"error": 0, "warning": 1, "info": 2}
    for kind, msg in sorted(alerts, key=lambda a: order[a[0]]):
        getattr(st, kind)(msg)

    st.header("Météo de la semaine")
    wx = cypher("""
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
        xgap=2, ygap=2, colorbar=dict(title="Hs (m)", thickness=12),
        hovertemplate="%{y}<br>%{x|%d/%m %H:%M} UTC<br>Hs %{z:.1f} m<extra></extra>"))
    for l in legs:  # bandes des étapes en mer
        fig.add_vrect(x0=l["earliest_departure"], x1=l["latest_arrival"], line_width=0,
                      fillcolor="rgba(0,0,0,0)", annotation_text=str(l["seq"]),
                      annotation_position="top left", annotation_font_color=INK2)
    st.plotly_chart(style(fig, 380, dates=True, title="Hauteur significative des vagues par zone (6 h)",
                          yaxis=dict(autorange="reversed")), width="stretch")
    st.caption("Chiffres en haut : numéro de l'étape en mer pendant cette période. "
               "Source : Open-Meteo Marine et ERA5 (point central de chaque zone).")

    zsel = st.selectbox("Détail d'une zone", zone_order, format_func=lambda z: names[z],
                        index=zone_order.index("WZ_CORSE_SARDAIGNE_W") if "WZ_CORSE_SARDAIGNE_W" in zone_order else 0)
    wz = wx[wx["zone"] == zsel]
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=wz["ts"], y=wz["wind"], name="Vent moyen", mode="lines+markers",
                             line=dict(color=SERIES[0], width=2), marker=dict(size=8)))
    fig.add_trace(go.Scatter(x=wz["ts"], y=wz["gust"], name="Rafales", mode="lines+markers",
                             line=dict(color=SERIES[1], width=2), marker=dict(size=8)))
    fig.add_hline(y=34, line_dash="dot", line_color=STATUS["ELEVE"],
                  annotation_text="34 kn : seuil risque élevé", annotation_font_color=INK2)
    st.plotly_chart(style(fig, 300, dates=True, title=f"Vent – {names[zsel]} (nœuds)", hovermode="x unified",
                          legend=dict(orientation="h", y=1.12, x=1, xanchor="right")),
                    width="stretch")

# ================================================================= OPTIMISATION
with tab_opt:
    st.header("Scénarios d'optimisation des vitesses")
    if opt_error:
        st.error(f"Le modèle n'a pas de solution avec ces paramètres : {opt_error}")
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
                f"{(eco['cost_eur'] / base['cost_eur'] - 1) * 100:+.1f} % vs vitesse constante", delta_color="inverse")
    c[1].metric("CO2e", f"{eco['co2e_t']:,.0f} t",
                f"{(eco['co2e_t'] / base['co2e_t'] - 1) * 100:+.1f} %", delta_color="inverse")
    c[2].metric("LNG consommé (propulsion)", f"{eco['lng_t']:,.0f} t")
    c[3].metric("Temps en mer", f"{eco['sea_time_h']:.1f} h",
                f"{eco['sea_time_h'] - base['sea_time_h']:+.1f} h", delta_color="off")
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

    # petits multiples : un graphique par objectif (une seule échelle chacun)
    names_s = ["référence"] + list(scen)
    cols = st.columns(len(OBJECTIVES))
    for col, o in zip(cols, OBJECTIVES):
        vals = [base[o]] + [scen[n]["totals"][o] for n in scen]
        fig = go.Figure(go.Bar(x=names_s, y=vals, marker_color=[SCEN_COLOR[n] for n in names_s],
                               marker_line_color="white", marker_line_width=2,
                               hovertemplate="%{x}<br>%{y:,.1f}<extra></extra>"))
        col.plotly_chart(style(fig, 260, title=dict(text=OBJ_LABELS[o], font_size=13), showlegend=False,
                               bargap=0.35, xaxis=dict(tickangle=-45)), width="stretch")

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
    st.plotly_chart(style(fig, 360, xaxis_title="Distance parcourue depuis Barcelone (NM)",
                          yaxis_title="Vitesse (kn)", legend=dict(orientation="h", y=-0.25),
                          title="Vitesse choisie sur chaque segment (étape × zone météo)"),
                    width="stretch")

    st.subheader("Horaires obtenus")
    sel = st.selectbox("Scénario", list(scen), index=0)
    lg = pd.DataFrame([{"Étape": f"{l['seq']} {l['origin']}→{l['destination']}",
                        "Départ (UTC)": l["departure_utc"].strftime("%d/%m %H:%M"),
                        "Arrivée (UTC)": l["arrival_utc"].strftime("%d/%m %H:%M"),
                        "Avance sur l'horaire (h)": l["margin_h"], "Durée (h)": l["sail_h"],
                        "Vitesse moyenne (kn)": l["avg_speed_kn"], "Vitesses par zone (kn)": l["speeds_kn"],
                        "LNG (t)": round(l["lng_t"], 1), "Coût (€)": round(l["cost_eur"])}
                       for l in scen[sel]["legs"]])
    st.dataframe(lg, hide_index=True, width="stretch")

    with st.container():
        st.subheader("Compromis confort / coût")
        pf = pd.DataFrame(res["pareto"])
        fig = go.Figure(go.Scatter(x=pf["comfort"], y=pf["cost_eur"] / 1000, mode="lines+markers",
                                   line=dict(color=SERIES[0], width=2), marker=dict(size=9, line=dict(color="white", width=2)),
                                   hovertemplate="Inconfort %{x:,.0f}<br>Coût %{y:,.1f} k€<extra></extra>"))
        st.plotly_chart(style(fig, 320, xaxis_title="Inconfort (moins = mieux)", yaxis_title="Coût (k€)",
                              title="Front de Pareto (epsilon-contrainte)"), width="stretch")
    with st.container():
        st.subheader("Ordre des escales")
        bonif = st.slider("Pénalité Bonifacio (NM équivalents)", 0, 300, 100, 25)
        po = port_order(ukc, bonif)
        st.dataframe(pd.DataFrame([{"Méthode": k, "Ordre": " → ".join(v["order"]), "Distance (NM)": v["distance_nm"],
                                    "Près de Bonifacio": v["bonifacio_legs"], "Détroit de Messine": v["messina_legs"]}
                                   for k, v in {"Publié": po["reference"], "OR-Tools Routing": po["routing"],
                                                "Énumération (120 ordres)": po["exhaustive_best"]}.items()]),
                     hide_index=True, width="stretch")
        st.caption("Tournée la plus courte qui part de Barcelone, passe une fois par chaque port et revient.")

    with st.expander("Tableau des gains (chaque objectif optimisé seul)"):
        st.dataframe(pd.DataFrame(res["payoff"]).T.rename(columns=OBJ_LABELS), width="stretch")
    st.download_button("Télécharger les résultats (JSON)",
                       json.dumps(res, default=lambda v: v.isoformat() if hasattr(v, "isoformat") else str(v),
                                  ensure_ascii=False, indent=1), "resultats_optimisation.json", "application/json")
