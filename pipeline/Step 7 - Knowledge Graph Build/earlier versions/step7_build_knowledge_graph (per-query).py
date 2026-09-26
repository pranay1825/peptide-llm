#!/usr/bin/env python3
import argparse, json, os
import networkx as nx

def load_json(path):
    with open(path, 'r', encoding='utf-8') as f:
        return json.load(f)

def add_node(G, node_id, node_type, **attrs):
    if not node_id: return
    attrs['node_type'] = node_type
    G.add_node(str(node_id), **attrs)

def main():
    p = argparse.ArgumentParser()
    p.add_argument('--input', default='literature_data/retrieval_bundle.json')
    p.add_argument('--output_dir', default='knowledge_graph')
    args = p.parse_args()
    if not os.path.exists(args.input):
        raise FileNotFoundError(f'Input file not found: {args.input}')
    bundle = load_json(args.input)
    G = nx.MultiDiGraph()
    proteins = bundle.get('proteins', [])
    pubmed_records = bundle.get('pubmed_records', [])

    for protein in proteins:
        uid = protein.get('uniprot_id') or protein.get('primaryAccession') or protein.get('accession')
        if not uid: continue
        uid = str(uid)
        add_node(G, uid, 'protein', protein_name=protein.get('protein_name'), gene=protein.get('gene'), organism=protein.get('organism'))
        gene = protein.get('gene')
        if gene:
            gid = f'GENE:{gene}'; add_node(G, gid, 'gene', name=gene); G.add_edge(uid, gid, relation='HAS_GENE')
        organism = protein.get('organism')
        if organism:
            oid = f'ORGANISM:{organism}'; add_node(G, oid, 'organism', name=organism); G.add_edge(uid, oid, relation='HAS_ORGANISM')
        for go in protein.get('go_terms', []):
            if isinstance(go, str):
                go_id, go_name, evidence, source = go, None, None, None
            else:
                go_id = go.get('go_id') or go.get('id') or go.get('term')
                go_name, evidence, source = go.get('name'), go.get('evidence'), go.get('source')
            if not go_id: continue
            go_id = str(go_id)
            add_node(G, go_id, 'go_term', name=go_name)
            G.add_edge(uid, go_id, relation='HAS_GO_TERM', evidence=evidence, source=source)
        for pathway in protein.get('pathways', []):
            name = pathway if isinstance(pathway, str) else (pathway.get('name') or pathway.get('id') or pathway.get('pathway'))
            if not name: continue
            pid = f'PATHWAY:{name}'; add_node(G, pid, 'pathway', name=name); G.add_edge(uid, pid, relation='HAS_PATHWAY')
        for pmid in protein.get('pubmed_ids', []):
            pmid = str(pmid); pn = f'PMID:{pmid}'; add_node(G, pn, 'pubmed', pmid=pmid); G.add_edge(uid, pn, relation='DESCRIBED_IN')

    for rec in pubmed_records:
        pmid = rec.get('pmid')
        if not pmid: continue
        pmid = str(pmid); pn = f'PMID:{pmid}'
        add_node(G, pn, 'pubmed', pmid=pmid, title=rec.get('title'), abstract=rec.get('abstract'), journal=rec.get('journal'), year=rec.get('year'), doi=rec.get('doi'))

    os.makedirs(args.output_dir, exist_ok=True)
    graphml = os.path.join(args.output_dir, 'knowledge_graph.graphml')
    nodes_file = os.path.join(args.output_dir, 'nodes.json')
    edges_file = os.path.join(args.output_dir, 'edges.json')

    H = nx.MultiDiGraph()
    def clean(v):
        if v is None: return ''
        if isinstance(v, (list, dict)): return json.dumps(v, ensure_ascii=False)
        return str(v)
    for n, a in G.nodes(data=True): H.add_node(n, **{k: clean(v) for k,v in a.items()})
    for s,t,k,a in G.edges(keys=True, data=True): H.add_edge(s,t,key=k, **{x: clean(v) for x,v in a.items()})
    nx.write_graphml(H, graphml)
    with open(nodes_file, 'w', encoding='utf-8') as f: json.dump([{'id':n, **a} for n,a in G.nodes(data=True)], f, indent=2, ensure_ascii=False)
    with open(edges_file, 'w', encoding='utf-8') as f: json.dump([{'source':s,'target':t,'key':k,**a} for s,t,k,a in G.edges(keys=True,data=True)], f, indent=2, ensure_ascii=False)
    print('Knowledge graph created successfully.')
    print(f'Nodes : {G.number_of_nodes()}')
    print(f'Edges : {G.number_of_edges()}')
    print(f'GraphML: {graphml}')
    print(f'Nodes  : {nodes_file}')
    print(f'Edges  : {edges_file}')

if __name__ == '__main__': main()
