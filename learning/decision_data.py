"""Fiction-only comparison data. Ground truth is never part of an episode."""
import json
from . import audit_cases, decision_cases, fresh_cases
from .capacity import room_for_work
from .frames import gate
from .link_cases import episode
from .scale_cases import probes, background, work_pool


def labels():
    pairs = {group: [(query+row[0], source+row[0], rival+row[0] if rival else None)
                     for row in cases] for group, query, source, rival, cases in (
        ("additional", "check-", "seed-", "", fresh_cases.PAIRS),
        ("audit", "now-", "past-", "", audit_cases.PAIRS),
        ("decision", "request-", "history-", "decoy-", decision_cases.PAIRS))}
    controls = (["quiet-"+str(i) for i in range(len(fresh_cases.QUIET))] +
                ["control-"+str(i) for i in range(len(audit_cases.QUIET))])
    negatives = ["boundary-"+str(i) for i in range(len(decision_cases.NEGATIVE))]
    return pairs, controls, negatives


def build(index, size):
    def checked(rows):
        for n, row in enumerate(rows):
            if n % 256 == 0 and not room_for_work():
                raise RuntimeError("insufficient memory")
            yield row
    def add(groups, family="B"):
        index.index_many(checked(groups), family, 60000, trusted=family == "C")

    old, new, _ = probes()
    add(old)
    add(background(size))
    add(new)
    first, last = work_pool()
    last[0]["at"] = 50016
    add([first], "C")
    add(background(3*size//20, "C"), "C")
    add([last], "C")
    a, b, c = fresh_cases.fresh()
    add(a+b+c)
    past = [episode("past-"+t, 60+i, l) for i, (t, _, l, _) in enumerate(audit_cases.PAIRS)]
    now = [episode("now-"+t, 53000+i, r) for i, (t, _, _, r) in enumerate(audit_cases.PAIRS)]
    controls = [episode("control-"+str(i), 54000+i, text) for i, text in enumerate(audit_cases.QUIET)]
    add(past+now+controls)
    records = []
    for prefix, at, pos in (("history-", 70, 2), ("decoy-", 80, 4), ("request-", 55000, 3)):
        records.extend(episode(prefix+row[0], at+i, row[pos]) for i, row in enumerate(decision_cases.PAIRS))
    records.extend(episode("boundary-"+str(i), 56000+i, text)
                   for i, text in enumerate(decision_cases.NEGATIVE))
    add(records)


def qualifying(index):
    for row in index.db.run("SELECT content FROM archive WHERE family='B' ORDER BY id"):
        rows = json.loads(row[0])
        if gate(index, rows, "B"):
            yield rows[0]["episode"]
