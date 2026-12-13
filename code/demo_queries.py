"""Exécute les requêtes de demo_queries.cypher et affiche les résultats.

    python demo_queries.py          # toutes les requêtes
    python demo_queries.py Q4 Q5    # seulement certaines
"""
import sys
from pathlib import Path

from config import NEO4J_DATABASE, get_driver

PARAMS = {"ship": "IMO9837420", "route": "RT_WESTMED_7N_BCN", "ukc": 1.0}


def load_queries(path: Path) -> dict[str, tuple[str, str]]:
    queries, name, title, lines = {}, None, "", []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("// === "):
            if name:
                queries[name] = (title, "\n".join(lines).strip().rstrip(";"))
            name, _, title = line[7:].partition(" ")
            lines = []
        elif name and not line.startswith("//"):
            lines.append(line)
    if name:
        queries[name] = (title, "\n".join(lines).strip().rstrip(";"))
    return queries


def main(selected):
    queries = load_queries(Path(__file__).with_name("demo_queries.cypher"))
    driver = get_driver()
    try:
        with driver.session(database=NEO4J_DATABASE) as s:
            for name, (title, q) in queries.items():
                if selected and name not in selected:
                    continue
                print(f"\n=== {name} – {title}")
                result = s.run(q, **PARAMS)
                keys = result.keys()
                print(" | ".join(keys))
                for rec in result:
                    print(" | ".join(str(rec[k]) for k in keys))
    finally:
        driver.close()


if __name__ == "__main__":
    main(set(sys.argv[1:]))
