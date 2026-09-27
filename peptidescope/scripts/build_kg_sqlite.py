#!/usr/bin/env python3
"""Build kg.sqlite: the global Protein -> GO knowledge graph as one SQLite file.

Same content as the Neo4j database (built from the same neo4j_import CSVs), so
the app can run without a Neo4j server (KG_BACKEND=sqlite), e.g. on a
Hugging Face Space.

  python scripts/build_kg_sqlite.py ../knowledge_graph_global/neo4j_import data/kg.sqlite
"""

import csv
import sqlite3
import sys
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE proteins (uniprot_id TEXT PRIMARY KEY, sequence_length INTEGER, go_count INTEGER) WITHOUT ROWID;
CREATE TABLE go_terms (id INTEGER PRIMARY KEY, go_id TEXT UNIQUE, name TEXT, namespace TEXT, protein_count INTEGER);
CREATE TABLE has_go_term (uniprot_id TEXT, term INTEGER, PRIMARY KEY (uniprot_id, term)) WITHOUT ROWID;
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
        db.execute("INSERT INTO go_terms VALUES (?,?,?,?,?)", (i, go_id, name, ns, int(count)))
    db.executemany("INSERT INTO proteins VALUES (?,?,?)",
                   ((u, int(n), int(g)) for u, n, g, _label in rows(src / "proteins.csv")))
    db.executemany("INSERT OR IGNORE INTO has_go_term VALUES (?,?)",
                   ((r[0], term_id[r[1]]) for r in rows(src / "has_go_term.csv")))

    # term -> proteins lookups (knowledge-graph explorer); the index also holds uniprot_id, so
    # a term's proteins come out sorted by accession
    db.execute("CREATE INDEX has_go_term_by_term ON has_go_term (term)")

    counts = {t: db.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
              for t in ("proteins", "go_terms", "has_go_term")}
    db.executemany("INSERT INTO meta VALUES (?,?)",
                   [("source", "global-knowledge-graph neo4j_import CSVs (step 7)"),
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
