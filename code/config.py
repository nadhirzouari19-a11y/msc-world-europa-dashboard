"""Configuration commune (variables d'environnement).

Neo4j local (Docker / Desktop) :  NEO4J_URI=bolt://localhost:7687
Neo4j AuraDB Free              :  NEO4J_URI=neo4j+s://xxxxxxxx.databases.neo4j.io
Les valeurs peuvent aussi être mises dans un fichier .env à côté de ce script.
"""
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _load_dotenv(path: Path) -> None:
    """Lecture minimale d'un fichier .env (KEY=VALUE), sans dépendance externe."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv(HERE / ".env")

NEO4J_URI = os.getenv("NEO4J_URI", "bolt://localhost:7687")
NEO4J_USER = os.getenv("NEO4J_USER", "neo4j")
NEO4J_PASSWORD = os.getenv("NEO4J_PASSWORD", "neo4j")
NEO4J_DATABASE = os.getenv("NEO4J_DATABASE", "neo4j")
DATA_DIR = Path(os.getenv("DATA_DIR", HERE.parent))


def get_driver():
    from neo4j import GraphDatabase

    # notifications coupées : évite les messages « null value eliminated » sur les agrégats
    driver = GraphDatabase.driver(NEO4J_URI, auth=(NEO4J_USER, NEO4J_PASSWORD),
                                  notifications_min_severity="OFF")
    driver.verify_connectivity()
    return driver
