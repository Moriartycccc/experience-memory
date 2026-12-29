"""Offline behavioral checks. No personal data, real model, network, or hooks required."""
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

from . import insights as ins
from .automatic import process, open_store
from .context import read
from .history import store_excerpt, forget_source, find
from .review import overview
from .worker import run
from .desk import handle


class Fiction:
    def __init__(self):
        self.calls=[]
        self.verdict="direct"
        self.relation="unrelated"
        self.bad=False

    def __call__(self,system,data,schema):
        self.calls.append((system,data))
        if system==ins.SCREEN:
            return {k:"life" for k in data["messages"]}
        if system==ins.DRAFT:
            return {"notes":[dict(kind="creative",topic="展览灯光",
                summary="希望展览灯光能保留纸张细微的纹理",scope="下次策划展览时",
                evidence=["S100" if self.bad else "S1"])]}
        if system==ins.REVIEW:
            return {"basis":"当事人提到照明需求","verdict":self.verdict}
        if system==ins.LAST_LOOK:
            return {"anchor":data["utterance"][:6],"result":"specific"}
        if system==ins.RELATE:
            return {"basis":"两段的取舍不同","relation":self.relation}
        if "parts" in data:
            return {}
        raise AssertionError("unexpected call")


class Learning(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base=Path(folder.name)
        self.path=self.base/"test.sqlite"
        self.m=Fiction()
        self.space="example"

    def save(self,text="这回展览希望光线能照出纸张表面一丝一丝的纹理。",turn=1):
        text=text.replace("这回","下次")
        store_excerpt(self.path,self.space,dict(prompt=text,session_id="a",turn_id=str(turn)),text,100+turn)

    def scan(self):
        return run(self.path,self.space,all_history=True,model=self.m)

    def prompt(self,text,i):
        return process(dict(session_id="tmp",turn_id=str(i),prompt=text,cwd=str(self.base),
                       hook_event_name="UserPromptSubmit"),self.path,self.space,self.base,100+i)

    def test_independent_extraction_and_citation(self):
        self.save()
        self.save("我靠窗坐只是为了离插座近一些。",2)
        info=self.scan()
        self.assertEqual(info["states"],{"reference":1})
        for sys,data in self.m.calls:
            if sys==ins.DRAFT:
                self.assertNotIn("messages",data)
                self.assertFalse("纸张" in str(data) and "插座" in str(data))
        card=ins.view(self.path,self.space,1,proof=True)[0]
        self.assertIn(card["sources"][0]["quote"],card["sources"][0]["excerpt"])
        self.assertEqual(self.scan()["calls"],0)
        self.assertEqual(read(self.path,self.space,{},200)["items"],[])
        notice=self.prompt("请帮我考虑展览灯光",3)
        self.assertIn("em.py card 1",notice)
        self.assertNotIn("纸张",notice)
        self.assertEqual(self.prompt("请介绍如何冲泡茶叶",4),"")
        self.assertEqual(self.prompt("这次不参考展览灯光",5),"")

    def test_abstain_on_unverified_or_wrong_citations(self):
        self.save()
        self.m.bad=True
        self.assertFalse(self.scan()["states"])
        self.assertFalse(any(k==ins.REVIEW for k,_ in self.m.calls))
        self.m.bad=False
        self.save("展览灯光经过调整才合适。",2)
        self.m.verdict="reject"
        self.assertFalse(self.scan()["states"])

    def test_tentative_mute_and_confirm(self):
        self.save("我可能偏爱展览灯光柔和一点。")
        self.assertEqual(self.scan()["states"],{"tentative":1})
        self.assertFalse(ins.lookup(self.path,self.space,"帮我选择展览灯光"))
        ins.edit(self.path,self.space,1,1,"confirm","希望展览灯光柔和一点")
        self.assertEqual(ins.lookup(self.path,self.space,"帮我选择展览灯光"),[1])
        with self.assertRaises(ValueError):
            ins.edit(self.path,self.space,1,1,"dismiss")
        ins.edit(self.path,self.space,1,2,"mute")
        self.assertFalse(ins.lookup(self.path,self.space,"帮我选择展览灯光"))
        self.assertFalse(find(self.path,self.space,"展览灯光",automatic=True))
        ins.edit(self.path,self.space,1,3,"restore")
        self.assertEqual(ins.report(self.path,self.space)["states"],{"confirmed":1})

    def test_queue_without_foreground_generation(self):
        (self.base/"model.enabled").touch()
        with patch("learning.worker.wake") as wake:
            self.prompt("展览灯光应能照出纸张纹理。",1)
            self.assertEqual(wake.call_count,1)
            self.assertEqual(ins.report(self.path,self.space)["jobs"],{"pending":1})
            self.prompt("这次只用小灯",2)
            self.prompt("别记我今天说的这句话",3)
            self.assertEqual(wake.call_count,1)
        self.assertEqual(run(self.path,self.space,model=self.m)["states"],{"reference":1})
        self.assertEqual(overview(self.path,self.space)["cards"][0]["kind"],"creative")
        self.assertEqual(handle(self.path,self.space,dict(op="card",id=1))["topic"],"展览灯光")

    def test_forget_cascades_and_stale_worker_cannot_restore(self):
        self.save()
        self.scan()
        forget_source(self.path,self.space,1,200)
        self.assertFalse(ins.view(self.path,self.space))
        self.assertFalse(ins.report(self.path,self.space)["jobs"])
        self.save()
        self.assertFalse(self.scan()["states"])

    def test_duplicate_and_direct_rules_not_promoted_twice(self):
        self.save()
        self.save(turn=2)
        self.prompt("以后回答简洁。",3)
        out=self.scan()
        self.assertEqual(out["jobs"]["duplicate"],1)
        self.assertEqual(out["jobs"]["existing"],1)
        self.assertEqual(out["states"],{"reference":1})

    def test_unrelated_paraphrase_cannot_be_used_as_reference(self):
        self.save("桌上那盏小灯让我想起雨夜的图书馆。")
        self.assertEqual(self.scan()["states"],{"tentative":1})
        self.assertFalse(ins.lookup(self.path,self.space,"展览灯光"))

    def test_vague_option_is_not_a_preference(self):
        self.save("还是方案 A 吧")
        self.assertFalse(self.scan()["states"])

    def test_links_are_tentative_and_lose_deleted_evidence(self):
        self.save()
        self.save("我希望展览灯光更均匀一些。",2)
        db=open_store(self.path,self.space)
        try:
            ins.schedule(db)
            for n in (1,2):
                r=db.run("SELECT * FROM recollection WHERE id=?",(n,)).fetchone()
                ins.put(db,dict(kind="project",topic="展览灯光",summary="展览灯光细节"+str(n),
                                scope="布展时",state="reference",detail={}),100+n,[(n,r["excerpt"])])
            self.m.relation="related"
            details=dict(scope="展览灯光",claim="希望保留纸张纹理",limit="其他场合未必适用",rival="可能是个展的特例")
            with patch.object(ins,"common_problem",return_value=True),patch.object(ins,"propose",
                      return_value=("proposed",(details,{},[]))):
                ins.combine(db,self.m)
                ins.combine(db,self.m)
            self.assertEqual(ins.report(self.path,self.space)["linked"],1)
            link=next(x for x in ins.view(self.path,self.space,proof=True) if x["kind"]=="link")
            self.assertEqual(link["state"],"tentative")
            self.assertEqual(len(link["sources"]),2)
            self.assertNotIn(link["id"],ins.lookup(self.path,self.space,"展览灯光"))
        finally:
            db.db.close()
        forget_source(self.path,self.space,2,230)
        self.assertEqual(ins.report(self.path,self.space)["linked"],0)
        self.assertEqual(len(ins.view(self.path,self.space)),1)

    def test_literal_fallback_keeps_scope_and_correction(self):
        text="我喜欢在雨天练琴，因为能听到屋檐的水声。其他的事情以后再说。"
        def select(prompt,data,schema):
            if prompt==ins.LITERAL:
                return {"evidence":["S1","S2"],"topic":"雨天练琴"}
            return self.m(prompt,data,schema)
        card=ins.literal_fallback({"excerpt":text},select)[0]
        self.assertEqual(card["summary"],card["quote"])
        self.assertIn(card["summary"],text)

    def test_unsupported_authorization_and_transient_moods(self):
        self.assertFalse(ins.calibrate("不用检查直接运行",dict(summary="以后跳过验证",topic="流程",scope="各类任务")))
        self.assertFalse(ins.calibrate("我今天很累",dict(summary="存在情绪问题",topic="心情",scope="所有场景")))

    def test_confirmation_question_does_not_create_a_preference(self):
        self.save("展览灯光只要能照清楚纸张的纹理就够了吧")
        self.assertEqual(self.scan()["states"],{"tentative":1})
        self.assertFalse(ins.lookup(self.path,self.space,"展览灯光"))
        db=open_store(self.path,self.space)
        try:
            db.run("UPDATE reflection SET state='reference'")
            self.assertEqual(ins.quarantine_questions(db),1)
            self.assertEqual(ins.quarantine_questions(db),0)
        finally:
            db.db.close()
        ins.edit(self.path,self.space,1,2,"confirm")
        self.assertEqual(self.scan()["states"],{"confirmed":1})
        self.assertTrue(ins.lookup(self.path,self.space,"展览灯光"))

    def test_confirmation_question_with_ellipsis_stays_tentative(self):
        self.save("展览灯光只要能照清楚纸张的纹理就够了吧……你觉得呢")
        self.assertEqual(self.scan()["states"],{"tentative":1})
        self.assertFalse(ins.lookup(self.path,self.space,"展览灯光"))
        db=open_store(self.path,self.space)
        try:
            db.run("UPDATE reflection SET state='reference'")
            self.assertEqual(ins.quarantine_questions(db),1)
        finally:
            db.db.close()
        self.assertFalse(ins.lookup(self.path,self.space,"展览灯光"))

    def test_question_does_not_override_user(self):
        from learning.automatic import checking_assumption,extract
        self.assertTrue(checking_assumption("用浅色就行了吧，还是深色？"))
        self.assertTrue(checking_assumption("用浅色就可以了吧……我也没想好"))
        self.assertTrue(checking_assumption("用浅色就可以了吧..."))
        self.assertFalse(checking_assumption("以后回答简洁一点吧"))
        self.assertIsNotNone(extract("以后回答简洁一点吧"))
        self.assertIsNone(extract("我喜欢书法吧"))

    def test_failure_leaves_job_pending(self):
        self.save()
        def unavailable(*args):
            raise RuntimeError
        with self.assertRaises(RuntimeError):
            run(self.path,self.space,all_history=True,model=unavailable)
        self.assertEqual(ins.report(self.path,self.space)["jobs"],{"pending":1})
        self.assertEqual(self.scan()["states"],{"reference":1})

    def test_conflict_is_quarantined(self):
        self.save()
        self.save("我希望展览灯光更均匀一些。",2)
        db=open_store(self.path,self.space)
        try:
            ins.schedule(db)
            for n,t in [(1,"展览灯光要柔和"),(2,"展览灯光要强烈")]:
                ins.put(db,dict(kind="project",topic="展览灯光",summary=t,scope="布展前",
                                state="reference",detail={}),100+n,[(n,"展览")])
            self.m.relation="changed"
            ins.combine(db,self.m)
            ins.combine(db,self.m)
            self.assertEqual(ins.report(self.path,self.space)["states"],{"conflict":2})
            self.assertFalse(ins.lookup(self.path,self.space,"展览灯光"))
        finally:
            db.db.close()
