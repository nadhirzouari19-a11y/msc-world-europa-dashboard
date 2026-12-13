# Graphe maritime Neo4j – MSC World Europa

Étape 2 de la chaîne : **CSV → import Python → Neo4j → extraction → OR-Tools → Streamlit**.

## 1. Lancer Neo4j (au choix)

**Docker** (le plus simple en local) :
```bash
docker run -d --name neo4j-ro -p 7474:7474 -p 7687:7687 \
  -e NEO4J_AUTH=neo4j/motdepasse123 neo4j:5.26-community
```
Interface : http://localhost:7474

**AuraDB Free** : créer une instance sur https://console.neo4j.io, garder le mot de passe
affiché, puis mettre l'URI `neo4j+s://...` dans `.env`.

Version minimale : Neo4j 5.6 (les requêtes utilisent `COLLECT { }`).

## 2. Installer et configurer
```bash
cd code
python -m venv .venv && source .venv/bin/activate   # Windows : .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env        # puis modifier le mot de passe / l'URI
```

## 3. Importer
```bash
python import_graph.py           # relançable : MERGE, pas de doublons
python import_graph.py --reset   # repart de zéro (à utiliser si on supprime des lignes des CSV)
```
Résultat attendu : 1 Ship, 6 Port, 1 Route, 30 Leg, 9 WeatherZone, 288 WeatherObs,
20 Regulation, 44 Source. Les avertissements listent les valeurs non numériques
(« pas de limite », « > 300 ») : elles sont mises à null et le texte est gardé dans `*_raw`.

Les types de colonnes viennent de `data_dictionary.csv` : on change un type là, pas dans le code.

## 4. Vérifier
```bash
python extraction.py      # tableau des étapes : distance, heures dispo, vitesse min, météo
python demo_queries.py    # 8 requêtes de démonstration (ou : python demo_queries.py Q4 Q5)
```
Les mêmes requêtes sont dans `demo_queries.cypher` pour Neo4j Browser.

## 5. Schéma du graphe
```
(Ship)-[:SAILS]->(Route)-[:HAS_LEG {seq}]->(Leg)-[:DEPARTS_FROM]->(Port)
                  (Route)-[:CALLS_AT {seq, arrival, departure}]->(Port)
(Leg)-[:ARRIVES_AT]->(Port)
(Leg)-[:CROSSES {order}]->(WeatherZone)<-[:OBSERVED_IN]-(WeatherObs {ts, wave_hs_m, wind_speed_kn, ...})
(Regulation)-[:APPLIES_TO]->(Port | WeatherZone)
(Ship)-[:SUBJECT_TO]->(Regulation)
(Ship | Port)-[:SOURCED_FROM]->(Source)
```
Ajouts par rapport au schéma initial : `HAS_LEG {seq}` (ordre des étapes), `CALLS_AT`
(fenêtres horaires des escales, fichier `port_calls.csv`), `WeatherObs` (une observation
météo = un nœud horodaté), `SAILS` et `Source` (traçabilité pour le rapport).

## 6. Utiliser l'extraction dans l'optimiseur / Streamlit
```python
from config import get_driver
from extraction import get_model_data, get_weather_series

data = get_model_data(get_driver(), ukc_margin_m=1.0)
data["legs"]   # étapes ordonnées : distance_nm, available_h, min_speed_kn, hs_max, risk_max, in_pssa...
data["ports"]  # compatibilité : ukc_m, compatible, issues
data["leg_matrix"]   # 30 liaisons pour changer l'ordre des escales
```
Dans Streamlit, envelopper l'appel avec `@st.cache_data` pour ne pas réinterroger Neo4j à chaque clic.

## 7. Heures
`port_calls.csv` donne les heures publiées en heure locale (+01:00, février) et en UTC.
Le graphe et l'extraction travaillent en **UTC**, comme la météo.

---

# Étape 3 – Optimisation OR-Tools (`optimize.py`)

## Lancer
```bash
python optimize.py                 # horaires publiés, PSSA en pénalité, météo « pire cas »
python optimize.py --flex 1        # horaires d'escale décalables de ±1 h
python optimize.py --pssa hard     # vitesse <= 13 kn imposée en PSSA (infaisable : voir message)
python optimize.py --weather mean  # météo moyenne au lieu du maximum
python test_optimize.py            # tests sans Neo4j
```
Les résultats vont dans `results/` : `scenarios.csv`, `plan_<scénario>.csv` (vitesse par
segment), `results.json` (tout, y compris le front de Pareto et l'ordre des escales).

## Modèle (MILP, solveur SCIP fourni avec OR-Tools)
- **Segments** : chaque étape est découpée par zone météo (longueur calculée à partir du tracé
  searoute, stockée sur `CROSSES.distance_nm`). 18 segments au total, dont 2 de longueur nulle
  écartés.
- **Variables** : `x[s,k] = 1` si le segment s est parcouru à la vitesse k (grille 8 → 22,7 kn,
  pas de 0,5 kn), soit environ 440 binaires. On ajoute les heures d'arrivée et de départ à chaque escale.
- **Linéarité** : temps, énergie, carburant, CO2e et inconfort sont précalculés pour chaque
  couple (segment, vitesse). La loi cubique ne rend donc pas le modèle non linéaire.
- **Contraintes** : une vitesse par segment, enchaînement des heures, arrivée au plus tard
  à l'heure publiée moins `buffer_h` (0,5 h), durée d'escale respectée (± `flex_h`), plafond
  de 18 kn si Hs ≥ 4 m, option PSSA ≤ 13 kn, plafonds par zone (`zone_speed_caps`).
- **Objectifs** : coût (LNG, MGO pilote, quotas ETS), CO2e (avec glissement de méthane), temps en mer,
  inconfort, milles parcourus vite en PSSA.
- **Multi-objectif** : on calcule d'abord le tableau des gains (chaque objectif optimisé seul).
  Il donne l'idéal et le nadir qui servent à normaliser. On résout ensuite une somme pondérée
  pour 4 scénarios (`SCENARIOS`), puis on trace un front de Pareto inconfort/coût par epsilon-contrainte.
- **Ordre des escales** : OR-Tools Routing (TSP avec pénalité Bonifacio), vérifié par
  énumération des 120 ordres possibles.

## Hypothèses à justifier dans le rapport (classe `Params`)
| Paramètre | Valeur | Commentaire |
|---|---|---|
| P(v) = 50 MW · (v/22,7)³ | `prop_scale = 1` | puissance des moteurs de propulsion à la vitesse max ; à calibrer avec THETIS-MRV (`calibrate_from_mrv`) |
| rendement électrique | 0,92 | chaîne diesel-électrique |
| résistance ajoutée en houle | +1 % par m² de Hs | +36 % à Hs = 6 m |
| PCI LNG | 49 MJ/kg | |
| facteurs CO2 | 2,750 (LNG), 3,206 (MGO) | MRV / FuelEU |
| glissement de méthane | 3,1 %, PRG 28 | valeur par défaut FuelEU (moteur Otto 4 temps) |
| prix | LNG 600 €/t, MGO 800 €/t, ETS 75 €/t | à mettre à jour |
| sécurité | Hs ≥ 4 m ⇒ v ≤ 18 kn | seuil ELEVE du README |
| confort | pénalité au-delà de Hs = 2 m | distance × (Hs−2)² × v/v_service |
| PSSA | 13 kn recommandés | sanctuaire Pelagos |
| marge d'arrivée | 0,5 h | pilotage, accostage |

La charge hôtelière (10-15 MW) n'est pas modélisée : elle ne dépend pas de la vitesse pendant une
croisière à durée fixe. Il faut en revanche la retirer de la consommation MRV avant de calibrer.

---

# Étape 4 – Tableau de bord Streamlit (`app.py`)

```bash
streamlit run app.py        # ouvre http://localhost:8501
```
Neo4j doit tourner et le graphe doit être importé. Quatre onglets :
- **Navire** : fiche technique, champs estimés ou à vérifier, règles applicables.
- **Carte et escales** : itinéraire publié, 24 liaisons non utilisées (option), zones météo colorées
  selon le pire risque de la semaine, ports colorés selon leur compatibilité, horaires des escales.
- **Météo et alertes** : alertes météo, réglementaires et portuaires ; carte de chaleur de Hs par zone et
  par tranche de 6 h ; vent et rafales d'une zone.
- **Optimisation** : indicateurs comparés au plan à vitesse constante, tableau et graphiques des
  4 scénarios, profil de vitesse par segment, horaires obtenus, front de Pareto, ordre des escales,
  export JSON.

Les paramètres du modèle (flexibilité, marge, mode PSSA, seuils de houle, prix, calibration) sont
dans la barre latérale ; chaque changement relance l'optimisation (environ 1 s, résultat mis en cache).
Les lectures Neo4j sont en cache 10 min (bouton « Vider le cache » pour relire après un import).

Le fond de carte (Carto) demande un accès Internet. Sans connexion, la carte s'affiche sans les côtes.
Captures d'écran : dossier `captures/`.
