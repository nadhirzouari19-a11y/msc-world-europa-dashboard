JEU DE DONNÉES – MSC WORLD EUROPA (projet RO : aide à la navigation multi-objectif)
Version du 10/12/2026. Encodage UTF-8, séparateur virgule, listes internes séparées par « ; ».

1. CONTENU
- ships.csv              : 1 navire (MSC World Europa, IMO 9837420), 47 colonnes.
- ports.csv              : 6 ports de l'itinéraire réel « 7 nuits Méditerranée occidentale »
                           (Barcelone ESBCN, Marseille FRMRS, Gênes ITGOA, Civitavecchia ITCVV,
                           Messine ITMSN, La Valette MTMLA).
- routes.csv             : 30 liaisons orientées (toutes les paires des 6 ports), dont 6 liaisons
                           réellement opérées (route_id = RT_WESTMED_7N_BCN, itinerary_seq 1..6).
- routes_geometry.geojson: tracés des 30 liaisons (pour la carte du tableau de bord Streamlit).
- weather.csv            : DONNÉES MÉTÉO RÉELLES, 9 zones × 8 jours (6-13 févr. 2026) × 4 heures
                           (00, 06, 12, 18 UTC) = 288 lignes : vagues, houle, vent, rafales, courant.
- weather_template.csv   : même structure vide, pour ajouter d'autres dates ou Copernicus/ERA5 bruts.
- regulations.csv        : 20 règles (MARPOL VI, Med SECA, UE ETS/FuelEU/MRV, SOLAS, PSSA, règles locales).
- sources.csv            : 44 sources avec URL et date de consultation.
- data_dictionary.csv    : description, unité et correspondance Neo4j de chaque colonne.

2. ITINÉRAIRE DE RÉFÉRENCE (source S09, départ du 6 février 2026)
Barcelone (dép. 18:00) → Marseille (08:00-18:00) → Gênes (08:00-18:00) → Civitavecchia (07:00-18:00)
→ Messine (12:00-20:00) → La Valette (09:00-17:00) → jour en mer → Barcelone (08:00).
Attention : en 2026-2027 le navire est aussi positionné au Moyen-Orient et aux Caraïbes (S02) ;
l'itinéraire Méditerranée sert de cas d'étude.

3. CODES DE STATUT (à afficher dans le rapport)
- VERIFIE      : valeur trouvée dans une source primaire ou recoupée.
- ESTIME       : valeur calculée (distances searoute, puissance moteur déduite du catalogue, durées).
- APPROX       : coordonnées placées à la main sur le terminal croisière (±1 km) ; à contrôler.
- A_VERIFIER   : source secondaire, ancienne ou contradictoire.
- A_REMPLIR    : champ volontairement vide (météo).
Les colonnes ships.estimated_fields / unverified_fields listent les champs fragiles du navire.

4. PRÉCAUTIONS IMPORTANTES
a) Divergences de sources sur le navire : passagers 6 762 (Wikipedia) vs 6 774 (Ship Technology) ;
   équipage 2 138 vs 2 126 ; vitesse de service 21,8 kn vs 22,7 kn (max). Les deux sont citées.
b) Puissance : 5 × Wärtsilä 14V46DF. 16 030 kW/moteur = valeur catalogue (1 145 kW/cyl.), non
   confirmée pour ce navire. Propulsion : 2 moteurs GE de 25 MW (source fournisseur).
c) Gênes : profondeur max publiée 10,5 m, soit 1,3 m de marge sous quille pour 9,2 m de tirant
   d'eau. Le projet Ponte dei Mille Est vise des navires de 330 m (le navire fait 333,3 m).
d) La Valette : MedCruise indique une largeur max de 35 m (< 47 m du navire) alors que le navire
   y fait escale et s'y branche à quai : donnée probablement obsolète.
e) Messine : quais de 8 à 12 m ; seul le poste à 12 m est compatible.
f) Distances searoute : réseau simplifié, erreur typique 5-10 %. Les trajets passant près des
   Bouches de Bonifacio (near_strait_of_bonifacio = True) sont peu réalistes pour un navire de
   cette taille : soit les pénaliser, soit recalculer par le sud de la Sardaigne.
g) Zones météo : boîtes rectangulaires approximatives. Pour un rendu propre, remplacer par les
   polygones IHO de Marine Regions (S35). La colonne crosses_zone_ids a été calculée avec ces boîtes.
h) Equasis (S41) demande un compte gratuit : confirmer pavillon, société de classification et
   historique d'inspection. THETIS-MRV (S42) : télécharger le rapport annuel du navire pour
   calibrer la consommation réelle (t de carburant, CO2, distance, heures en mer).
i) Statuts OPS (branchement à quai) : évoluent vite ; vérifiés au 10/12/2026 via les sources citées.

5. MÉTÉO
5.1 weather.csv (rempli le 10/12/2026)
- Vagues, houle et courants : Open-Meteo Marine API (S43), point de grille le plus proche du centre de zone.
- Vent et rafales : Open-Meteo Historical API avec models=era5 (S44), réanalyse ERA5 de l'ECMWF.
- Contrôle : sommes de contrôle des 9 variables identiques entre la réponse brute de l'API et le fichier.
- Limites : une seule valeur par zone (le centre), pas de moyenne spatiale ; période de pic non
  fournie (on donne la période moyenne) ; direction du courant supposée « vers laquelle il porte »
  (convention Open-Meteo, à vérifier) ; modèle de vagues exact par point non indiqué par l'API.
- Situation observée : coup de vent de nord-ouest les 12-13 février (Hs 6,3 m à l'ouest de la
  Sardaigne, 5,5 m en Tyrrhénienne sud, vent 35 kn dans le golfe du Lion) pendant la liaison
  La Valette → Barcelone : bon cas d'étude pour l'objectif sécurité/confort.
- Requêtes reproductibles (sans clé) :
  https://marine-api.open-meteo.com/v1/marine?latitude=<lats>&longitude=<lons>&hourly=wave_height,wave_period,wave_direction,swell_wave_height,ocean_current_velocity,ocean_current_direction&start_date=2026-02-06&end_date=2026-02-13&timezone=GMT
  https://archive-api.open-meteo.com/v1/archive?latitude=<lats>&longitude=<lons>&hourly=wind_speed_10m,wind_direction_10m,wind_gusts_10m&models=era5&start_date=2026-02-06&end_date=2026-02-13&timezone=GMT&wind_speed_unit=kn
  (lats/lons = centroïdes, séparés par des virgules, dans l'ordre de weather.csv)

5.2 Compléter avec Copernicus (weather_template.csv)
- Vagues : Copernicus Marine, produit MEDSEA_ANALYSISFORECAST_WAV_006_017 (variables VHM0, VTPK, VMDR).
- Courants : MEDSEA_ANALYSISFORECAST_PHY_006_013 (uo, vo ; profondeur de surface).
- Vent : ERA5 « reanalysis-era5-single-levels » (u10, v10) sur le Climate Data Store.
- Outil : `pip install copernicusmarine` puis `copernicusmarine subset --dataset-id ... --variable VHM0
  --minimum-longitude ... --start-datetime ...` (compte Copernicus gratuit) ; `cdsapi` pour ERA5.
- Extraire la valeur au centroïde de chaque zone (ou la moyenne/max sur la boîte).
- Calculs : wind_speed_kn = sqrt(u²+v²) × 1,944 ; direction = (270 – atan2(v,u)·180/π) mod 360.
- Seuils proposés pour risk_level (hypothèse de travail, à justifier dans le rapport) :
  FAIBLE Hs < 2 m et vent < 25 kn ; MODERE 2 ≤ Hs < 4 m ou vent 25-34 kn ; ELEVE Hs ≥ 4 m ou vent ≥ 34 kn.

6. IMPORT NEO4J
Recommandé : script Python testé dans code/ (voir code/LISEZMOI.md). Le script LOAD CSV ci-dessous
reste une alternative manuelle (copier les CSV dans le dossier import/ de Neo4j).

LOAD CSV WITH HEADERS FROM 'file:///ships.csv' AS r
MERGE (s:Ship {id:r.ship_id}) SET s += r, s.draught_m = toFloat(r.draught_m),
  s.service_speed_kn = toFloat(r.service_speed_kn), s.gross_tonnage = toInteger(r.gross_tonnage);

LOAD CSV WITH HEADERS FROM 'file:///ports.csv' AS r
MERGE (p:Port {id:r.port_id}) SET p.name=r.name, p.country=r.country,
  p.location = point({latitude:toFloat(r.latitude), longitude:toFloat(r.longitude)}),
  p.berth_depth_max_m = toFloat(r.berth_depth_max_m), p.shore_power_status = r.shore_power_status;

LOAD CSV WITH HEADERS FROM 'file:///weather.csv' AS r
WITH DISTINCT r.zone_id AS id, r.zone_name AS name
MERGE (:WeatherZone {id:id, name:name});

LOAD CSV WITH HEADERS FROM 'file:///routes.csv' AS r
MERGE (l:Leg {id:r.leg_id}) SET l.distance_nm = toFloat(r.distance_nm),
  l.messina = r.transits_strait_of_messina = 'True', l.bonifacio = r.near_strait_of_bonifacio = 'True'
WITH l, r
MATCH (o:Port {id:r.origin_port_id}), (d:Port {id:r.destination_port_id})
MERGE (l)-[:DEPARTS_FROM]->(o) MERGE (l)-[:ARRIVES_AT]->(d)
WITH l, r
UNWIND split(r.crosses_zone_ids, ';') AS z
MATCH (wz:WeatherZone {id:z}) MERGE (l)-[:CROSSES]->(wz);

LOAD CSV WITH HEADERS FROM 'file:///routes.csv' AS r
WITH r WHERE r.route_id <> 'CANDIDATE'
MERGE (rt:Route {id:r.route_id})
WITH rt, r MATCH (l:Leg {id:r.leg_id}) MERGE (rt)-[:HAS_LEG {seq:toInteger(r.itinerary_seq)}]->(l);

LOAD CSV WITH HEADERS FROM 'file:///regulations.csv' AS r
MERGE (g:Regulation {id:r.regulation_id}) SET g += r
WITH g, r UNWIND split(r.applies_to_ids, ';') AS t
OPTIONAL MATCH (p:Port {id:t}) OPTIONAL MATCH (z:WeatherZone {id:t}) OPTIONAL MATCH (s:Ship {id:t})
FOREACH (_ IN CASE WHEN p IS NULL THEN [] ELSE [1] END | MERGE (g)-[:APPLIES_TO]->(p))
FOREACH (_ IN CASE WHEN z IS NULL THEN [] ELSE [1] END | MERGE (g)-[:APPLIES_TO]->(z))
FOREACH (_ IN CASE WHEN s IS NULL THEN [] ELSE [1] END | MERGE (s)-[:SUBJECT_TO]->(g));

Remarque : la relation HAS_LEG (Route → Leg) est proposée en plus du schéma initial pour ordonner
les étapes. Les booléens sont écrits True/False (format Python) : comparer à la chaîne 'True'.

7. PISTES POUR LE MODÈLE D'OPTIMISATION (hypothèses, pas des données)
- Carburant ∝ P(v) × t, avec P(v) ≈ P_ref × (v / v_ref)³ (loi cubique) ; calibrer P_ref avec THETIS-MRV.
- Énergie LNG : BSEC 7 530 kJ/kWh à 85 % (catalogue) ; PCI LNG ≈ 48-50 MJ/kg (hypothèse).
- Émissions CO2 : facteur LNG 2,750 t CO2/t (FuelEU/MRV) + glissement de méthane à intégrer (ETS 2026).
- Confort : pénalité croissante avec Hs et l'angle de houle de travers ; sécurité : seuils §5.
- Contraintes dures : profondeur à quai ≥ 9,2 m + marge, fenêtres d'escale, Med SECA (carburant conforme).
