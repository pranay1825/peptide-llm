// Add the KofamScan-predicted KO groups (add_kofam_predictions.py output) to a Neo4j graph that already
// holds KEGG (load_kegg.cypher or setup_neo4j.sh). LOCAL USE ONLY: the predictions are KEGG data.
//   docker cp kegg_import/. neo4j-kg:/var/lib/neo4j/import/
//   docker exec -i neo4j-kg cypher-shell -u neo4j -p kgpassword123 < load_kofam_predictions.cypher
// (setup_neo4j.sh runs it after a full import when kegg_import/kofam_in_ortholog.csv exists.)
// Predicted links are IN_ORTHOLOG edges with source 'kofam'; KEGG's own carry no source. To take the
// predictions out again: MATCH ()-[r:IN_ORTHOLOG {source: 'kofam'}]->() DELETE r, then re-run load_kegg.cypher
// (which resets the counts) and remove the KOs left without proteins.

// every KO and pathway: counts over KEGG and predicted links; KOs only predicted proteins reach are added
LOAD CSV WITH HEADERS FROM 'file:///kofam_kos.csv' AS row
CALL (row) {
  MERGE (k:KO {ko_id: row.`ko_id:ID`})
  SET k.name = row.name, k.protein_count = toInteger(row.`protein_count:int`),
      k.predicted_count = toInteger(row.`predicted_count:int`),
      k.low_confidence_count = toInteger(row.`low_confidence_count:int`), k.f_measure = toFloat(row.`f_measure:float`)
} IN TRANSACTIONS OF 20000 ROWS;

LOAD CSV WITH HEADERS FROM 'file:///kofam_pathways.csv' AS row
CALL (row) {
  MERGE (m:Pathway {map_id: row.`map_id:ID`})
  SET m.name = row.name, m.category = row.category, m.subcategory = row.subcategory,
      m.protein_count = toInteger(row.`protein_count:int`), m.predicted_count = toInteger(row.`predicted_count:int`),
      m.low_confidence_count = toInteger(row.`low_confidence_count:int`)
} IN TRANSACTIONS OF 20000 ROWS;

LOAD CSV WITH HEADERS FROM 'file:///kofam_in_pathway.csv' AS row
CALL (row) {
  MATCH (k:KO {ko_id: row.`:START_ID`})
  MATCH (m:Pathway {map_id: row.`:END_ID`})
  MERGE (k)-[:IN_PATHWAY]->(m)
} IN TRANSACTIONS OF 20000 ROWS;

LOAD CSV WITH HEADERS FROM 'file:///kofam_in_ortholog.csv' AS row
CALL (row) {
  MATCH (p:Protein {uniprot_id: row.`:START_ID`})
  MATCH (k:KO {ko_id: row.`:END_ID`})
  MERGE (p)-[r:IN_ORTHOLOG]->(k)
  SET r.source = row.source, r.score = toFloat(row.`score:float`), r.threshold = toFloat(row.`threshold:float`),
      r.f_measure = toFloat(row.`f_measure:float`), r.low_confidence = row.`low_confidence:boolean` = 'true'
} IN TRANSACTIONS OF 20000 ROWS;

CALL () { MATCH (k:KO) RETURN count(k) AS kos }
CALL () { MATCH ()-[r:IN_ORTHOLOG]->() RETURN count(r) AS in_ortholog }
CALL () { MATCH ()-[r:IN_ORTHOLOG {source: 'kofam'}]->() RETURN count(r) AS predicted,
          sum(CASE WHEN r.low_confidence THEN 1 ELSE 0 END) AS low_confidence }
CALL () { MATCH ()-[r:IN_PATHWAY]->() RETURN count(r) AS in_pathway }
RETURN kos, in_ortholog, predicted, low_confidence, in_pathway;
