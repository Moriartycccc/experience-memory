"""Run from project root with python -B -m unittest discover -s spec -v"""
import unittest
from spec.reference import Store, key, ACTOR, HYPOTHESIS_TTL

B = key("B", "person", "interest", goal="weekend")
C = key("C", "agent", "csv", goal="import", artifact="id", environment="v1")
METHOD = {"step": "text", "verify": "001", "except": "quantity"}


class Contract(unittest.TestCase):
    def setUp(self):
        self.s = Store("private")
        self.addCleanup(self.s.db.close)
        self.now = 100

    def event(self, eid, role, value=None, k=B, **kw):
        return self.s.apply("r"+eid, self.s.epoch, self.now, "event", eid=eid,
            root=kw.pop("root", eid), actor=kw.pop("actor", ACTOR[role]), role=role,
            happened=kw.pop("happened", self.now), k=k, value=value,
            beneficiary=kw.pop("beneficiary", k[1] if role=="choice" else None), **kw)["status"]

    def infer(self, *ids, k=B, value="hike", **kw):
        return self.s.apply("p"+str(self.s.epoch), self.s.epoch, self.now,"infer",
            k=k,value=value,support=ids,reason="observed choice",
            alternative="possible work task", **kw)["status"]

    def forget(self, root):
        self.s.apply("d"+root,self.s.epoch,self.now,"forget",root=root)

    def get(self, k=B, mode="explore"):
        return self.s.read(k,self.now,mode)

    def test_no_evidence_no_guess(self):
        with self.assertRaises(ValueError):
            self.infer()
        self.assertEqual(self.s.epoch,0)

    def test_single_guess_is_for_exploration(self):
        self.event("a","choice","hike")
        self.infer("a")
        self.assertEqual(self.get()["grade"],"hypothesis")
        for m in ("advise","execute","objective"):
            self.assertIsNone(self.get(mode=m))
        self.now += HYPOTHESIS_TTL
        self.assertIsNone(self.get())
        with self.assertRaises(ValueError):
            self.infer("a")

    def test_same_episode_cannot_promote(self):
        for i in "abc":
            self.event(i,"choice","hike",root="one")
        self.infer("a","b","b","c")
        self.assertEqual(self.get()["grade"],"hypothesis")
        self.event("d","choice","hike")
        self.infer("d")
        self.assertEqual(self.get(mode="advise")["grade"],"supported")
        self.assertIsNone(self.get(mode="execute"))
        self.assertEqual(len(self.s.explain(self.get()["revision"])),4)

    def test_endorsement_and_inference_have_separate_truth(self):
        self.event("a","choice","outdoors")
        self.infer("a")
        self.event("b","idea","route planner",k=None)
        self.event("c","useful",target="b")
        with self.assertRaises(ValueError):
            self.infer("c")
        self.event("d","reject")
        self.assertIsNone(self.get())
        self.assertEqual(self.s._get("c")["role"],"useful")
        self.assertEqual(self.s._get("b")["role"],"idea")
        self.forget("b")
        with self.assertRaises(ValueError):
            self.s._get("c")

    def test_material_and_assistant_cannot_become_user(self):
        for i in ("output","quote","idea"):
            self.event(i,i,"hike")
            with self.assertRaises(ValueError):
                self.infer(i)
        with self.assertRaises(ValueError):
            self.event("x","statement","hike",actor="model")

    def test_beneficiary(self):
        with self.assertRaises(ValueError):
            self.event("x","choice","hike",beneficiary="colleague")

    def test_explicit_correction_stops_paraphrased_reentry(self):
        self.event("a","choice","hike")
        self.infer("a")
        self.event("b","reject")
        with self.assertRaises(ValueError):
            self.infer("a",value="mountain walk")
        self.assertEqual(self.event("c","statement","hike"),"needs_resolution")
        self.event("d","resolve","unknown to others")
        self.assertEqual(self.get()["grade"],"stated")

    def test_no_silent_override_or_resurrection(self):
        self.event("a","statement","short",happened=60)
        self.event("b","statement","detailed",happened=90)
        self.assertEqual(self.event("c","statement","short",happened=80),"history_only")
        self.assertEqual(self.get()["value"],"detailed")
        self.forget("b")
        self.assertIsNone(self.get())
        self.assertEqual(self.event("d","statement","short",happened=80),"history_only")
        self.assertIsNone(self.get())

    def test_one_turn_does_not_change_long_term(self):
        self.event("a","statement","short")
        epoch=self.s.epoch
        self.assertEqual(self.s.read(B,self.now,"execute",overlay="long")["value"],"long")
        self.assertEqual(self.s.epoch,epoch)
        self.assertEqual(self.get()["value"],"short")
        self.assertIsNone(self.get(mode="objective"))

    def test_explicit_beats_induction(self):
        self.event("a","choice","hike")
        self.event("b","statement","swim")
        with self.assertRaises(ValueError):
            self.infer("a")
        self.assertEqual(self.get()["value"],"swim")

    def test_same_time_is_disputed(self):
        self.event("a","statement","swim")
        self.assertEqual(self.event("b","statement","hike"),"disputed")
        self.assertIsNone(self.get())

    def test_counter_is_not_support(self):
        self.event("a","choice","hike")
        self.event("b","choice","swim")
        self.assertEqual(self.infer("a",counter=["b"]),"disputed")
        self.assertIsNone(self.get())
        with self.assertRaises(ValueError):
            self.infer("a")

    def test_context_is_exact(self):
        self.event("a","statement",METHOD,k=C)
        self.assertEqual(self.get(C,"execute")["value"],METHOD)
        self.assertIsNone(self.get(key("C","agent","csv",goal="sum",artifact="id",environment="v1")))
        self.assertIsNone(self.get(key("C","agent","csv",goal="import",artifact="id",environment="v2")))
        with self.assertRaises(ValueError):
            key("C","agent","csv",goal="import")

    def test_distinct_checks_and_specific_failure(self):
        self.event("a","check",METHOD,k=C)
        self.infer("a",k=C,value=METHOD)
        self.assertIsNone(self.get(C,"execute"))
        self.event("b","check",METHOD,k=C)
        self.infer("b",k=C,value=METHOD)
        self.assertEqual(self.get(C,"execute")["grade"],"supported")
        other={**METHOD,"step":"other"}
        self.assertEqual(self.event("c","failure",other,k=C),"unmatched_failure")
        self.assertIsNotNone(self.get(C))
        self.event("d","failure",METHOD,k=C)
        self.assertIsNone(self.get(C))

    def test_failure_before_first_learning(self):
        self.event("a","failure",METHOD,k=C)
        self.event("b","check",METHOD,k=C)
        self.event("c","check",METHOD,k=C)
        self.assertEqual(self.infer("b","c",k=C,value=METHOD),"disputed")

    def test_seen_and_used_do_not_mean_passed(self):
        self.event("a","idea",METHOD,k=C)
        for role in ("seen","used","useful"):
            self.event(role,role,k=C,target="a")
            with self.assertRaises(ValueError):
                self.infer(role,k=C,value=METHOD)

    def test_check_bound_to_step_and_scope(self):
        self.event("a","check",METHOD,k=C)
        with self.assertRaises(ValueError):
            self.infer("a",k=C,value={**METHOD,"step":"other"})
        with self.assertRaises(ValueError):
            self.infer("a")

    def chain(self):
        self.event("a","statement","swim",until=200)
        first=self.get()["revision"]
        self.event("b","check",METHOD,k=C)
        self.event("c","check",METHOD,k=C)
        self.infer("b","c",k=C,value=METHOD,parents=[first])
        last=key("B","person","plan")
        self.event("d","choice","map",k=last)
        self.infer("d",k=last,value="walk",parents=[self.get(C)["revision"]])
        return last

    def test_parent_dependency_and_expiry(self):
        last=self.chain()
        self.assertEqual(len(self.s.explain(self.get(last)["revision"])),4)
        self.now=200
        self.assertIsNone(self.get(last))
        self.assertIsNone(self.get(C))

    def test_correction_invalidates_transitively(self):
        last=self.chain()
        self.event("e","reject")
        for k in (B,C,last):
            self.assertIsNone(self.get(k))

    def test_erasure_purges_descendants(self):
        last=self.chain()
        rev=self.get(last)["revision"]
        self.forget("a")
        self.assertEqual(self.s.explain(rev),[])
        for k in (B,C,last):
            self.assertIsNone(self.get(k))
        self.assertEqual(self.s.run("SELECT count(*) FROM revision WHERE payload IS NOT NULL").fetchone()[0],0)
        with self.assertRaises(ValueError):
            self.event("echo","statement","swim",root="a")

    def test_idempotency_and_stale_job(self):
        self.event("a","choice","hike")
        snap=self.s.epoch
        self.event("b","reject")
        with self.assertRaisesRegex(ValueError,"stale snapshot"):
            self.s.apply("worker",snap,101,"infer",k=B,value="hike",support=["a"],
                         reason="example",alternative="example")
        self.assertEqual(self.event("a","choice","hike"),"recorded")
        self.assertEqual(self.s.epoch,2)
        self.assertIsNone(self.get())

    def test_rollback_and_constraints(self):
        with self.assertRaises(ValueError):
            self.event("a","statement",{},k=C)
        self.assertEqual(self.s.epoch,0)
        self.assertEqual(self.s.run("SELECT count(*) FROM slot").fetchone()[0],0)
        self.assertEqual(self.s.run("PRAGMA foreign_key_check").fetchall(),[])
        self.assertEqual(self.s.run("PRAGMA integrity_check").fetchone()[0],"ok")

    def test_parent_cannot_be_omitted_when_rebuilding(self):
        self.chain()
        self.now += 1
        self.event("e","statement","pool")
        with self.assertRaisesRegex(ValueError,"prior dependency"):
            self.infer("b","c",k=C,value=METHOD)
        self.infer("b","c",k=C,value=METHOD,parents=[self.get()["revision"]])
        self.assertEqual(self.get(C)["grade"],"supported")

    def test_unchanged_evidence_cannot_refresh_or_mutate(self):
        self.event("a","choice","hike")
        self.infer("a")
        before = self.get()
        self.now += 100
        self.assertEqual(self.infer("a"),"unchanged")
        self.assertEqual(self.get(),before)

    def test_expired_guess_cannot_vote_with_new_episode(self):
        self.event("a","choice","hike")
        self.infer("a")
        self.now += HYPOTHESIS_TTL
        self.event("b","choice","hike")
        self.infer("b")
        self.assertEqual(self.get()["grade"],"hypothesis")
        self.assertEqual(len(self.s.explain(self.get()["revision"])),1)

    def test_parent_cannot_be_own_descendant(self):
        other=key("B","person","plan")
        for k, pair in [(B,"ab"), (other,"cd")]:
            for i in pair:
                self.event(i,"choice","hike",k=k)
            self.infer(*pair,k=k,parents=[self.get()["revision"]] if k!=B else [])
        with self.assertRaisesRegex(ValueError,"circular"):
            self.infer("a",k=B,parents=[self.get(other)["revision"]])

    def test_no_transfer_between_workspaces(self):
        other=Store("other")
        self.addCleanup(other.db.close)
        self.event("x","statement","hike")
        self.assertIsNone(other.read(B,self.now,"explore"))
        with self.assertRaises(ValueError):
            other.apply("p",0,self.now,"infer",k=B,value="hike",support=["x"],
                        reason="choice",alternative="other")
    def test_expired_guess_not_reimported_on_second_pass(self):
        self.event("a","choice","hike")
        self.infer("a")
        self.now += HYPOTHESIS_TTL
        self.event("b","choice","hike")
        self.infer("b")
        with self.assertRaisesRegex(ValueError,"expired evidence"):
            self.infer("a","b")
        self.assertEqual(self.get()["grade"],"hypothesis")

    def test_cannot_reuse_hypothesis_as_premise(self):
        self.event("a","choice","hike")
        self.infer("a")
        self.event("b","check",METHOD,k=C)
        with self.assertRaisesRegex(ValueError,"invalid parent"):
            self.infer("b",k=C,value=METHOD,parents=[self.get()["revision"]])
    def test_old_independent_cases_have_no_global_age_limit(self):
        self.event("a","choice","hike")
        self.event("b","choice","hike")
        self.now += 50 * HYPOTHESIS_TTL
        self.infer("a","b")
        self.assertEqual(self.get()["grade"],"supported")

    def test_promotion_before_expiry_is_durable(self):
        self.event("a","choice","hike")
        self.infer("a")
        self.event("b","choice","hike")
        self.infer("a","b")
        self.now += 50 * HYPOTHESIS_TTL
        self.event("c","choice","hike")
        self.infer("c")
        self.assertEqual(len(self.s.explain(self.get()["revision"])),3)
        self.assertEqual(self.get()["grade"],"supported")

    def test_duplicate_root_does_not_renew_expiry(self):
        self.event("a","choice","hike")
        self.infer("a")
        self.now += HYPOTHESIS_TTL - 1
        self.event("b","choice","hike",root="a")
        self.infer("b")
        self.now += 1
        self.assertIsNone(self.get())
