import importlib.util
import unittest

from .association_index import Archive, Index, Search
from .audit import check, outcome
from .audit_cases import PAIRS, QUIET
from .test_associate import stories, Vector


class AuditStages(unittest.TestCase):
    def test_first_lost_stage(self):
        trace = {}
        result = Search([], reason="weak")
        for step, loss in (("posted", "no_posting"), ("shortlisted", "shortlist_limit"),
                           ("prior", "family_or_time"), ("ranked", "rank_limit"),
                           ("similar", "similarity"), ("signal", "source_signal")):
            trace[step] = set()
            self.assertEqual(outcome(result, trace, 5), loss)
            trace[step] = {5}
        trace.update(duplicate=set(), too_long=set())
        self.assertEqual(outcome(result, trace, 5), "score")
        result.pool = [(k, [], 1.) for k in range(3)]
        self.assertEqual(outcome(result, trace, 5), "pool_full")
        for step in ("duplicate", "too_long"):
            self.assertEqual(outcome(result, dict(trace, **{step:{5}}), 5), step)
        self.assertEqual(outcome(result, trace, 1), "hit")

    def test_frozen_ids(self):
        self.assertEqual(len({p[0] for p in PAIRS}), len(PAIRS))
        self.assertEqual(len({text for p in PAIRS for text in p[2:]} | set(QUIET)),
                         2*len(PAIRS) + len(QUIET))

    @unittest.skipUnless(importlib.util.find_spec("numpy"), "optional vector support")
    def test_real_search_and_reset(self):
        db = Archive("fiction")
        self.addCleanup(db.db.close)
        index = Index(db, Vector())
        index.index_many(stories(), "B", 5)
        self.assertEqual(check(index, "third", "first")["stage"], "hit")
        self.assertEqual(check(index, "third", "first")["vector_rank"], 1)
        self.assertEqual(check(index, "third", "second")["vector_rank"], 2)
        self.assertIsNone(check(index, "second", "third")["vector_rank"])
        self.assertIsNone(check(index, "third", "unknown")["vector_rank"])
        self.assertEqual(check(index, "first", "third")["stage"], "family_or_time")
        self.assertEqual(check(index, "third", "unknown")["stage"], "source_missing")
        trace = {}
        index.search("third", _trace=trace)
        self.assertTrue(trace)
        self.assertTrue(all(type(x) is int for ids in trace.values() for x in ids))
        self.assertEqual(index.search("unknown", _trace=trace).reason, "missing")
        self.assertFalse(trace)
