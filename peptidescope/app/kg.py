"""Step 8: GO terms of the retrieved proteins, ranked by support.

Support = number of retrieved proteins carrying the GO term in Swiss-Prot.
It is not a probability or a confidence score. Ties are broken by the highest
FAISS similarity among the supporting proteins, then by GO ID (same rule as
step8_query_global_knowledge_graph.py).

Two interchangeable backends hold the same graph: Neo4j (KG_BACKEND=neo4j) or
a single SQLite file built by scripts/build_kg_sqlite.py (KG_BACKEND=sqlite).
"""

import logging
import sqlite3
from pathlib import Path

from .config import settings

log = logging.getLogger(__name__)

QUERY = """
UNWIND $ids AS id
OPTIONAL MATCH (p:Protein {uniprot_id: id})
OPTIONAL MATCH (p)-[:HAS_GO_TERM]->(g:GOTerm)
RETURN id, p IS NOT NULL AS found, p.sequence_length AS length,
       collect(CASE WHEN g IS NULL THEN NULL
               ELSE {go_id: g.go_id, name: g.name, namespace: g.namespace,
                     protein_count: g.protein_count} END) AS terms
"""


SQL = """
SELECT p.uniprot_id, p.sequence_length, g.go_id, g.name, g.namespace, g.protein_count
FROM proteins p LEFT JOIN has_go_term h ON h.uniprot_id = p.uniprot_id
LEFT JOIN go_terms g ON g.id = h.term
WHERE p.uniprot_id IN ({})
"""


class Neo4jGraph:
    name = "Neo4j"

    def __init__(self):
        self.driver = None
        self.error = None

    def connect(self):
        try:
            from neo4j import GraphDatabase
            self.driver = GraphDatabase.driver(
                settings.neo4j_uri, auth=(settings.neo4j_user, settings.neo4j_password))
            self.driver.verify_connectivity()
            self.error = None
        except Exception as e:
            self.error = f"{type(e).__name__}: {e}"
            log.error("Neo4j unavailable: %s", self.error)

    @property
    def ready(self):
        return self.driver is not None and self.error is None

    def close(self):
        if self.driver:
            self.driver.close()

    def rows(self, ids):
        with self.driver.session() as s:
            return s.run(QUERY, ids=ids).data()

    def query(self, matches):
        return rank(matches, self.rows([m["uniprot_id"] for m in matches]))


class SqliteGraph:
    name = "SQLite"

    def __init__(self):
        self.path = settings.kg_sqlite
        self.error = None
        self.ready = False

    def connect(self):
        try:
            if not Path(self.path).is_file():
                raise FileNotFoundError(self.path)
            with self._db() as db:
                db.execute("SELECT 1 FROM has_go_term LIMIT 1").fetchone()
            self.ready, self.error = True, None
        except Exception as e:
            self.ready, self.error = False, f"{type(e).__name__}: {e}"
            log.error("SQLite knowledge graph unavailable: %s", self.error)

    def _db(self):
        return sqlite3.connect(f"file:{self.path}?mode=ro", uri=True)

    def close(self):
        pass

    def rows(self, ids):
        out = {i: {"id": i, "found": False, "length": None, "terms": []} for i in ids}
        with self._db() as db:
            for uid, length, go_id, name, ns, count in db.execute(SQL.format(",".join("?" * len(ids))), ids):
                row = out[uid]
                row["found"], row["length"] = True, length
                if go_id:
                    row["terms"].append({"go_id": go_id, "name": name, "namespace": ns, "protein_count": count})
        return list(out.values())

    def query(self, matches):
        return rank(matches, self.rows([m["uniprot_id"] for m in matches]))


def rank(matches, rows):
    """matches: [{rank, uniprot_id, similarity}] -> (found, missing, ranked GO terms)."""
    by_id = {m["uniprot_id"]: m for m in matches}
    found, missing, terms = [], [], {}
    for row in rows:
        m = by_id[row["id"]]
        if not row["found"]:
            missing.append(m)
            continue
        found.append({**m, "sequence_length": row["length"], "go_count": len(row["terms"])})
        for t in row["terms"]:
            entry = terms.setdefault(t["go_id"], {**t, "support": 0, "supporting_proteins": []})
            entry["support"] += 1
            entry["supporting_proteins"].append(
                {"uniprot_id": m["uniprot_id"], "similarity": m["similarity"], "rank": m["rank"]})

    ranked = []
    for t in terms.values():
        t["max_faiss_similarity"] = max(p["similarity"] for p in t["supporting_proteins"])
        ranked.append(t)
    ranked.sort(key=lambda t: (-t["support"], -t["max_faiss_similarity"], t["go_id"]))
    return found, missing, ranked


kg = SqliteGraph() if settings.kg_backend == "sqlite" else Neo4jGraph()
