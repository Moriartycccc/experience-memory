"""Reproduce v0.6, then audit frozen fictional cases. No generator or private data."""
import argparse
from collections import Counter
import json
from pathlib import Path
import tempfile

from .association_index import Archive, Index, MAX_POOL
from .audit_cases import PAIRS, QUIET
from .benchmark import trial
from .capacity import room_for_work
from .fresh_cases import fresh
from .link_cases import episode
from .quick import Inbox
from .semantic import Encoder


def outcome(result, trace, target):
    if result.reason in {"missing", "low_signal", "routine"}:
        return "anchor_" + result.reason
    if target is None:
        return "source_missing"
    if any(doc == target for doc, _, _ in result.pool[1:]):
        return "hit"
    for step, loss in (("posted", "no_posting"), ("shortlisted", "shortlist_limit"),
                       ("prior", "family_or_time"), ("ranked", "rank_limit"),
                       ("similar", "similarity"), ("signal", "source_signal")):
        if target not in trace[step]:
            return loss
    for step in ("duplicate", "too_long"):
        if target in trace[step]:
            return step
    # Search stops as soon as its pool fills. Unvisited rows were outranked.
    return "pool_full" if len(result.pool) == MAX_POOL else "score"


def exhaustive_rank(index, anchor, target):
    """1-based rank by stored vector alone, with archive ID breaking ties."""
    if not anchor or not target:
        return None
    np = index.np
    query = json.loads(anchor["content"])
    before = query[0]["at"]
    if target["family"] != anchor["family"] or target["occurred"] >= before:
        return None
    vec = np.frombuffer(anchor["vector"], dtype="<f2").astype("float32")
    other = np.frombuffer(target["vector"], dtype="<f2").astype("float32")
    threshold = np.einsum("ij,j->i", other[None, :], vec)[0]
    cursor = index.db.run("SELECT id,vector FROM archive WHERE family=? AND occurred<? AND id<>?",
                          (anchor["family"], before, target["id"]))
    rank = 1
    while batch := cursor.fetchmany(256):
        vectors = np.frombuffer(b"".join(r["vector"] for r in batch), dtype="<f2").reshape(-1, 512)
        scores = np.einsum("ij,j->i", vectors.astype("float32"), vec)
        ids = np.array([r["id"] for r in batch])
        rank += int(np.count_nonzero((scores > threshold) |
                                     ((scores == threshold) & (ids < target["id"]))))
    return rank


def check(index, anchor, source):
    trace = {}
    result = index.search(anchor, _trace=trace)
    plain = index.search(anchor)
    if result != plain:
        raise AssertionError("instrumentation changed the result")
    row = index.lookup(source)
    return dict(reason=result.reason, candidates=[rows[0]["episode"] for _, rows, _ in result.pool[1:]],
                vector_rank=exhaustive_rank(index, index.lookup(anchor), row),
                stage=outcome(result, trace, row["id"] if row else None))


def compare(index, pairs, controls):
    cases = {q: check(index, q, goal) for q, goal in pairs}
    quiet = {q: index.search(q).reason for q in controls}
    return dict(cases=cases, stages=dict(Counter(x["stage"] for x in cases.values())),
                controls=quiet, triggered=sum(v == "ready" for v in quiet.values()),
                rows=index.db.run("SELECT count(*) FROM archive").fetchone()[0])


def audit(index):
    a, b, c = fresh()
    earlier = compare(index, [(q[0]["episode"], g[0]["episode"]) for g, q in zip(a, b, strict=True)],
                      [q[0]["episode"] for q in c])
    old = [episode("past-"+tag, 60+i, left) for i, (tag, _, left, _) in enumerate(PAIRS)]
    new = [episode("now-"+tag, 53000+i, right) for i, (tag, _, _, right) in enumerate(PAIRS)]
    controls = [episode("control-"+str(i), 54000+i, text) for i, text in enumerate(QUIET)]
    stats = index.index_many(old+new+controls, "B", 60000)
    frozen = compare(index, [("now-"+tag, "past-"+tag) for tag, *_ in PAIRS],
                     [q[0]["episode"] for q in controls])
    return dict(earlier=earlier, new_inputs=stats, frozen=frozen)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--encoder", default="work/bge-zh")
    parser.add_argument("--scratch", default="work")
    args = parser.parse_args()
    if not room_for_work():
        parser.error("insufficient available memory")
    enc = Encoder(args.encoder)
    with tempfile.TemporaryDirectory(dir=args.scratch) as folder:
        path = Path(folder)/"audit.sqlite"
        db = Archive("fiction", path)
        try:
            index = Index(db, enc)
            box = Inbox(path, "fiction")
            try:
                baseline = trial(db, index, box, 20000, 5000, path)
            finally:
                box.close()
            report = audit(index)
            for q, previous in baseline["additional"].items():
                if previous["candidates"] != report["earlier"]["cases"][q]["candidates"]:
                    raise AssertionError("v0.6 replay changed")
            print(json.dumps(report, indent=2))
        finally:
            db.db.close()


if __name__ == "__main__":
    main()
