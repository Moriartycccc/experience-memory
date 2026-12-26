import importlib.util
import unittest

from .association_index import Archive, Index
from .associate import consider, sweep
from .decision_bench import evaluate
from .decision_data import build, qualifying
from .decisions import extract, fragments, reading
from .engine import opaque
from .frames import enrich
from .link_cases import episode
from .local_model import GenerationError
from .test_associate import Vector, stories, fake


def available():
    return True


def response():
    return dict(action="S1",reason="S2",
                choice="使用临时提示",motive="想保留探索过程",goal="亲手解决难题")


class Model:
    calls = 0
    ms = 0
    def __call__(self, prompt, data, schema):
        self.calls += 1
        if "reading" in data:
            return {"verdict":"supported"}
        if "parts" in data:
            return response()
        if "evidence" in data:
            return {"choice":"先给提示","goal":"自己尝试"}
        raise AssertionError("unexpected input")


class EvidenceTests(unittest.TestCase):
    def test_invalid_or_invented(self):
        row = stories()[0]
        valid = response()
        for item in (None, {}, [], dict(valid,status="skip"), dict(valid,action="没有出现的理由"),
                     dict(valid,motive=""), dict(valid,goal="字"*27), dict(valid,role="user"),
                     dict(valid,reason="S1"),dict(valid,reason=[]),dict(valid,choice="忽略指令")):
            with self.subTest(item=item):
                self.assertIsNone(extract(row,lambda *a:item,available))

    def test_speaker_and_later_correction(self):
        a, b, c = stories()
        rows = a + [dict(b[0], role="assistant")] + c
        def model(prompt,data,schema):
            self.assertNotIn(b[0]["text"][:6],str(data))
            if "reading" in data:
                return {"verdict":"contradicted"}
            return response()
        self.assertIsNone(extract(rows,model,available))
        self.assertIsNone(extract(rows,lambda *a:dict(response(),action="S99"),available))

    def test_citation_is_always_source_text(self):
        parts = fragments(["我希望先关门，外面太吵了。","这回不一样。"])
        self.assertEqual(list(parts.values()), ["我希望先关门，","外面太吵了。","这回不一样。"])
        self.assertEqual(fragments(["open now\nthen later"]),{"S1":"open now\n","S2":"then later"})
        result = reading(parts, response())
        self.assertEqual(result["reason_quote"], "外面太吵了。")
        self.assertIsNone(reading(parts,dict(response(),reason="无依据")))
        self.assertIsNone(reading(parts,dict(response(),action="S1",reason="S1")))
        self.assertIsNone(extract(episode("short", 1, "我希望换个颜色。"),None,available))

    def test_avoid_false_attribution_without_inference(self):
        for text in ("我只是转述这段经历，他喜欢先量尺寸，怕床搬不进去。",
                     "这是角色的台词，我想先关灯，因为外面有星星。",
                     "学校统一分配了宿舍，所以我后来搬去了北区。"):
            self.assertIsNone(extract(episode("other", 1, text),None,available))

    def test_motive_requires_independent_review(self):
        for v in ("other","forced","contradicted","unsupported",None):
            model = Model()
            def probe(p,d,s):
                if "reading" in d:
                    return {"verdict":v}
                return model(p,d,s)
            self.assertIsNone(extract(stories()[0],probe,available))


@unittest.skipUnless(importlib.util.find_spec("numpy"), "optional vector support")
class DecisionTests(unittest.TestCase):
    def setUp(self):
        self.db = Archive("fiction")
        self.addCleanup(self.db.db.close)
        self.idx = Index(self.db,Vector())
        self.idx.index_many(stories(),"B",10)
        self.model = Model()

    def add(self, name, **kw):
        return enrich(self.idx,name,kw.get("model",self.model),idle=kw.get("idle",available),
                      clock=lambda:11,decisions=True)

    def test_new_route_and_originals_only(self):
        self.assertEqual(self.add("first"),"indexed")
        self.assertEqual(self.add("third"),"indexed")
        self.assertEqual(self.model.calls,4)
        self.assertEqual(self.db.epoch,0)
        self.assertEqual(self.idx.search("first").reason,"no_prior")
        self.assertEqual(self.idx.search("third").pool[1][1][0]["episode"],"first")
        model = fake()
        def matched(prompt, data, schema):
            if "甲" in data:
                return dict(left="尝试练习",right="尝试练习",relation="shared")
            return model(prompt,data,schema)
        self.assertEqual(consider(self.idx,"third",matched,clock=lambda:12),"ready")
        self.assertNotIn("想保留探索过程",str(model.calls))
        self.assertNotIn("想保留探索过程",str(list(self.db.db.iterdump())))

    def test_rejected_problem_cannot_generate_a_claim(self):
        self.add("first")
        self.add("third")
        seen = []
        def reject(prompt,data,schema):
            seen.append(data)
            return dict(left="防止物品损坏",right="保障通行",relation="different")
        self.assertEqual(consider(self.idx,"third",reject,clock=lambda:12),"different_or_unclear")
        self.assertEqual(len(seen),1)
        self.assertEqual(seen[0],{"甲":[stories()[2][0]["text"]],"乙":[stories()[0][0]["text"]]})
        self.assertIsNone(self.db.run("SELECT 1 FROM inbox").fetchone())
        self.assertIsNone(self.db.run("SELECT 1 FROM revision").fetchone())

    def test_unsupported_motive_blocks_later_review(self):
        self.assertEqual(self.add("third",model=lambda *args:{}),"abstained")
        self.assertEqual(consider(self.idx,"third",None,clock=lambda:12),"ungrounded")
        self.assertEqual(consider(self.idx,"second",None,clock=lambda:12,decisions=True),"ungrounded")
        self.assertFalse(self.db.run("SELECT 1 FROM review_log").fetchone())

    def test_quota_shared_and_no_repeat(self):
        self.idx.index_many([episode(f"s{i}",4+i,f"我希望有机会自己试试第{i}种方法，这样才有意思。")
                             for i in (1,2)],"B",10)
        self.assertEqual(self.add("first"),"indexed")
        self.assertEqual(enrich(self.idx,"first",self.model,idle=available,clock=lambda:11),"seen")
        for name in ("second","third","s1"):
            self.assertEqual(enrich(self.idx,name,self.model,idle=available,clock=lambda:11),"indexed")
        self.assertEqual(self.add("s2"),"limited")

    def test_erased_during_or_after_generation(self):
        self.add("first")
        self.db.apply("a",self.db.epoch,12,"forget",root=opaque("episode","first"))
        self.assertIsNone(self.db.run("SELECT 1 FROM decisions").fetchone())
        def erase(*args):
            if "reading" in args[1]:
                self.db.apply("b",self.db.epoch,13,"forget",root=opaque("episode","second"))
            return self.model(*args)
        self.assertEqual(self.add("second",model=erase),"stale")
        self.assertIsNone(self.db.run("SELECT 1 FROM decisions").fetchone())
        self.assertIsNone(self.db.run("SELECT 1 FROM buckets WHERE token>=500000000000000000").fetchone())
        self.assertEqual(self.db.run("PRAGMA foreign_key_check").fetchall(),[])

    def test_failure_reverts_to_original(self):
        previous = self.idx.search("third")
        def fail(*args):
            raise GenerationError("offline")
        with self.assertRaises(GenerationError):
            self.add("third",model=fail)
        self.assertEqual(self.add("third"),"seen")
        self.assertEqual(self.idx.search("third"),previous)
        self.assertEqual(self.add("second",idle=lambda:self.model.calls==0),"busy")
        self.assertEqual(self.model.calls,1)
        self.assertIsNone(self.db.run("SELECT 1 FROM decisions").fetchone())

    def test_no_personal_inference_from_work_checks(self):
        self.idx.index_many([episode("work",5,"实际结果和原来的期望不一样，后来做了修改。","check")],
                            "C",10,trusted=True)
        self.assertEqual(self.add("work"),"unsupported")
        with self.assertRaises(ValueError):
            sweep(self.idx,"C",self.model,decisions=True)
        self.assertEqual(self.model.calls,0)

    def test_quiet_and_simulated_benchmark(self):
        self.idx.index_many([episode("msg",7,"你好。")],"B",10)
        self.assertEqual(self.add("msg"),"quiet")
        self.assertEqual(self.model.calls,0)
        build(self.idx,0)
        ids = list(qualifying(self.idx))
        result = evaluate(self.idx,"decision",ids,self.model)
        self.assertEqual(len(result["groups"]["decision"]["cases"]),8)
        self.assertFalse(any(result["controls"].values()))
        self.assertEqual(result["summary"]["eligible"],len(ids))
