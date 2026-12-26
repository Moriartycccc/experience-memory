"""Offline, matched coverage controls for the small synthetic decision cohort."""
import json
from .decision_data import labels


def controls(index):
    """Change only the ranking signal inside a fixed pool, never touch stored indexes."""
    np = index.np
    def unpack(blob):
        return np.frombuffer(blob, dtype="<f2").astype("float32")
    docs = {}
    for row in index.db.run("""SELECT a.id,a.content,a.occurred,a.vector,d.vectors
                             FROM decisions d JOIN archive a ON a.id=d.doc"""):
        doc, content, at, vector, vectors = row
        msg = json.loads(content)[0]
        docs[msg["episode"]] = (doc, msg["at"], at, unpack(vector), unpack(vectors).reshape(3,512))
    if len(docs) > 96:
        raise ValueError("matched control assumes full recent coverage")
    all_results = {}
    for kind in ("original", "choice", "choice_goal", "goal", "all"):
        results = {}
        for group in labels()[0].values():
            for query, goal, rival in group:
                if query not in docs or goal not in docs:
                    continue
                _, before, _, vec, fields = docs[query]
                scores = []
                for name, (doc, _, at, other, data) in docs.items():
                    if at >= before:
                        continue
                    c,m,g = np.einsum("ij,ij->i", fields, data)
                    score = {"original":vec @ other, "choice":c, "choice_goal":(.35*c+.50*g)/.85,
                             "goal":g, "all":.35*c+.15*m+.50*g}[kind]
                    scores.append((float(score),doc,name))
                ranked = [r[2] for r in sorted(scores,reverse=True)]
                results[query] = dict(rank=ranked.index(goal)+1,
                                      rival=ranked.index(rival)+1 if rival in ranked else None)
        all_results[kind] = dict(covered=len(results), first=sum(x["rank"]==1 for x in results.values()),
                                 top2=sum(x["rank"]<=2 for x in results.values()), cases=results)
    return all_results
