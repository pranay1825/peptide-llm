#!/usr/bin/env python3
"""Build kg.sqlite: the global Protein -> GO knowledge graph (with its literature) as one SQLite file.

Same content as the Neo4j database (built from the same neo4j_import CSVs), so
the app can run without a Neo4j server (KG_BACKEND=sqlite), e.g. on a
Hugging Face Space.

  python scripts/build_kg_sqlite.py ../knowledge_graph_global/neo4j_import data/kg.sqlite

If neo4j_import/supports.csv exists (knowledge_graph_global/add_literature.py), the papers behind
each GO annotation go in too: supports(term, uniprot_id, pmid, evidence) is the SQLite form of
(:Paper {pmid})-[:SUPPORTS {uniprot_id, evidence}]->(:GOTerm).

If neo4j_import/go_parents.csv exists (knowledge_graph_global/add_go_hierarchy.py), the GO hierarchy
goes in too: go_parent(child, parent, rel) is the SQLite form of (:GOTerm)-[:IS_A|PART_OF]->(:GOTerm),
the ancestor-only terms join go_terms with protein_count 0, and every term gets propagated_count
(proteins annotated with it or a more specific term), obsolete and its definition from go-basic.obo.
"""

import csv
import sqlite3
import sys
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE proteins (uniprot_id TEXT PRIMARY KEY, sequence_length INTEGER, go_count INTEGER) WITHOUT ROWID;
CREATE TABLE go_terms (id INTEGER PRIMARY KEY, go_id TEXT UNIQUE, name TEXT, namespace TEXT, protein_count INTEGER,
                       propagated_count INTEGER, obsolete INTEGER, definition TEXT);
CREATE TABLE go_parent (child INTEGER, parent INTEGER, rel TEXT, PRIMARY KEY (child, parent, rel)) WITHOUT ROWID;
CREATE TABLE has_go_term (uniprot_id TEXT, term INTEGER, PRIMARY KEY (uniprot_id, term)) WITHOUT ROWID;
CREATE TABLE supports (term INTEGER, uniprot_id TEXT, pmid INTEGER, evidence TEXT,
                       PRIMARY KEY (term, uniprot_id, pmid)) WITHOUT ROWID;
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
"""


def rows(path):
    with open(path, newline="", encoding="utf-8") as f:
        r = csv.reader(f)
        next(r)
        yield from r


def main(src, out):
    src, out = Path(src), Path(out)
    tmp = out.with_suffix(".building")
    tmp.unlink(missing_ok=True)
    db = sqlite3.connect(tmp)
    db.executescript("PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF;" + SCHEMA)
    t0 = time.time()

    term_id = {}
    for i, (go_id, name, ns, count, _label) in enumerate(rows(src / "go_terms.csv"), 1):
        term_id[go_id] = i
        db.execute("INSERT INTO go_terms (id, go_id, name, namespace, protein_count) VALUES (?,?,?,?,?)",
                   (i, go_id, name, ns, int(count)))
    db.executemany("INSERT INTO proteins VALUES (?,?,?)",
                   ((u, int(n), int(g)) for u, n, g, _label in rows(src / "proteins.csv")))
    db.executemany("INSERT OR IGNORE INTO has_go_term VALUES (?,?)",
                   ((r[0], term_id[r[1]]) for r in rows(src / "has_go_term.csv")))

    # term -> proteins lookups (knowledge-graph explorer); the index also holds uniprot_id, so
    # a term's proteins come out sorted by accession
    db.execute("CREATE INDEX has_go_term_by_term ON has_go_term (term)")

    # literature: a paper's GO terms (explorer) and a protein's papers
    if (src / "supports.csv").is_file():
        db.executemany("INSERT OR IGNORE INTO supports VALUES (?,?,?,?)",
                       ((term_id[go], acc, int(pmid), code)
                        for pmid, go, _type, acc, code in rows(src / "supports.csv") if go in term_id))
        db.execute("CREATE INDEX supports_by_pmid ON supports (pmid)")
        db.execute("CREATE INDEX supports_by_protein ON supports (uniprot_id)")

    # GO hierarchy: ancestor-only terms, child -> parent links, propagated counts
    if (src / "go_parents.csv").is_file():
        for i, (go_id, name, ns, count, _label) in enumerate(rows(src / "go_ancestor_terms.csv"), len(term_id) + 1):
            term_id[go_id] = i
            db.execute("INSERT INTO go_terms (id, go_id, name, namespace, protein_count) VALUES (?,?,?,?,?)",
                       (i, go_id, name, ns, int(count)))
        db.executemany("INSERT INTO go_parent VALUES (?,?,?)",
                       ((term_id[c], term_id[p], rel) for c, p, rel in rows(src / "go_parents.csv")))
        # go_term_stats.csv from before the definitions has three columns
        db.executemany("UPDATE go_terms SET propagated_count = ?, obsolete = ?, definition = ? WHERE go_id = ?",
                       ((int(r[1]), int(r[2] == "true"), (r[3:] or [None])[0] or None, r[0])
                        for r in rows(src / "go_term_stats.csv")))
        db.execute("CREATE INDEX go_parent_by_parent ON go_parent (parent)")

    counts = {t: db.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
              for t in ("proteins", "go_terms", "has_go_term", "supports", "go_parent")}
    # go_terms counts the annotated terms; go_terms_all adds the ancestor-only ones
    counts["go_terms_all"] = counts["go_terms"]
    counts["go_terms"] = db.execute("SELECT count(*) FROM go_terms WHERE protein_count > 0").fetchone()[0]
    counts["papers"] = db.execute("SELECT count(DISTINCT pmid) FROM supports").fetchone()[0]
    db.executemany("INSERT INTO meta VALUES (?,?)",
                   [("source", "global-knowledge-graph neo4j_import CSVs (step 7; literature from add_literature.py, "
                               "GO hierarchy from add_go_hierarchy.py)"),
                    *((f"count_{k}", str(v)) for k, v in counts.items())])
    db.commit()
    db.execute("VACUUM")
    db.close()
    tmp.replace(out)
    print(f"{out}: {counts} in {time.time() - t0:.0f}s, {out.stat().st_size / 1e6:.0f} MB")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(*sys.argv[1:])
