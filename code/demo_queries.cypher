// =========================================================================
// Requêtes de démonstration – graphe maritime MSC World Europa
// À coller dans Neo4j Browser / Aura Query, ou à lancer avec demo_queries.py
// Paramètres (Neo4j Browser) :
//   :param ship => 'IMO9837420'
//   :param route => 'RT_WESTMED_7N_BCN'
//   :param ukc => 1.0
// =========================================================================

// === Q1 Itinéraire ordonné avec fenêtres horaires
MATCH (rt:Route {id: $route})-[h:HAS_LEG]->(l:Leg)-[:DEPARTS_FROM]->(o:Port),
      (l)-[:ARRIVES_AT]->(d:Port)
OPTIONAL MATCH (rt)-[co:CALLS_AT {seq: h.seq}]->(o)
OPTIONAL MATCH (rt)-[cd:CALLS_AT {seq: h.seq + 1}]->(d)
RETURN h.seq AS seq, o.name AS depart, d.name AS arrivee, l.distance_nm AS nm,
       co.departure_local AS depart_local, cd.arrival_local AS arrivee_locale,
       round(l.distance_nm / (duration.inSeconds(co.departure, cd.arrival).seconds / 3600.0), 2) AS vitesse_min_kn
ORDER BY seq;

// === Q2 Contraintes d'un navire sur une route (règles par étape)
MATCH (s:Ship {id: $ship})-[:SAILS]->(rt:Route {id: $route})-[h:HAS_LEG]->(l:Leg)
MATCH (l)-[:CROSSES]->(z:WeatherZone)<-[:APPLIES_TO]-(g:Regulation)
WITH h.seq AS seq, l.id AS etape, g
ORDER BY seq, g.category
RETURN seq, etape, collect(DISTINCT g.id + ' (' + g.category + ')') AS regles_zones,
       [x IN collect(DISTINCT g) WHERE x.limit_value IS NOT NULL | x.id + ' = ' + x.limit_value + ' ' + coalesce(x.unit, '')] AS limites
ORDER BY seq;

// === Q3 Règles qui s'appliquent directement au navire
MATCH (s:Ship {id: $ship})-[:SUBJECT_TO]->(g:Regulation)
RETURN g.id AS regle, g.name AS nom, g.limit_value AS limite, g.unit AS unite,
       g.model_impact AS impact_modele, g.verification_status AS statut
ORDER BY regle;

// === Q4 Ports compatibles avec le navire (profondeur, longueur, largeur)
MATCH (s:Ship {id: $ship}), (p:Port)
WITH s, p, p.berth_depth_max_m - s.draught_m AS ukc
RETURN p.id AS port, p.name AS nom, p.berth_depth_max_m AS profondeur_m, round(ukc, 2) AS marge_sous_quille_m,
       ukc >= $ukc
         AND (p.max_ship_length_m IS NULL OR s.length_overall_m <= p.max_ship_length_m)
         AND (p.max_ship_beam_m IS NULL OR s.beam_m <= p.max_ship_beam_m) AS compatible,
       p.max_ship_beam_m AS largeur_max_m, p.max_ship_length_m_raw AS longueur_max_texte,
       p.shore_power_status AS branchement_quai
ORDER BY marge_sous_quille_m;

// === Q5 Zones sensibles : règles de protection/sécurité et pire météo observée
MATCH (z:WeatherZone)
OPTIONAL MATCH (g:Regulation)-[:APPLIES_TO]->(z)
  WHERE g.category IN ['Environnement / biodiversité', 'Sécurité / local']
WITH z, collect(g.id) AS regles_sensibles
OPTIONAL MATCH (w:WeatherObs)-[:OBSERVED_IN]->(z)
WITH z, regles_sensibles, max(w.wave_hs_m) AS hs_max, max(w.wind_gust_kn) AS rafale_max_kn,
     size([x IN collect(w.risk_level) WHERE x = 'ELEVE']) AS nb_obs_risque_eleve
OPTIONAL MATCH (l:Leg)-[:CROSSES]->(z)
RETURN z.id AS zone, z.name AS nom, regles_sensibles, hs_max, rafale_max_kn,
       nb_obs_risque_eleve, count(l) AS nb_liaisons
ORDER BY nb_obs_risque_eleve DESC, hs_max DESC;

// === Q6 Météo rencontrée sur chaque étape pendant sa fenêtre horaire réelle
MATCH (rt:Route {id: $route})-[h:HAS_LEG]->(l:Leg)-[:DEPARTS_FROM]->(o:Port),
      (l)-[:ARRIVES_AT]->(d:Port),
      (rt)-[co:CALLS_AT {seq: h.seq}]->(o), (rt)-[cd:CALLS_AT {seq: h.seq + 1}]->(d)
MATCH (l)-[:CROSSES]->(z:WeatherZone)<-[:OBSERVED_IN]-(w:WeatherObs)
WHERE co.departure <= w.ts <= cd.arrival
RETURN h.seq AS seq, l.id AS etape, z.id AS zone, max(w.wave_hs_m) AS hs_max_m,
       max(w.wind_speed_kn) AS vent_max_kn, collect(DISTINCT w.risk_level) AS risques
ORDER BY seq, hs_max_m DESC;

// === Q7 Liaisons candidates qui évitent Bonifacio et le détroit de Messine
MATCH (o:Port)<-[:DEPARTS_FROM]-(l:Leg)-[:ARRIVES_AT]->(d:Port)
WHERE NOT l.near_strait_of_bonifacio AND NOT l.transits_strait_of_messina
RETURN o.id AS depart, d.id AS arrivee, l.distance_nm AS nm, l.is_reference_leg AS reference
ORDER BY depart, nm;

// === Q8 Traçabilité : sources d'un port
MATCH (p:Port {id: 'ITGOA'})-[:SOURCED_FROM]->(s:Source)
RETURN p.name AS port, s.id AS source, s.title AS titre, s.url AS url;
