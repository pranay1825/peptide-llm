"""Step 8: GO terms of the retrieved proteins, ranked by support.

Support = number of retrieved proteins carrying the GO term in Swiss-Prot.
It is not a probability or a confidence score. Ties are broken by the highest
FAISS similarity among the supporting proteins, then by GO ID (same rule as
step8_query_global_knowledge_graph.py).

The explorer queries (counts ... co_terms, used by app/explore.py) return the same
rows from both backends.

Literature is part of the graph: (:Paper {pmid})-[:SUPPORTS {uniprot_id, evidence}]->(:GOTerm)
records which papers a protein's GO annotation rests on (knowledge_graph_global/add_literature.py),
so each ranked GO term carries the papers behind it (`papers`). A graph built without them still
works; its terms simply have no papers.

KEGG (local use only, knowledge_graph_global/add_kegg.py) adds KEGG Orthology groups and reference
pathways: (:Protein)-[:IN_ORTHOLOG]->(:KO)-[:IN_PATHWAY]->(:Pathway)-[:ASSOCIATED_WITH]->(:GOTerm).
`query_kegg` ranks the KOs and pathways of the retrieved proteins by support, like GO terms. In
Neo4j these are part of the graph; the SQLite backend attaches them from a separate kegg.sqlite
(KEGG data may not be redistributed, so it stays out of the public kg.sqlite). Without them, `kegg`
is False and every KEGG query returns nothing. Besides KEGG's own links, IN_ORTHOLOG holds the KOs
KofamScan predicted for proteins KEGG links to none (add_kofam_predictions.py: source 'kofam', score,
threshold, the profile's f_measure, low_confidence when it is below 0.7). Each protein's link to a KO
or pathway is reported as `link`: "kegg", "predicted" or "low" (only low-confidence predictions).

Each GO term also carries its definition from go-basic.obo (`definition(go_id)`, held in memory with the hierarchy).

The GO hierarchy (knowledge_graph_global/add_go_hierarchy.py) links GO terms to their parents:
(:GOTerm)-[:IS_A|PART_OF]->(:GOTerm) plus (obsolete term)-[:REPLACED_BY]->(its replacement), with ancestor-only terms (protein_count 0) and each term's
propagated_count. Both backends load it once into memory as `hierarchy` (app/hierarchy.py); a graph
built without it leaves `hierarchy` None and everything else works as before.

Two interchangeable backends hold the same graph: Neo4j (KG_BACKEND=neo4j) or
a single SQLite file built by scripts/build_kg_sqlite.py (KG_BACKEND=sqlite).
"""

import logging
import sqlite3
from pathlib import Path

from .config import settings
from .hierarchy import GoHierarchy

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


PAPERS = """
MATCH (pa:Paper)-[s:SUPPORTS]->(g:GOTerm) WHERE s.uniprot_id IN $ids
RETURN g.go_id AS go_id, s.uniprot_id AS uniprot_id, toInteger(pa.pmid) AS pmid, s.evidence AS evidence
"""


KEGG_ROWS = """
MATCH (p:Protein)-[r:IN_ORTHOLOG]->(k:KO) WHERE p.uniprot_id IN $ids
OPTIONAL MATCH (k)-[:IN_PATHWAY]->(m:Pathway)
RETURN p.uniprot_id AS uniprot_id, k.ko_id AS ko, k.name AS ko_name, m.map_id AS map_id, m.name AS name,
       m.category AS category, m.subcategory AS subcategory, m.protein_count AS size,
       coalesce(r.source, 'kegg') AS source, r.score AS score, r.threshold AS threshold, r.f_measure AS f_measure,
       coalesce(r.low_confidence, false) AS low_confidence
"""

KEGG_SQL = """
SELECT pk.uniprot_id, pk.ko, k.name, kp.map_id, m.name, m.category, m.subcategory, m.protein_count,
       pk.source, pk.score, pk.threshold, pk.f_measure, pk.low_confidence
FROM kegg.protein_ko pk JOIN kegg.kos k ON k.ko = pk.ko
LEFT JOIN kegg.ko_pathway kp ON kp.ko = pk.ko LEFT JOIN kegg.pathways m ON m.map_id = kp.map_id
WHERE pk.uniprot_id IN ({})
"""

# KEGG's "Global and overview maps" (map01100 Metabolic pathways, ...) span thousands of KOs; they
# would top every ranking, so query_kegg leaves them out (the explorer still shows them)
OVERVIEW = "Global and overview maps"

# how a protein reaches a KO or pathway, best first: a KEGG link, a KofamScan prediction, only low-confidence ones
LINKS = ("kegg", "predicted", "low")
LINK_CYPHER = "CASE WHEN coalesce(r.source, 'kegg') = 'kegg' THEN 0 WHEN r.low_confidence THEN 2 ELSE 1 END"
LINK_SQL = "CASE WHEN pk.source = 'kegg' THEN 0 WHEN pk.low_confidence THEN 2 ELSE 1 END"


def link(source, low_confidence):
    return 0 if source == "kegg" else 2 if low_confidence else 1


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
KO = ("{ko: k.ko_id, name: k.name, protein_count: k.protein_count, predicted_count: coalesce(k.predicted_count, 0), "
      "low_confidence_count: coalesce(k.low_confidence_count, 0), f_measure: k.f_measure}")
PW = ("{map_id: m.map_id, name: m.name, category: m.category, subcategory: m.subcategory, protein_count: m.protein_count, "
      "predicted_count: coalesce(m.predicted_count, 0), low_confidence_count: coalesce(m.low_confidence_count, 0)}")
K = "k.ko, k.name, k.protein_count, k.predicted_count, k.low_confidence_count, k.f_measure"
M = "m.map_id, m.name, m.category, m.subcategory, m.protein_count, m.predicted_count, m.low_confidence_count"


def _protein(r):
    return {"uniprot_id": r[0], "sequence_length": r[1], "go_count": r[2]}


def _term(r):
    return {"go_id": r[0], "name": r[1], "namespace": r[2], "protein_count": r[3]}


def _ko(r):
    return {"ko": r[0], "name": r[1], "protein_count": r[2], "predicted_count": r[3], "low_confidence_count": r[4],
            "f_measure": r[5]}


def _pathway(r):
    return {"map_id": r[0], "name": r[1], "category": r[2], "subcategory": r[3], "protein_count": r[4],
            "predicted_count": r[5], "low_confidence_count": r[6]}


class Neo4jGraph:
    name = "Neo4j"

    def __init__(self):
        self.driver = None
        self.error = None
        self.kegg = False
        self.hierarchy = None

    def connect(self):
        try:
            from neo4j import GraphDatabase
            self.driver = GraphDatabase.driver(
                settings.neo4j_uri, auth=(settings.neo4j_user, settings.neo4j_password))
            self.driver.verify_connectivity()
            self.error = None
            with self.driver.session() as s:
                self.kegg = "KO" in [r["label"] for r in s.run("CALL db.labels() YIELD label RETURN label")]
                types = [r["t"] for r in s.run("CALL db.relationshipTypes() YIELD relationshipType AS t RETURN t")]
            self.hierarchy = self._load_hierarchy() if "IS_A" in types else None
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

    def papers(self, ids):
        with self.driver.session() as s:
            return [(r["go_id"], r["uniprot_id"], r["pmid"], r["evidence"]) for r in s.run(PAPERS, ids=ids)]

    def query(self, matches):
        ids = [m["uniprot_id"] for m in matches]
        return rank(matches, self.rows(ids), self.papers(ids))

    def term_members(self, go_ids, cap):
        """(go_id, uniprot_id) for every protein annotated with one of go_ids, for terms on at most cap proteins
        (graph layers, app/layers.py)."""
        with self.driver.session() as s:
            return [(r["go_id"], r["uniprot_id"]) for r in s.run(
                "MATCH (g:GOTerm) WHERE g.go_id IN $ids AND g.protein_count <= $cap "
                "MATCH (p:Protein)-[:HAS_GO_TERM]->(g) RETURN g.go_id AS go_id, p.uniprot_id AS uniprot_id",
                ids=go_ids, cap=cap)]

    def kegg_rows(self, ids):
        if not self.kegg:
            return []
        with self.driver.session() as s:
            return [tuple(r.values()) for r in s.run(KEGG_ROWS, ids=ids)]

    def query_kegg(self, matches):
        return rank_kegg(matches, self.kegg_rows([m["uniprot_id"] for m in matches]))

    def _load_hierarchy(self):
        with self.driver.session() as s:
            terms = s.run("""MATCH (g:GOTerm) RETURN g.go_id AS go_id, g.name AS name, g.namespace AS namespace,
                g.protein_count AS protein_count, coalesce(g.propagated_count, g.protein_count) AS propagated_count,
                coalesce(g.obsolete, false) AS obsolete, g.definition AS definition""").data()
            links = [tuple(r.values()) for r in s.run(
                "MATCH (c:GOTerm)-[r:IS_A|PART_OF|REPLACED_BY]->(p:GOTerm) RETURN c.go_id, p.go_id, type(r)")]
        return GoHierarchy(terms, links)

    # --- explorer (app/explore.py) ---
    def _data(self, cypher, **params):
        with self.driver.session() as s:
            return s.run(cypher, **params).data()

    def counts(self):
        r = self._data("""
            CALL () { MATCH (p:Protein) RETURN count(p) AS proteins }
            CALL () { MATCH (g:GOTerm) WHERE g.protein_count > 0 RETURN count(g) AS go_terms }
            CALL () { MATCH ()-[h:HAS_GO_TERM]->() RETURN count(h) AS edges }
            CALL () { MATCH (pa:Paper) RETURN count(pa) AS papers }
            CALL () { MATCH ()-[s:SUPPORTS]->() RETURN count(s) AS supports }
            RETURN proteins, go_terms, edges, papers, supports""")[0]
        if self.hierarchy:
            r = {**r, "go_links": self.hierarchy.links, "go_terms_all": len(self.hierarchy.info)}
        if self.kegg:
            r = {**r, **self._data("""
                CALL () { MATCH (k:KO) RETURN count(k) AS kos }
                CALL () { MATCH (m:Pathway) RETURN count(m) AS pathways }
                CALL () { MATCH ()-[r:IN_ORTHOLOG]->() RETURN count(r) AS ko_links }
                CALL () { MATCH ()-[r:IN_PATHWAY]->() RETURN count(r) AS pathway_links }
                CALL () { MATCH ()-[r:IN_ORTHOLOG {source: 'kofam'}]->() RETURN count(r) AS predicted_links,
                          count(CASE WHEN r.low_confidence THEN 1 END) AS low_confidence_links }
                RETURN kos, pathways, ko_links, pathway_links, predicted_links, low_confidence_links""")[0]}
        return dict(r)

    def namespaces(self):
        return [(r["ns"], r["n"], r["e"]) for r in self._data(
            "MATCH (g:GOTerm) WHERE g.protein_count > 0 "
            "RETURN g.namespace AS ns, count(g) AS n, sum(g.protein_count) AS e ORDER BY ns")]

    def top_terms(self, ns, limit):
        return [r["t"] for r in self._data(
            f"MATCH (g:GOTerm) WHERE $ns IS NULL OR g.namespace = $ns "
            f"RETURN {TERM} AS t ORDER BY g.protein_count DESC, g.go_id LIMIT $n", ns=ns, n=limit)]

    def term_pairs(self, go_ids):
        return [(r["a"], r["b"], r["n"]) for r in self._data("""
            MATCH (a:GOTerm) WHERE a.go_id IN $ids
            MATCH (a)<-[:HAS_GO_TERM]-(:Protein)-[:HAS_GO_TERM]->(b:GOTerm)
            WHERE b.go_id IN $ids AND a.go_id < b.go_id
            RETURN a.go_id AS a, b.go_id AS b, count(*) AS n""", ids=list(go_ids))]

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

    def term_papers(self, go_id, limit):
        return [(r["pmid"], r["uniprot_id"], r["evidence"]) for r in self._data("""
            MATCH (pa:Paper)-[s:SUPPORTS]->(:GOTerm {go_id: $id})
            RETURN toInteger(pa.pmid) AS pmid, s.uniprot_id AS uniprot_id, s.evidence AS evidence
            ORDER BY pmid DESC, uniprot_id LIMIT $n""", id=go_id, n=limit)]

    def term_paper_count(self, go_id):
        return self._data("MATCH (pa:Paper)-[:SUPPORTS]->(:GOTerm {go_id: $id}) RETURN count(DISTINCT pa) AS n",
                          id=go_id)[0]["n"]

    def protein_papers(self, acc):
        return [(g, p, e) for g, _, p, e in self.papers([acc])]

    def term_paper_links(self, go_ids):
        """(pmid, go_id, proteins) for every paper supporting any of the given terms."""
        return [(r["pmid"], r["go_id"], r["n"]) for r in self._data("""
            MATCH (pa:Paper)-[s:SUPPORTS]->(g:GOTerm) WHERE g.go_id IN $ids
            RETURN toInteger(pa.pmid) AS pmid, g.go_id AS go_id, count(s) AS n""", ids=list(go_ids))]

    def paper(self, pmid):
        return [(r["t"], r["uniprot_id"], r["evidence"]) for r in self._data(f"""
            MATCH (:Paper {{pmid: $pmid}})-[s:SUPPORTS]->(g:GOTerm)
            RETURN {TERM} AS t, s.uniprot_id AS uniprot_id, s.evidence AS evidence
            ORDER BY g.namespace, g.go_id, uniprot_id""", pmid=str(pmid))]

    # KEGG
    def find_kos(self, prefix, limit):
        if not self.kegg:
            return []
        return [r["k"] for r in self._data(
            f"MATCH (k:KO) WHERE k.ko_id STARTS WITH $q RETURN {KO} AS k ORDER BY k.ko LIMIT $n", q=prefix, n=limit)]

    def find_pathways(self, text, limit):
        if not self.kegg:
            return []
        return [r["m"] for r in self._data(
            f"MATCH (m:Pathway) WHERE m.map_id STARTS WITH toLower($q) OR toLower(m.name) CONTAINS toLower($q) "
            f"RETURN {PW} AS m ORDER BY m.protein_count DESC, m.map_id LIMIT $n", q=text, n=limit)]

    def ko(self, ko):
        if not self.kegg:
            return None, []
        r = self._data(f"""MATCH (k:KO {{ko_id: $id}}) OPTIONAL MATCH (k)-[:IN_PATHWAY]->(m:Pathway)
            RETURN {KO} AS k, collect(CASE WHEN m IS NULL THEN NULL ELSE {PW} END) AS pathways""", id=ko)
        return (r[0]["k"], r[0]["pathways"]) if r else (None, [])

    def ko_proteins(self, ko, offset, limit):
        return [{**r["p"], "link": LINKS[r["l"]], "score": r["score"]} for r in self._data(f"""
            MATCH (:KO {{ko_id: $id}})<-[r:IN_ORTHOLOG]-(p:Protein)
            RETURN {PROTEIN} AS p, {LINK_CYPHER} AS l, r.score AS score
            ORDER BY p.uniprot_id SKIP $o LIMIT $n""", id=ko, o=offset, n=limit)]

    def pathway(self, map_id):
        if not self.kegg:
            return None
        r = self._data(f"MATCH (m:Pathway {{map_id: $id}}) RETURN {PW} AS m", id=map_id)
        return r[0]["m"] if r else None

    def pathway_kos(self, map_id):
        return [r["k"] for r in self._data(f"""
            MATCH (k:KO)-[:IN_PATHWAY]->(:Pathway {{map_id: $id}}) WHERE k.protein_count > 0
            RETURN {KO} AS k ORDER BY k.protein_count DESC, k.ko""", id=map_id)]

    def pathway_proteins(self, map_id, offset, limit):
        return [{**r["p"], "link": LINKS[r["l"]]} for r in self._data(f"""
            MATCH (:Pathway {{map_id: $id}})<-[:IN_PATHWAY]-(:KO)<-[r:IN_ORTHOLOG]-(p:Protein)
            WITH p, min({LINK_CYPHER}) AS l RETURN {PROTEIN} AS p, l ORDER BY p.uniprot_id SKIP $o LIMIT $n""",
            id=map_id, o=offset, n=limit)]

    def pathway_terms(self, map_id):
        return [(r["t"], r["shared"], r["jaccard"]) for r in self._data(f"""
            MATCH (:Pathway {{map_id: $id}})-[a:ASSOCIATED_WITH]->(g:GOTerm)
            RETURN {TERM} AS t, a.shared AS shared, a.jaccard AS jaccard ORDER BY jaccard DESC, g.go_id""", id=map_id)]

    def term_pathways(self, go_id):
        if not self.kegg:
            return []
        return [(r["m"], r["shared"], r["jaccard"]) for r in self._data(f"""
            MATCH (m:Pathway)-[a:ASSOCIATED_WITH]->(:GOTerm {{go_id: $id}})
            RETURN {PW} AS m, a.shared AS shared, a.jaccard AS jaccard ORDER BY jaccard DESC, m.map_id""", id=go_id)]

    def term_pathway_links(self, go_ids):
        """(pathway, go_id, shared, jaccard) for every association with any of the given terms."""
        if not self.kegg:
            return []
        return [(r["m"], r["go_id"], r["shared"], r["jaccard"]) for r in self._data(f"""
            MATCH (m:Pathway)-[a:ASSOCIATED_WITH]->(g:GOTerm) WHERE g.go_id IN $ids
            RETURN {PW} AS m, g.go_id AS go_id, a.shared AS shared, a.jaccard AS jaccard""", ids=list(go_ids))]


class SqliteGraph:
    name = "SQLite"

    def __init__(self):
        self.path = settings.kg_sqlite
        self.error = None
        self.ready = False
        self.literature = False
        self.kegg = False
        self.hierarchy = None

    def connect(self):
        try:
            if not Path(self.path).is_file():
                raise FileNotFoundError(self.path)
            with self._db() as db:
                db.execute("SELECT 1 FROM has_go_term LIMIT 1").fetchone()
                # graphs built before the literature was added have no supports table
                self.literature = db.execute(
                    "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'supports'").fetchone() is not None
                # and graphs built before the GO hierarchy have no go_parent links
                linked = db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'go_parent'").fetchone()
                linked = linked and db.execute("SELECT 1 FROM go_parent LIMIT 1").fetchone()
            self.hierarchy = self._load_hierarchy() if linked else None
            # KEGG lives in its own file (local use only), attached to every connection when present
            self.kegg = Path(settings.kegg_sqlite).is_file()
            if self.kegg:
                try:
                    with self._db() as db:
                        db.execute("SELECT source, low_confidence FROM kegg.protein_ko LIMIT 1").fetchone()
                        db.execute("SELECT predicted_count, f_measure FROM kegg.kos LIMIT 1").fetchone()
                except sqlite3.Error as e:
                    self.kegg = False
                    log.error("KEGG layer %s unusable, continuing without it: %s (a kegg.sqlite built before the "
                              "KofamScan predictions: rebuild it with scripts/build_kegg_sqlite.py)", settings.kegg_sqlite, e)
            self.ready, self.error = True, None
        except Exception as e:
            self.ready, self.error = False, f"{type(e).__name__}: {e}"
            log.error("SQLite knowledge graph unavailable: %s", self.error)

    def _db(self):
        db = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True)
        if self.kegg:
            db.execute("ATTACH DATABASE ? AS kegg", (f"file:{settings.kegg_sqlite}?mode=ro",))
        return db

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

    def papers(self, ids):
        if not self.literature:
            return []
        with self._db() as db:
            return db.execute(f"""SELECT g.go_id, s.uniprot_id, s.pmid, s.evidence FROM supports s
                JOIN go_terms g ON g.id = s.term WHERE s.uniprot_id IN ({",".join("?" * len(ids))})""", ids).fetchall()

    def query(self, matches):
        ids = [m["uniprot_id"] for m in matches]
        return rank(matches, self.rows(ids), self.papers(ids))

    def term_members(self, go_ids, cap):
        """(go_id, uniprot_id) for every protein annotated with one of go_ids, for terms on at most cap proteins
        (graph layers, app/layers.py)."""
        with self._db() as db:
            return db.execute(f"""SELECT g.go_id, h.uniprot_id FROM go_terms g JOIN has_go_term h ON h.term = g.id
                WHERE g.go_id IN ({",".join("?" * len(go_ids))}) AND g.protein_count <= ?""", [*go_ids, cap]).fetchall()

    def kegg_rows(self, ids):
        if not self.kegg:
            return []
        with self._db() as db:
            return db.execute(KEGG_SQL.format(",".join("?" * len(ids))), ids).fetchall()

    def query_kegg(self, matches):
        return rank_kegg(matches, self.kegg_rows([m["uniprot_id"] for m in matches]))

    def _load_hierarchy(self):
        with self._db() as db:
            # graphs built before the definitions were added have no definition column
            has_def = any(r[1] == "definition" for r in db.execute("PRAGMA table_info(go_terms)"))
            terms = [{"go_id": g, "name": n, "namespace": ns, "protein_count": c, "propagated_count": pc,
                      "obsolete": bool(o), "definition": d} for g, n, ns, c, pc, o, d in db.execute(
                "SELECT go_id, name, namespace, protein_count, coalesce(propagated_count, protein_count), "
                f"coalesce(obsolete, 0), {'definition' if has_def else 'NULL'} FROM go_terms")]
            links = db.execute("""SELECT c.go_id, p.go_id, l.rel FROM go_parent l
                JOIN go_terms c ON c.id = l.child JOIN go_terms p ON p.id = l.parent""").fetchall()
        return GoHierarchy(terms, links)

    # --- explorer (app/explore.py) ---
    def _all(self, sql, args=()):
        with self._db() as db:
            return db.execute(sql, args).fetchall()

    def counts(self):
        meta = dict(self._all("SELECT key, value FROM meta"))
        return {"proteins": int(meta["count_proteins"]), "go_terms": int(meta["count_go_terms"]),
                "edges": int(meta["count_has_go_term"]), "papers": int(meta.get("count_papers", 0)),
                "supports": int(meta.get("count_supports", 0)), **self._kegg_counts(),
                **({"go_links": self.hierarchy.links, "go_terms_all": len(self.hierarchy.info)} if self.hierarchy else {})}

    def _kegg_counts(self):
        if not self.kegg:
            return {}
        meta = dict(self._all("SELECT key, value FROM kegg.meta"))
        return {"kos": int(meta["count_kos"]), "pathways": int(meta["count_pathways"]),
                "ko_links": int(meta["count_protein_ko"]), "pathway_links": int(meta["count_ko_pathway"]),
                "predicted_links": int(meta.get("count_predicted", 0)),
                "low_confidence_links": int(meta.get("count_low_confidence", 0))}

    def namespaces(self):
        return self._all("SELECT namespace, count(*), sum(protein_count) FROM go_terms WHERE protein_count > 0 "
                         "GROUP BY namespace ORDER BY namespace")

    def top_terms(self, ns, limit):
        return [_term(r) for r in self._all(
            f"SELECT {T} FROM go_terms g WHERE ?1 IS NULL OR namespace = ?1 ORDER BY protein_count DESC, go_id LIMIT ?2",
            (ns, limit))]

    def term_pairs(self, go_ids):
        """(go_id a, go_id b, proteins carrying both) for every pair of the given terms, a < b."""
        marks = ",".join("?" * len(go_ids))
        return self._all(f"""
            WITH sel(id, go_id) AS (SELECT id, go_id FROM go_terms WHERE go_id IN ({marks}))
            SELECT sa.go_id, sb.go_id, count(*) FROM has_go_term a JOIN sel sa ON sa.id = a.term
            JOIN has_go_term b ON b.uniprot_id = a.uniprot_id JOIN sel sb ON sb.id = b.term AND sb.go_id > sa.go_id
            GROUP BY sa.go_id, sb.go_id""", list(go_ids))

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

    def term_papers(self, go_id, limit):
        if not self.literature:
            return []
        return self._all("""SELECT s.pmid, s.uniprot_id, s.evidence FROM go_terms g JOIN supports s ON s.term = g.id
            WHERE g.go_id = ? ORDER BY s.pmid DESC, s.uniprot_id LIMIT ?""", (go_id, limit))

    def term_paper_count(self, go_id):
        if not self.literature:
            return 0
        return self._all("SELECT count(DISTINCT s.pmid) FROM go_terms g JOIN supports s ON s.term = g.id WHERE g.go_id = ?",
                         (go_id,))[0][0]

    def protein_papers(self, acc):
        return [(g, p, e) for g, _, p, e in self.papers([acc])]

    def term_paper_links(self, go_ids):
        if not self.literature:
            return []
        return self._all(f"""SELECT s.pmid, g.go_id, count(*) FROM go_terms g JOIN supports s ON s.term = g.id
            WHERE g.go_id IN ({",".join("?" * len(go_ids))}) GROUP BY s.pmid, g.go_id""", list(go_ids))

    def paper(self, pmid):
        if not self.literature:
            return []
        return [(_term(r), r[4], r[5]) for r in self._all(f"""
            SELECT {T}, s.uniprot_id, s.evidence FROM supports s JOIN go_terms g ON g.id = s.term
            WHERE s.pmid = ? ORDER BY g.namespace, g.go_id, s.uniprot_id""", (int(pmid),))]

    # KEGG
    def find_kos(self, prefix, limit):
        if not self.kegg:
            return []
        return [_ko(r) for r in self._all(f"SELECT {K} FROM kegg.kos k WHERE ko >= ? AND ko < ? ORDER BY ko LIMIT ?",
                                          (prefix, prefix + "~", limit))]

    def find_pathways(self, text, limit):
        if not self.kegg:
            return []
        like = "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        return [_pathway(r) for r in self._all(
            f"SELECT {M} FROM kegg.pathways m WHERE map_id LIKE ? ESCAPE '\\' OR name LIKE ? ESCAPE '\\' "
            f"ORDER BY protein_count DESC, map_id LIMIT ?", (text.lower().replace("%", "") + "%", like, limit))]

    def ko(self, ko):
        if not self.kegg:
            return None, []
        rows = self._all(f"SELECT {K} FROM kegg.kos k WHERE ko = ?", (ko,))
        if not rows:
            return None, []
        maps = self._all(f"SELECT {M} FROM kegg.ko_pathway kp JOIN kegg.pathways m ON m.map_id = kp.map_id WHERE kp.ko = ?",
                         (ko,))
        return _ko(rows[0]), [_pathway(r) for r in maps]

    def ko_proteins(self, ko, offset, limit):
        return [{**_protein(r), "link": LINKS[r[3]], "score": r[4]} for r in self._all(f"""
            SELECT {P}, {LINK_SQL}, pk.score FROM kegg.protein_ko pk JOIN proteins p ON p.uniprot_id = pk.uniprot_id
            WHERE pk.ko = ? ORDER BY pk.uniprot_id LIMIT ? OFFSET ?""", (ko, limit, offset))]

    def pathway(self, map_id):
        if not self.kegg:
            return None
        rows = self._all(f"SELECT {M} FROM kegg.pathways m WHERE map_id = ?", (map_id,))
        return _pathway(rows[0]) if rows else None

    def pathway_kos(self, map_id):
        return [_ko(r) for r in self._all(f"""
            SELECT {K} FROM kegg.ko_pathway kp JOIN kegg.kos k ON k.ko = kp.ko
            WHERE kp.map_id = ? AND k.protein_count > 0 ORDER BY k.protein_count DESC, k.ko""", (map_id,))]

    def pathway_proteins(self, map_id, offset, limit):
        return [{**_protein(r), "link": LINKS[r[3]]} for r in self._all(f"""
            SELECT {P}, l FROM proteins p JOIN (
                SELECT pk.uniprot_id, min({LINK_SQL}) AS l FROM kegg.ko_pathway kp JOIN kegg.protein_ko pk ON pk.ko = kp.ko
                WHERE kp.map_id = ? GROUP BY pk.uniprot_id) s ON s.uniprot_id = p.uniprot_id
            ORDER BY p.uniprot_id LIMIT ? OFFSET ?""", (map_id, limit, offset))]

    def pathway_terms(self, map_id):
        return [(_term(r), r[4], r[5]) for r in self._all(f"""
            SELECT {T}, a.shared, a.jaccard FROM kegg.pathway_go a JOIN go_terms g ON g.go_id = a.go_id
            WHERE a.map_id = ? ORDER BY a.jaccard DESC, g.go_id""", (map_id,))]

    def term_pathways(self, go_id):
        if not self.kegg:
            return []
        return [(_pathway(r), r[7], r[8]) for r in self._all(f"""
            SELECT {M}, a.shared, a.jaccard FROM kegg.pathway_go a JOIN kegg.pathways m ON m.map_id = a.map_id
            WHERE a.go_id = ? ORDER BY a.jaccard DESC, m.map_id""", (go_id,))]

    def term_pathway_links(self, go_ids):
        if not self.kegg:
            return []
        return [(_pathway(r), r[7], r[8], r[9]) for r in self._all(f"""
            SELECT {M}, a.go_id, a.shared, a.jaccard FROM kegg.pathway_go a JOIN kegg.pathways m ON m.map_id = a.map_id
            WHERE a.go_id IN ({",".join("?" * len(go_ids))})""", list(go_ids))]


def rank(matches, rows, papers=()):
    """matches: [{rank, uniprot_id, similarity}] -> (found, missing, ranked GO terms).

    papers: (go_id, uniprot_id, pmid, evidence) SUPPORTS edges of the matched proteins; each term
    keeps those of its supporting proteins as term["papers"].
    """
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

    for go_id, acc, pmid, evidence in papers:
        if go_id in terms:
            terms[go_id].setdefault("papers", []).append({"pmid": str(pmid), "uniprot_id": acc, "evidence": evidence})

    ranked = []
    for t in terms.values():
        t["max_faiss_similarity"] = max(p["similarity"] for p in t["supporting_proteins"])
        t.setdefault("papers", [])
        ranked.append(t)
    ranked.sort(key=lambda t: (-t["support"], -t["max_faiss_similarity"], t["go_id"]))
    return found, missing, ranked


def rank_kegg(matches, rows):
    """matches + KEGG_ROWS rows (uniprot_id, ko, ko_name, map_id, name, category, subcategory, size, source,
    score, threshold, f_measure, low_confidence) -> (KOs, pathways), each ranked like GO terms: support =
    number of retrieved proteins in the KO or pathway, ties broken by the highest FAISS similarity among
    them, then (pathways) by size, smallest first: one KO often sits in dozens of pathways, and the smaller
    ones say more about it. Overview maps are left out.

    Predicted links count like KEGG's and are flagged: each supporting protein has its best `link` in
    ("kegg", "predicted" or "low"), each KO or pathway `predicted` (supporting proteins that reach it only
    through KofamScan predictions) and `low_confidence` (only through low-confidence ones), and a KO the
    `f_measure` of its KOfam profile when it was predicted for any of them."""
    by_id = {m["uniprot_id"]: m for m in matches}
    kos, pathways = {}, {}

    def vote(table, key, entry, m, level):
        e = table.setdefault(key, {**entry, "supporting_proteins": {}, "links": set()})
        p = e["supporting_proteins"].setdefault(m["uniprot_id"], {
            "uniprot_id": m["uniprot_id"], "similarity": m["similarity"], "rank": m["rank"], "link": level})
        p["link"] = min(p["link"], level)
        return e

    for acc, ko, ko_name, map_id, name, category, subcategory, size, source, _, _, f_measure, low in rows:
        m, level = by_id[acc], link(source, low)
        k = vote(kos, ko, {"ko": ko, "name": ko_name, "f_measure": None}, m, level)
        if level:
            k["f_measure"] = f_measure
        if map_id and subcategory != OVERVIEW:
            k["links"].add(map_id)
            vote(pathways, map_id, {"map_id": map_id, "name": name, "category": category,
                                    "subcategory": subcategory, "protein_count": size}, m, level)["links"].add(ko)

    def ranked(table, key, extra):
        out = []
        for e in table.values():
            sp = sorted(e.pop("supporting_proteins").values(), key=lambda p: p["rank"])
            for p in sp:
                p["link"] = LINKS[p["link"]]
            e.update(support=len(sp), supporting_proteins=sp, max_faiss_similarity=max(p["similarity"] for p in sp),
                     predicted=sum(p["link"] != "kegg" for p in sp), low_confidence=sum(p["link"] == "low" for p in sp))
            e[extra] = sorted(e.pop("links"))      # a KO's pathways, a pathway's KOs
            out.append(e)
        out.sort(key=lambda e: (-e["support"], -e["max_faiss_similarity"], e.get("protein_count", 0), e[key]))
        return out

    return ranked(kos, "ko", "pathways"), ranked(pathways, "map_id", "kos")


def definition(go_id):
    """A GO term's definition (go-basic.obo), or None when the graph has no hierarchy or definitions."""
    return kg.hierarchy.definition(go_id) if kg.hierarchy else None


kg = SqliteGraph() if settings.kg_backend == "sqlite" else Neo4jGraph()
