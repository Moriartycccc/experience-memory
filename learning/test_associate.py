import importlib.util
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest

from learning.associate import Background, consider, sweep, _reserve
from learning.association_index import Archive, Index, eligible
from learning.engine import opaque
from learning.frames import enrich
from learning.link_cases import episode
from learning.links import link_key, withdraw
from learning.local_model import GenerationError
from learning.quick import Inbox
from learning.recall import episodes
from learning.test_links import Fake, CLAIM
from spec.reference import Store


class Vector:
    """Same vector to exercise ambiguity and isolate program behavior from model variance."""
    def __init__(self):
        import numpy as np
        self.np=np
        self.index=self.embed(["seed"])
        self.count=0

    def embed(self,items):
        self.count=getattr(self,"count",0)+len(items)
        out=self.np.zeros((len(items),512),dtype="float32")
        out[:,0]=1
        return out


def stories():
    return [episode("first",1,"我喜欢做手工的时候听一点提示，最后的步骤自己想。"),
            episode("second",2,"学骑车我更希望老师只说明怎么调整姿势，自己多练。"),
            episode("third",3,"练习素描更希望有人指出几条出错的线，再自己试着画一遍。")]


def fake():
    return Fake(draft=dict(CLAIM,evidence=["P1","P2"]))


@unittest.skipUnless(importlib.util.find_spec("numpy"),"optional vector support")
class BackgroundTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/"index.db"
        self.db=Archive("fiction",self.path)
        self.addCleanup(self.db.db.close)
        self.x=Index(self.db,Vector())
        self.box=Inbox(self.path,"fiction")
        self.addCleanup(self.box.close)
        self.x.index_many(stories(),"B",5)

    def submit(self):
        self.assertEqual(consider(self.x,"third",fake(),clock=lambda:10),"ready")

    def test_clocked_take_and_expiry(self):
        self.submit()
        self.assertIsNone(self.box.take("first",mode="explore",now=11))
        self.assertIsNone(self.box.take("third",mode="execute",now=11))
        self.assertIsNone(self.box.take("third",mode="explore",now=910))
        item=self.box.take("third",mode="explore",now=11)
        self.assertEqual(item["suggestion"],CLAIM["claim"])
        self.assertEqual(item["kind"],"hypothesis")
        self.assertIsNone(self.box.take("third",mode="explore",now=11))
        self.assertEqual(consider(self.x,"second",fake(),clock=lambda:50),"cooldown")

    def test_writes_do_not_block_inbox(self):
        self.submit()
        self.db.run("BEGIN IMMEDIATE")
        try:
            self.assertIsNone(self.box.take("third",mode="explore",now=11))
        finally:
            self.db.run("ROLLBACK")
        self.assertIsNotNone(self.box.take("third",mode="explore",now=12))

    def test_active_inference_cannot_stall_poll(self):
        entered=threading.Event()
        release=threading.Event()
        model=fake()
        def blocked(*args):
            entered.set()
            release.wait(4)
            return model(*args)
        worker=Background(self.path,"fiction",Vector,blocked,capacity=1,resources=lambda:True)
        try:
            self.assertTrue(worker.submit("third",mode="explore"))
            self.assertTrue(entered.wait(3))
            self.assertIsNone(self.box.take("third",mode="explore"))
            self.assertTrue(worker.submit("second",mode="explore"))
            self.assertFalse(worker.submit("first",mode="explore"))
            worker.busy()
        finally:
            release.set()
            worker.close(3)
        self.assertIsNone(self.box.take("third",mode="explore"))
        self.assertEqual(len(model.calls),1)

    def test_low_resources_skip_even_initial_encoder(self):
        used=[]
        worker=Background(self.path,"fiction",lambda:used.append(1),fake(),resources=lambda:False)
        try:
            self.assertFalse(worker.submit("foo"))
            self.assertTrue(worker.submit_completed(stories()[-1],mode="explore"))
            deadline=time.monotonic()+2
            while worker.last!="deferred" and time.monotonic()<deadline:
                time.sleep(.01)
            self.assertEqual(worker.last,"deferred")
            self.assertEqual(used,[])
        finally:
            worker.close()

    def test_locked_source_and_withdrawal(self):
        self.submit()
        k=link_key(opaque("association",opaque("episode","third")),"B")
        withdraw(self.db,k,12)
        self.assertIsNone(self.box.take("third",mode="explore",now=13))
        self.assertEqual(consider(self.x,"third",fake(),clock=lambda:14),"already_processed")

    def test_legacy_forget_removes_derived_data_and_index(self):
        enrich(self.x,"first",lambda *args:{"choice":"先给提示","goal":"自己动手"},
               idle=lambda:True,clock=lambda:7)
        doc=self.x.lookup("first")["id"]
        self.submit()
        old=Store("fiction",self.path)
        try:
            old.apply("forget",old.epoch,13,"forget",root=opaque("episode","first"))
        finally:
            old.db.close()
        self.assertIsNone(self.box.take("third",mode="explore",now=14))
        self.assertIsNone(self.x.lookup("first"))
        self.assertFalse(self.db.run("SELECT 1 FROM frames WHERE doc=?",(doc,)).fetchone())
        self.assertFalse(self.db.run("SELECT 1 FROM buckets WHERE doc=?",(doc,)).fetchone())
        self.assertEqual(self.x.index_many([stories()[0]],"B",13),{"erased":1})
        self.assertEqual(self.db.run("PRAGMA foreign_key_check").fetchall(),[])

    def test_forgotten_before_any_inference(self):
        self.db.apply("d",0,10,"forget",root=opaque("episode","first"))
        self.assertIsNone(self.x.lookup("first"))
        self.assertEqual(self.db.run("select count(*) from event").fetchone()[0],0)

    def test_deletion_while_model_runs(self):
        m=fake()
        def race(*args):
            if not m.calls:
                self.db.apply("d",self.db.epoch,10,"forget",root=opaque("episode","first"))
            return m(*args)
        self.assertEqual(consider(self.x,"third",race,clock=lambda:10),"stale")
        self.assertIsNone(self.box.take("third",mode="explore",now=11))

    def test_must_mention_anchor(self):
        m=Fake(draft=dict(CLAIM,evidence=["P2","P3"]))
        self.assertEqual(consider(self.x,"third",m,clock=lambda:10),"unrelated_anchor")
        self.assertIsNone(self.box.take("third",mode="explore",now=11))

    def test_duplicate_and_mismatched_source(self):
        self.assertEqual(self.x.index_many(stories(),"B",5),{"duplicate":3})
        self.assertEqual(self.x.enc.count,3)
        with self.assertRaises(ValueError):
            self.x.index_many([episode("first",1,"喜欢另一件事了")],"B",6)
        extra=episode("copy",5,stories()[0][0]["text"]+"。")
        self.assertEqual(self.x.index_many([extra],"B",6),{"duplicate":1})

    def test_scope_and_quiet_requests(self):
        with self.assertRaises(ValueError):
            Inbox(self.path,"other")
        self.assertEqual(self.x.search("first").reason,"no_prior")
        self.assertEqual(consider(self.x,"third",fake(),mode="execute"),"quiet")
        self.assertEqual(consider(self.x,"third",fake(),idle=lambda:False),"busy")
        self.assertEqual(self.db.run("SELECT count(*) FROM review_log").fetchone()[0],0)
        with self.assertRaises(ValueError):
            self.x.index_many(stories(),"C",5)

    def test_quota_survives_restart(self):
        self.x.index_many([episode("other",5,"别的经历只是在此占一个新位置。")],"B",6)
        for anchor in range(1,4):
            self.assertEqual(_reserve(self.db,[anchor],100),"reserved")
        reopened=Archive("fiction",self.path)
        try:
            self.assertEqual(_reserve(reopened,[4],110),"hourly_limit")
            self.assertEqual(_reserve(reopened,[4,2],4000),"recent_source")
            self.assertEqual(_reserve(reopened,[4],4000),"reserved")
        finally:
            reopened.db.close()

    def test_failed_model_does_not_repeat(self):
        def bad(*args):
            raise GenerationError("offline")
        self.assertEqual(consider(self.x,"third",bad,clock=lambda:7),"model_unavailable")
        self.assertEqual(consider(self.x,"third",bad,clock=lambda:10),"already_processed")

    def test_sweep_has_automatic_anchor_and_watermark(self):
        idle=lambda:True
        self.assertEqual(sweep(self.x,"B",fake(),clock=lambda:10,idle=idle),("ready",1))
        self.assertEqual(sweep(self.x,"B",fake(),clock=lambda:11,idle=idle)[1],2)
        self.assertEqual(sweep(self.x,"B",fake(),clock=lambda:12,idle=idle),("complete",0))
        self.x.index_many([episode("new",13,"我今天去看电影了。")],"B",13)
        self.assertEqual(sweep(self.x,"B",fake(),clock=lambda:15,idle=idle)[1],1)

    def test_suppression(self):
        for phrase in ("现在几点了？","这条消息别记，我喜欢喝茶。","我想知道明天会不会下雨。"):
            self.assertFalse(eligible(episode("e",5,phrase),"B"))
        self.assertTrue(eligible(episode("e",5,"我喜欢周末临时决定去哪里，不想让计划排满。"),"B"))

    def test_stream_partitions(self):
        groups=list(episodes([json.dumps(g[0]) for g in stories()]))
        self.assertEqual(groups,stories())


    def test_summary_is_a_hint_not_evidence(self):
        secret="不同于原句的通用检索词"
        def abstract(*args):
            return {"choice":secret,"goal":"方便召回"}
        self.assertEqual(enrich(self.x,"first",abstract,idle=lambda:True,clock=lambda:9),"indexed")
        self.assertEqual(enrich(self.x,"first",abstract,idle=lambda:True,clock=lambda:10),"seen")
        self.assertEqual(self.db.epoch,0)
        self.assertEqual(self.db.run("select count(*) from revision").fetchone()[0],0)
        m=fake()
        consider(self.x,"third",m,clock=lambda:11)
        self.assertTrue(m.calls)
        self.assertNotIn(secret,str(m.calls))

    def test_fresh_insert_gets_a_separate_page(self):
        always=lambda:True
        self.assertEqual(sweep(self.x,"B",fake(),max_rows=1,clock=lambda:7,idle=always),("ready",1))
        self.x.index_many([episode("new",8,"一句无关紧要的问候。")],"B",9)
        self.assertEqual(sweep(self.x,"B",fake(),clock=lambda:10,idle=always),("batch_complete",2))
        self.assertEqual(sweep(self.x,"B",fake(),clock=lambda:11,idle=always),("batch_complete",1))

    def test_frame_interleaved_erasure(self):
        def hook(*args):
            self.db.apply("d",self.db.epoch,10,"forget",root=opaque("episode","first"))
            return {"choice":"保留线索","goal":"独立尝试"}
        self.assertEqual(enrich(self.x,"first",hook,idle=lambda:True,clock=lambda:8),"stale")
        self.assertIsNone(self.x.lookup("first"))

    def test_limit_on_abstraction_even_when_no_result(self):
        self.x.index_many([episode("case4",5,"我希望亲自演奏一遍乐曲，找到新的节奏。"),
                           episode("case5",6,"我喜欢在外面走走，因为这里风景优美。")],"B",7)
        def blank(*args):
            return dict(choice="",goal="")
        for e in ("first","second","third","case4"):
            self.assertEqual(enrich(self.x,e,blank,idle=lambda:True,clock=lambda:9),"abstained")
        self.assertEqual(enrich(self.x,"case5",blank,idle=lambda:True,clock=lambda:10),"limited")

    def test_no_model_before_current_task_allowed(self):
        m=fake()
        s=consider(self.x,"third",m,mode="objective",clock=lambda:10)
        self.assertEqual(s,"quiet")
        self.assertEqual(m.calls,[])

    def test_worker_indexes_completed_input_only_when_requested(self):
        worker=Background(self.path,"fiction",Vector,fake(),resources=lambda:True)
        try:
            msg=episode("new-host-event",15,"我学游泳时更希望教练告诉我动作有何不同，自己下水练。")
            self.assertFalse(worker.submit_completed(msg,mode="execute"))
            self.assertTrue(worker.submit_completed(msg,mode="explore"))
            deadline=time.monotonic()+3
            while worker.last not in ("ready","skipped","unavailable") and time.monotonic()<deadline:
                time.sleep(.015)
            self.assertEqual(worker.last,"ready")
            self.assertIsNotNone(self.box.take("new-host-event",mode="explore"))
        finally:
            worker.close()
