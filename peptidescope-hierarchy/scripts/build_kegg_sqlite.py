#!/usr/bin/env python3
"""Build kegg.sqlite: the KEGG layer of the knowledge graph (KO groups and pathways) as one SQLite file.

LOCAL USE ONLY. KEGG data may not be redistributed, so it is kept out of kg.sqlite (a public
release asset) in a file of its own. The app attaches it when KEGG_SQLITE points at it (default
data/kegg.sqlite); without it, everything works with KEGG left out.

  python scripts/build_kegg_sqlite.py ../knowledge_graph_global/kegg_import ~/peptide_models/kegg.sqlite

The CSVs come from knowledge_graph_global/add_kegg.py. Tables (the SQLite form of the Neo4j graph):
  protein_ko   (:Protein)-[:IN_ORTHOLOG]->(:KO)
  ko_pathway   (:KO)-[:IN_PATHWAY]->(:Pathway)
  pathway_go   (:Pathway)-[:ASSOCIATED_WITH {shared, jaccard}]->(:GOTerm)

When kegg_import/ also holds the KofamScan predictions (knowledge_graph_global/add_kofam_predictions.py,
kofam_*.csv), they are added: protein_ko rows with source 'kofam' and their score, threshold, the KO
profile's F-measure and low_confidence; KOs and pathways with predicted_count and low_confidence_count
(their protein_count then counts KEGG and predicted links). Move the kofam_*.csv files away to build
KEGG's links alone.
"""

import csv
import sqlite3
import sys
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE kos (ko TEXT PRIMARY KEY, name TEXT, protein_count INTEGER, predicted_count INTEGER DEFAULT 0,
                  low_confidence_count INTEGER DEFAULT 0, f_measure REAL) WITHOUT ROWID;
CREATE TABLE pathways (map_id TEXT PRIMARY KEY, name TEXT, category TEXT, subcategory TEXT,
                       protein_count INTEGER, predicted_count INTEGER DEFAULT 0,
                       low_confidence_count INTEGER DEFAULT 0) WITHOUT ROWID;
CREATE TABLE protein_ko (uniprot_id TEXT, ko TEXT, source TEXT DEFAULT 'kegg', score REAL, threshold REAL,
                         f_measure REAL, low_confidence INTEGER DEFAULT 0, PRIMARY KEY (uniprot_id, ko)) WITHOUT ROWID;
CREATE TABLE ko_pathway (ko TEXT, map_id TEXT, PRIMARY KEY (ko, map_id)) WITHOUT ROWID;
CREATE TABLE pathway_go (map_id TEXT, go_id TEXT, shared INTEGER, jaccard REAL,
                         PRIMARY KEY (map_id, go_id)) WITHOUT ROWID;
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
"""


def rows(path):
    with open(path, newline="", encoding="utf-8") as f:
        r = csv.reader(f)
        next(r)
        yield from r


def main(src, out):
    src, out = Path(src), Path(out).expanduser()
    kofam = (src / "kofam_in_ortholog.csv").is_file()
    tmp = out.with_suffix(".building")
    tmp.unlink(missing_ok=True)
    db = sqlite3.connect(tmp)
    db.executescript("PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF;" + SCHEMA)
    t0 = time.time()
    if kofam:
        db.executemany("INSERT INTO kos VALUES (?,?,?,?,?,?)",
                       ((k, n, int(c), int(p), int(lc), float(f) if f else None)
                        for k, n, c, p, lc, f, _ in rows(src / "kofam_kos.csv")))
        db.executemany("INSERT INTO pathways VALUES (?,?,?,?,?,?,?)",
                       ((m, n, a, b, int(c), int(p), int(lc)) for m, n, a, b, c, p, lc, _ in rows(src / "kofam_pathways.csv")))
    else:
        db.executemany("INSERT INTO kos (ko, name, protein_count) VALUES (?,?,?)",
                       ((k, n, int(c)) for k, n, c, _ in rows(src / "kos.csv")))
        db.executemany("INSERT INTO pathways (map_id, name, category, subcategory, protein_count) VALUES (?,?,?,?,?)",
                       ((m, n, a, b, int(c)) for m, n, a, b, c, _ in rows(src / "pathways.csv")))
    db.executemany("INSERT INTO protein_ko (uniprot_id, ko) VALUES (?,?)", ((a, k) for a, k, _ in rows(src / "in_ortholog.csv")))
    db.executemany("INSERT INTO ko_pathway VALUES (?,?)", ((k, m) for k, m, _ in rows(src / "in_pathway.csv")))
    if kofam:
        db.executemany("INSERT INTO protein_ko VALUES (?,?,?,?,?,?,?)",
                       ((a, k, s, float(sc), float(t), float(f), int(low == "true"))
                        for a, k, _, s, sc, t, f, low in rows(src / "kofam_in_ortholog.csv")))
        db.executemany("INSERT INTO ko_pathway VALUES (?,?)", ((k, m) for k, m, _ in rows(src / "kofam_in_pathway.csv")))
    db.executemany("INSERT INTO pathway_go VALUES (?,?,?,?)",
                   ((m, g, int(n), float(j)) for m, g, _, n, j in rows(src / "associated_with.csv")))
    db.execute("CREATE INDEX protein_ko_by_ko ON protein_ko (ko)")
    db.execute("CREATE INDEX ko_pathway_by_map ON ko_pathway (map_id)")
    db.execute("CREATE INDEX pathway_go_by_go ON pathway_go (go_id)")
    counts = {t: db.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
              for t in ("kos", "pathways", "protein_ko", "ko_pathway", "pathway_go")}
    counts["predicted"], counts["low_confidence"] = db.execute(
        "SELECT count(*), coalesce(sum(low_confidence), 0) FROM protein_ko WHERE source = 'kofam'").fetchone()
    source = "knowledge_graph_global/add_kegg.py (KEGG REST + UniProt KEGG cross-references)"
    if kofam:
        source += " + add_kofam_predictions.py (KofamScan, KOfam profiles; low confidence = profile F-measure < 0.7)"
    db.executemany("INSERT INTO meta VALUES (?,?)",
                   [("source", source + "; local use only"), *((f"count_{k}", str(v)) for k, v in counts.items())])
    db.commit()
    db.execute("VACUUM")
    db.close()
    tmp.replace(out)
    print(f"{out}: {counts} in {time.time() - t0:.0f}s, {out.stat().st_size / 1e6:.0f} MB")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(*sys.argv[1:])
