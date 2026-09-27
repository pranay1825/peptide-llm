"""Step 8: GO terms of the retrieved proteins, ranked by support.

Support = number of retrieved proteins carrying the GO term in Swiss-Prot.
It is not a probability or a confidence score. Ties are broken by the highest
FAISS similarity among the supporting proteins, then by GO ID (same rule as
step8_query_global_knowledge_graph.py).

The explorer queries (counts ... co_terms, used by app/explore.py) return the same
rows from both backends.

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


# Explorer rows: the same dicts from both backends
PROTEIN = "{uniprot_id: p.uniprot_id, sequence_length: p.sequence_length, go_count: p.go_count}"
TERM = "{go_id: g.go_id, name: g.name, namespace: g.namespace, protein_count: g.protein_count}"
P = "p.uniprot_id, p.sequence_length, p.go_count"
T = "g.go_id, g.name, g.namespace, g.protein_count"


def _protein(r):
    return {"uniprot_id": r[0], "sequence_length": r[1], "go_count": r[2]}


def _term(r):
    return {"go_id": r[0], "name": r[1], "namespace": r[2], "protein_count": r[3]}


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

    # --- explorer (app/explore.py) ---
    def _data(self, cypher, **params):
        with self.driver.session() as s:
            return s.run(cypher, **params).data()

    def counts(self):
        r = self._data("""
            CALL () { MATCH (p:Protein) RETURN count(p) AS proteins }
            CALL () { MATCH (g:GOTerm) RETURN count(g) AS go_terms }
            CALL () { MATCH ()-[h:HAS_GO_TERM]->() RETURN count(h) AS edges }
            RETURN proteins, go_terms, edges""")[0]
        return dict(r)

    def namespaces(self):
        return [(r["ns"], r["n"], r["e"]) for r in self._data(
            "MATCH (g:GOTerm) RETURN g.namespace AS ns, count(g) AS n, sum(g.protein_count) AS e ORDER BY ns")]

    def top_terms(self, ns, limit):
        return [r["t"] for r in self._data(
            f"MATCH (g:GOTerm {{namespace: $ns}}) RETURN {TERM} AS t ORDER BY g.protein_count DESC, g.go_id LIMIT $n",
            ns=ns, n=limit)]

    def find_proteins(self, prefix, limit):
        return [r["p"] for r in self._data(
            f"MATCH (p:Protein) WHERE p.uniprot_id STARTS WITH $q RETURN {PROTEIN} AS p ORDER BY p.uniprot_id LIMIT $n",
            q=prefix, n=limit)]

    def terms_by_id(self, prefix, limit):
        return [r["t"] for r in self._data(
            f"MATCH (g:GOTerm) WHERE g.go_id STARTS WITH $q RETURN {TERM} AS t ORDER BY g.go_id LIMIT $n",
            q=prefix, n=limit)]

    def terms_by_name(self, text, limit):
        return [r["t"] for r in self._data(
            f"MATCH (g:GOTerm) WHERE toLower(g.name) CONTAINS toLower($q) "
            f"RETURN {TERM} AS t ORDER BY g.protein_count DESC, g.go_id LIMIT $n", q=text, n=limit)]

    def protein(self, acc):
        r = self._data(f"""MATCH (p:Protein {{uniprot_id: $id}}) OPTIONAL MATCH (p)-[:HAS_GO_TERM]->(g:GOTerm)
            RETURN {PROTEIN} AS p, collect(CASE WHEN g IS NULL THEN NULL ELSE {TERM} END) AS terms""", id=acc)
        return (r[0]["p"], r[0]["terms"]) if r else (None, [])

    def shared_specific(self, acc, max_count, limit):
        return [(r["p"], r["shared"]) for r in self._data(f"""
            MATCH (:Protein {{uniprot_id: $id}})-[:HAS_GO_TERM]->(g:GOTerm)<-[:HAS_GO_TERM]-(p:Protein)
            WHERE g.protein_count <= $max AND p.uniprot_id <> $id
            RETURN {PROTEIN} AS p, count(g) AS shared ORDER BY shared DESC, p.uniprot_id LIMIT $n""",
            id=acc, max=max_count, n=limit)]

    def term(self, go_id):
        r = self._data(f"MATCH (g:GOTerm {{go_id: $id}}) RETURN {TERM} AS t", id=go_id)
        return r[0]["t"] if r else None

    def term_proteins(self, go_id, offset, limit):
        return [r["p"] for r in self._data(f"""
            MATCH (:GOTerm {{go_id: $id}})<-[:HAS_GO_TERM]-(p:Protein)
            RETURN {PROTEIN} AS p ORDER BY p.uniprot_id SKIP $o LIMIT $n""", id=go_id, o=offset, n=limit)]

    def co_terms(self, go_id, sample):
        return [(r["t"], r["c"]) for r in self._data(f"""
            MATCH (g0:GOTerm {{go_id: $id}})<-[:HAS_GO_TERM]-(p:Protein)
            WITH g0, p ORDER BY p.uniprot_id LIMIT $n
            MATCH (p)-[:HAS_GO_TERM]->(g:GOTerm) WHERE g <> g0
            RETURN {TERM} AS t, count(*) AS c""", id=go_id, n=sample)]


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

    # --- explorer (app/explore.py) ---
    def _all(self, sql, args=()):
        with self._db() as db:
            return db.execute(sql, args).fetchall()

    def counts(self):
        meta = dict(self._all("SELECT key, value FROM meta"))
        return {"proteins": int(meta["count_proteins"]), "go_terms": int(meta["count_go_terms"]),
                "edges": int(meta["count_has_go_term"])}

    def namespaces(self):
        return self._all("SELECT namespace, count(*), sum(protein_count) FROM go_terms GROUP BY namespace ORDER BY namespace")

    def top_terms(self, ns, limit):
        return [_term(r) for r in self._all(
            f"SELECT {T} FROM go_terms g WHERE namespace = ? ORDER BY protein_count DESC, go_id LIMIT ?", (ns, limit))]

    def find_proteins(self, prefix, limit):
        return [_protein(r) for r in self._all(
            f"SELECT {P} FROM proteins p WHERE uniprot_id >= ? AND uniprot_id < ? ORDER BY uniprot_id LIMIT ?",
            (prefix, prefix + "~", limit))]

    def terms_by_id(self, prefix, limit):
        return [_term(r) for r in self._all(
            f"SELECT {T} FROM go_terms g WHERE go_id >= ? AND go_id < ? ORDER BY go_id LIMIT ?",
            (prefix, prefix + "~", limit))]

    def terms_by_name(self, text, limit):
        like = "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        return [_term(r) for r in self._all(
            f"SELECT {T} FROM go_terms g WHERE name LIKE ? ESCAPE '\\' ORDER BY protein_count DESC, go_id LIMIT ?",
            (like, limit))]

    def protein(self, acc):
        rows = self._all(f"SELECT {P} FROM proteins p WHERE uniprot_id = ?", (acc,))
        if not rows:
            return None, []
        terms = self._all(f"SELECT {T} FROM has_go_term h JOIN go_terms g ON g.id = h.term WHERE h.uniprot_id = ?",
                          (acc,))
        return _protein(rows[0]), [_term(r) for r in terms]

    def shared_specific(self, acc, max_count, limit):
        return [(_protein(r), r[3]) for r in self._all(f"""
            SELECT {P}, count(*) AS shared FROM has_go_term h
            JOIN go_terms g ON g.id = h.term AND g.protein_count <= ?
            JOIN has_go_term o ON o.term = h.term AND o.uniprot_id != h.uniprot_id
            JOIN proteins p ON p.uniprot_id = o.uniprot_id
            WHERE h.uniprot_id = ? GROUP BY p.uniprot_id ORDER BY shared DESC, p.uniprot_id LIMIT ?""",
            (max_count, acc, limit))]

    def term(self, go_id):
        rows = self._all(f"SELECT {T} FROM go_terms g WHERE go_id = ?", (go_id,))
        return _term(rows[0]) if rows else None

    def term_proteins(self, go_id, offset, limit):
        return [_protein(r) for r in self._all(f"""
            SELECT {P} FROM go_terms g JOIN has_go_term h ON h.term = g.id JOIN proteins p ON p.uniprot_id = h.uniprot_id
            WHERE g.go_id = ? ORDER BY h.uniprot_id LIMIT ? OFFSET ?""", (go_id, limit, offset))]

    def co_terms(self, go_id, sample):
        return [(_term(r), r[4]) for r in self._all(f"""
            SELECT {T}, count(*) FROM (
                SELECT h.uniprot_id FROM go_terms g0 JOIN has_go_term h ON h.term = g0.id
                WHERE g0.go_id = ? ORDER BY h.uniprot_id LIMIT ?) s
            JOIN has_go_term h2 ON h2.uniprot_id = s.uniprot_id JOIN go_terms g ON g.id = h2.term
            WHERE g.go_id != ? GROUP BY g.id""", (go_id, sample, go_id))]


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
