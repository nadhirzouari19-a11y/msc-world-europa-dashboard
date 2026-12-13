# MSC World Europa – tableau de bord RO

Aide à la navigation du MSC World Europa (croisière « Méditerranée occidentale 7 nuits », départ de Barcelone le 6 février 2026) :
graphe Neo4j → extraction → optimisation des vitesses avec OR-Tools → tableau de bord Streamlit.

## Version en ligne

Le tableau de bord est déployé sur Streamlit Community Cloud (fichier principal : `code/app.py`).
En ligne, il n'y a pas de base Neo4j : l'application lit `code/snapshot/snapshot.json`, un instantané
des données extraites du graphe Neo4j par `code/export_snapshot.py`. L'optimisation OR-Tools tourne en direct.

Pour utiliser une base Neo4j AuraDB à la place, ajouter dans les *Secrets* de l'application :

```toml
NEO4J_URI = "neo4j+s://xxxxxxxx.databases.neo4j.io"
NEO4J_USER = "neo4j"
NEO4J_PASSWORD = "..."
NEO4J_DATABASE = "neo4j"
```

## En local

```powershell
cd code
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env            # puis adapter le mot de passe Neo4j
python import_graph.py            # CSV -> Neo4j
python export_snapshot.py         # met à jour l'instantané utilisé en ligne
streamlit run app.py
```
