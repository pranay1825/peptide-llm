#!/usr/bin/env python3
import argparse,json,networkx as nx

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--graph",default="knowledge_graph/knowledge_graph.graphml")
    p.add_argument("--ids"); p.add_argument("--id_file")
    p.add_argument("--top_go",type=int,default=20)
    p.add_argument("--output",default="kg_query_results.json")
    a=p.parse_args()
    ids=[]
    if a.ids: ids += [x.strip() for x in a.ids.split(",") if x.strip()]
    if a.id_file:
        ids += [x.strip().split()[0] for x in open(a.id_file) if x.strip()]
    ids=list(dict.fromkeys(ids))
    G=nx.read_graphml(a.graph)
    counts={}
    pmids=set()
    for acc in ids:
        pn="UniProt:"+acc
        if pn not in G: continue
        for _,t,d in G.out_edges(pn,data=True):
            rel=d.get("relation")
            if rel=="HAS_GO_TERM":
                counts.setdefault(t,{"go_id":t.replace("GO:","",1),"support_count":0,
                                     "supporting_proteins":[],"evidence":[]})
                counts[t]["support_count"]+=1
                counts[t]["supporting_proteins"].append(acc)
                if d.get("evidence"): counts[t]["evidence"].append(d["evidence"])
            elif rel=="DESCRIBED_IN": pmids.add(t.replace("PMID:","",1))
    ranked=sorted(counts.values(),key=lambda x:(-x["support_count"],x["go_id"]))[:a.top_go]
    for x in ranked:
        attrs=G.nodes.get("GO:"+x["go_id"],{})
        x["term"]=attrs.get("term"); x["aspect"]=attrs.get("aspect")
    out={"retrieved_uniprot_ids":ids,"candidate_go_terms":ranked,
         "supporting_pubmed_ids":sorted(pmids)}
    json.dump(out,open(a.output,"w"),indent=2)
    print("\nCandidate GO terms:")
    for i,x in enumerate(ranked,1):
        print(f"{i:2}. {x['go_id']:<15} {str(x.get('term') or '')[:45]:<45} support={x['support_count']}")
    print("\nPubMed IDs:",len(pmids))
    print("Output:",a.output)

if __name__=="__main__": main()
