"""The GO hierarchy: is_a / part_of links between GO terms, applied to the retrieved neighbours.

The knowledge graph stores each protein's direct GO annotations. GO itself is a hierarchy, so a
protein annotated with "defense response to Gram-positive bacterium" also has "defense response to
bacterium", "defense response" and so on up to the root (the true path rule). The links come from
go-basic.obo (knowledge_graph_global/add_go_hierarchy.py), the same is_a and part_of relations the
CAFA-style evaluation propagates over. A term that is obsolete in this GO release links to its single
replacement (REPLACED_BY), so its annotations count for the replacement and everything above it.

The whole graph is small (about 31,000 terms and 51,000 links), so it is loaded once from either
backend and kept in memory; both backends therefore give identical results.

Applied to an annotation:
  propagated support  neighbours carrying the term itself or a more specific term below it
                      (always >= the direct support used for ranking)
  consensus           the most specific terms that a majority of the neighbours found in the graph
                      carry this way: a term qualifies when more than half of them carry it or a
                      descendant, and is shown unless a more specific qualifying term lies below it
                      (obsolete terms are never shown; their replacement stands in for them)
The ranking of the direct terms (support, then max cosine, then GO ID) is unchanged.
"""

from collections import defaultdict, deque

ROOTS = {"GO:0008150", "GO:0003674", "GO:0005575"}   # biological_process, molecular_function, cellular_component
ASPECTS = {"BP": 0, "MF": 1, "CC": 2}
CONSENSUS_PER_ASPECT = 6


class GoHierarchy:
    def __init__(self, terms, links):
        """terms: dicts with go_id, name, namespace, protein_count, propagated_count, obsolete and (graphs
        built since Oct 2026) definition; links: (child go_id, parent go_id, "IS_A" | "PART_OF" | "REPLACED_BY").
        Definitions are kept apart, so the term records copied into results and pages stay small."""
        self.definitions = {t["go_id"]: d for t in terms if (d := t.pop("definition", None))}
        self.info = {t["go_id"]: t for t in terms}
        self.parents, self.children = defaultdict(list), defaultdict(list)
        for c, p, rel in links:
            self.parents[c].append((p, rel))
            self.children[p].append((c, rel))
        order = {"IS_A": 0, "PART_OF": 1, "REPLACED_BY": 2}
        for d in (self.parents, self.children):    # is_a, then part_of, then by GO ID
            for v in d.values():
                v.sort(key=lambda x: (order.get(x[1], 3), x[0]))
        self.links = len(links)
        self._up = {}

    def definition(self, go_id):
        """The term's definition from go-basic.obo (None for graphs built without them)."""
        return self.definitions.get(go_id)

    def term(self, go_id):
        return self.info.get(go_id) or {"go_id": go_id, "name": None, "namespace": None,
                                        "protein_count": 0, "propagated_count": 0, "obsolete": False}

    def ancestors(self, go_id):
        """go_id and all its ancestors."""
        if go_id not in self._up:
            seen, stack = {go_id}, [go_id]
            while stack:
                for p, _ in self.parents.get(stack.pop(), ()):
                    if p not in seen:
                        seen.add(p)
                        stack.append(p)
            self._up[go_id] = frozenset(seen)
        return self._up[go_id]

    def lineage(self, go_id):
        """A shortest path from the aspect's root down to go_id: [{go_id, name, rel}], where rel is how
        the entry links to the one above it (is_a links preferred). Obsolete terms have no parents,
        so their lineage is the term alone."""
        prev, queue, top = {go_id: None}, deque([go_id]), go_id
        while queue:                       # breadth first: the first parentless term is the nearest root
            t = queue.popleft()
            if not self.parents.get(t):
                top = t
                break
            for p, rel in self.parents[t]:
                if p not in prev:
                    prev[p] = (t, rel)
                    queue.append(p)
        path, t = [], top
        while t is not None:
            path.append({"go_id": t, "name": self.term(t)["name"], "rel": None})
            t = prev[t][0] if prev[t] else None
        for i in range(1, len(path)):
            path[i]["rel"] = prev[path[i - 1]["go_id"]][1]
        return path

    def neighbourhood(self, go_id, max_children=60):
        """Parents and children of a term for the explorer."""
        def row(t, rel):
            return {**self.term(t), "rel": rel}
        kids = sorted(self.children.get(go_id, ()), key=lambda x: (-self.term(x[0])["propagated_count"], x[0]))
        return {"parents": [row(p, rel) for p, rel in self.parents.get(go_id, ())],
                "children": [row(c, rel) for c, rel in kids[:max_children]],
                "child_count": len(kids), "lineage": self.lineage(go_id)}

    def apply(self, ranked, found):
        """Propagate the neighbours' direct GO terms up the hierarchy.

        Adds t["propagated_support"] to every ranked term and t["broader"] (the nearest broader terms
        among the ranked ones) and returns the consensus terms:
        {"neighbours": n, "threshold": k, "terms": [...]}."""
        neighbours = {}
        direct = defaultdict(set)
        for t in ranked:
            for sp in t["supporting_proteins"]:
                direct[sp["uniprot_id"]].add(t["go_id"])
                neighbours[sp["uniprot_id"]] = sp
        carriers = defaultdict(list)       # term -> neighbours carrying it or a descendant
        for acc, terms in direct.items():
            for g in set().union(*(self.ancestors(t) for t in terms)) - ROOTS:
                carriers[g].append(neighbours[acc])

        listed = {t["go_id"] for t in ranked}
        for t in ranked:
            t["propagated_support"] = len(carriers.get(t["go_id"], ())) or t["support"]
            up = (self.ancestors(t["go_id"]) - {t["go_id"]}) & listed
            # nearest only: drop listed ancestors that lie above another listed ancestor
            t["broader"] = sorted(up - set().union(*(self.ancestors(a) - {a} for a in up))) if up else []

        n = len(found)
        need = n // 2 + 1
        strong = {g for g, c in carriers.items() if len(c) >= need and not self.term(g)["obsolete"]} if n else set()
        covered = set().union(*(self.ancestors(g) - {g} for g in strong)) if strong else set()
        terms = []
        for g in strong - covered:
            sp = sorted(carriers[g], key=lambda p: p["rank"])
            terms.append({**self.term(g), "definition": self.definition(g), "support": len(sp), "supporting_proteins": sp,
                          "max_faiss_similarity": max(p["similarity"] for p in sp),
                          "direct_support": sum(g in gs for gs in direct.values()),
                          "lineage": self.lineage(g)})
        terms.sort(key=lambda t: (ASPECTS.get(t["namespace"], 3), -t["support"], t["propagated_count"], t["go_id"]))
        per_aspect = defaultdict(int)
        kept = []
        for t in terms:
            per_aspect[t["namespace"]] += 1
            if per_aspect[t["namespace"]] <= CONSENSUS_PER_ASPECT:
                kept.append(t)
        return {"neighbours": n, "threshold": need, "terms": kept, "total": len(terms)}
