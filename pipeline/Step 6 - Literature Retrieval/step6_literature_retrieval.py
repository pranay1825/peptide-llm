#!/usr/bin/env python3
import argparse, json, os, time, urllib.parse, urllib.request
import xml.etree.ElementTree as ET

UNIPROT_URL = "https://rest.uniprot.org/uniprotkb/{}.json"
NCBI = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/"

def get_text(url):
    req = urllib.request.Request(url, headers={"User-Agent":"peptide-llm/1.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read().decode("utf-8", errors="replace")

def get_json(url):
    return json.loads(get_text(url))

def read_ids(a):
    ids=[]
    if a.ids:
        ids += [x.strip() for x in a.ids.split(",") if x.strip()]
    if a.id_file:
        with open(a.id_file) as f:
            ids += [x.strip().split()[0] for x in f if x.strip()]
    if a.results_file:
        data=json.load(open(a.results_file))
        records=data.get("results", data.get("matches", data)) if isinstance(data,dict) else data
        for r in records:
            if isinstance(r,str): ids.append(r)
            elif isinstance(r,dict):
                for k in ("uniprot_id","uniprot","accession","id"):
                    if r.get(k): ids.append(str(r[k])); break
    return list(dict.fromkeys(ids))

def uniprot_record(acc):
    d=get_json(UNIPROT_URL.format(urllib.parse.quote(acc)))
    props={}
    go=[]
    for x in d.get("uniProtKBCrossReferences",[]):
        if x.get("database")=="GO":
            p={z.get("key"):z.get("value") for z in x.get("properties",[])}
            go.append({"go_id":x.get("id"),"term":p.get("GoTerm"),
                       "aspect":p.get("GoAspect"),"evidence":p.get("GoEvidenceType")})
    pmids=[]
    for ref in d.get("references",[]):
        for x in ref.get("citation",{}).get("citationCrossReferences",[]):
            if x.get("database")=="PubMed" and x.get("id"): pmids.append(str(x["id"]))
    desc=d.get("proteinDescription",{}).get("recommendedName",{}).get("fullName",{}).get("value")
    genes=[]
    for g in d.get("genes",[]):
        for k in ("geneName","orderedLocusName","orfNames"):
            v=g.get(k)
            if isinstance(v,dict) and v.get("value"): genes.append(v["value"])
            elif isinstance(v,list):
                genes += [z["value"] for z in v if isinstance(z,dict) and z.get("value")]
    functions=[]; pathways=[]
    for c in d.get("comments",[]):
        vals=[x.get("value") for x in c.get("texts",[]) if x.get("value")]
        if c.get("commentType")=="FUNCTION": functions += vals
        if c.get("commentType")=="PATHWAY": pathways += vals
    return {
        "uniprot_id":acc, "primary_accession":d.get("primaryAccession"),
        "protein_name":desc, "gene_names":list(dict.fromkeys(genes)),
        "organism":d.get("organism",{}).get("scientificName"),
        "function":functions, "pathways":list(dict.fromkeys(pathways)),
        "go_terms":go, "pubmed_ids":list(dict.fromkeys(pmids))
    }

def pubmed(pmids,email):
    if not pmids: return []
    q=urllib.parse.urlencode({"db":"pubmed","id":",".join(pmids),
                              "retmode":"xml","email":email})
    root=ET.fromstring(get_text(NCBI+"efetch.fcgi?"+q))
    out=[]
    for a in root.findall(".//PubmedArticle"):
        pmid=a.findtext(".//PMID")
        title=a.findtext(".//ArticleTitle")
        abstract=" ".join("".join(x.itertext()).strip()
                          for x in a.findall(".//AbstractText"))
        journal=a.findtext(".//Journal/Title")
        year=a.findtext(".//PubDate/Year") or a.findtext(".//PubDate/MedlineDate")
        doi=None
        for x in a.findall(".//ArticleId"):
            if x.attrib.get("IdType")=="doi": doi=x.text
        out.append({"pmid":pmid,"title":title,"abstract":abstract or None,
                    "journal":journal,"year":year,"doi":doi})
    return out

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--ids"); p.add_argument("--id_file"); p.add_argument("--results_file")
    p.add_argument("--email",required=True)
    p.add_argument("--output_dir",default="literature_data")
    a=p.parse_args()
    ids=read_ids(a)
    if not ids: raise SystemExit("No UniProt IDs supplied.")
    os.makedirs(a.output_dir,exist_ok=True)
    proteins=[]; pmids=set()
    for n,acc in enumerate(ids,1):
        print(f"[{n}/{len(ids)}] {acc}")
        try:
            r=uniprot_record(acc); proteins.append(r); pmids.update(r["pubmed_ids"])
        except Exception as e:
            print("ERROR:",e); proteins.append({"uniprot_id":acc,"error":str(e),
                                                "go_terms":[],"pubmed_ids":[]})
        time.sleep(0.4)
    articles=[]
    pm=list(pmids)
    for i in range(0,len(pm),100):
        print(f"PubMed {i+1}-{min(i+100,len(pm))} / {len(pm)}")
        try: articles += pubmed(pm[i:i+100],a.email)
        except Exception as e: print("PubMed ERROR:",e)
        time.sleep(0.4)
    bundle={"uniprot_ids":ids,"proteins":proteins,"pubmed_records":articles}
    for fn,data in [("retrieved_proteins.json",proteins),
                    ("pubmed_records.json",articles),
                    ("retrieval_bundle.json",bundle)]:
        with open(os.path.join(a.output_dir,fn),"w") as f: json.dump(data,f,indent=2)
    print("Done:",a.output_dir)

if __name__=="__main__": main()
