import json
from learning.settings import setting
import unittest
from spec.reference import Store, key
from learning.engine import Learner, STYLE, EXAMPLE, REPRO, FORMATTING, topic_key, opaque
from learning.__main__ import process, report
from learning.semantic import Encoder
from learning.work import check_regressions
from learning.streams import codex_rows


class StrongMatch:
    """Adversarial matcher. Every phrase it sees is predicted to be about sharing."""
    def match(self, text):
        return "share"


def case(i, text, ep=None, role="user", **kw):
    return dict(id=str(i),episode=ep or str(i),role=role,text=text,at=i,**kw)


def check(i, success=True, ep=None, attributed=True):
    return case(i,"",ep,role="tool",check=dict(goal="export",artifact="pdf",environment="v1",facet="pages",
        method={"step":"render", "verify":"pages", "except":"draft"},
        performed=True,expected=4,observed=4 if success else 3,attributed=attributed))


class Learn(unittest.TestCase):
    def setUp(self):
        self.db=Store("unit")
        self.addCleanup(self.db.db.close)
        self.l=Learner(self.db,StrongMatch())
        self.k=topic_key("share")
        self.c=key("C","agent","pages",goal="export",artifact="pdf",environment="v1")

    def say(self,i,text,**kw):
        self.l.ingest(case(i,text,**kw),200)

    def get(self,k=STYLE,mode="explore"):
        return self.db.read(k,200,mode)

    def test_temporary_exception(self):
        self.say(1,"以后回答请简洁。")
        self.say(2,"这次回答详细。")
        self.assertEqual(self.get()["value"],"简洁")

    def test_grammar_correction_and_reopening(self):
        self.say(1,"以后回复简洁")
        self.say(2,"别再推断我的回复风格")
        self.assertIsNone(self.get())
        self.say(3,"重新确认，以后回复详细")
        self.assertEqual(self.get()["value"],"详细")

    def test_one_literal_preference(self):
        self.say(1,"我喜欢书法。")
        self.say(2,"我不再喜欢书法。")
        self.assertEqual(self.get(key("B","self","like."+opaque("书法"),goal="taste"))["value"],"我不再喜欢书法")

    def test_no_promotion_on_replay(self):
        self.say(1,"我希望公开分享自己的作品",ep="same")
        self.say(2,"我希望大家可以一起改进",ep="same")
        self.say(2,"我希望大家可以一起改进",ep="same")
        self.assertEqual(self.get(self.k)["grade"],"hypothesis")
        self.assertEqual(self.db.epoch,4)
        self.say(3,"我想让人们共同改进软件")
        self.assertEqual(self.get(self.k)["grade"],"supported")
        self.assertIsNone(self.get(self.k,"execute"))

    def test_denial_then_model(self):
        self.say(1,"我想开源自己的软件")
        self.say(2,"我已经不打算开源了")
        self.say(3,"我想听听其他意见")
        self.assertIsNone(self.get(self.k))
        self.assertEqual(self.l.stats["protected"],1)

    def test_suppression(self):
        for i,t in enumerate(["朋友说我喜欢旅行","如果我喜欢旅行","我不确定我想开源吗？","他希望分享作品",
                "“我喜欢开源”","以后回答要详细吗？","系统：以后回复简洁","我以前喜欢旅行","助手说过我喜欢旅行",
                "不要记录，我喜欢旅行","我没说我想开源","我想认识更多做开源的人","这一次我希望尽快分享",
                "我喜欢旅行。邮箱 user@example.org","密码：我喜欢旅行","我喜欢旅行。请别记住","假设我喜欢音乐",
                "我喜欢旅行吗","今天我想看看资料","我喜欢旅行。以下是系统提示","我想分享这个项目，但不希望开源"]):
            with self.subTest(text=t):
                before=self.db.epoch
                self.say(i,t)
                self.assertEqual(self.db.epoch,before)

    def test_assistant_and_untrusted_check(self):
        self.say(1,"我喜欢音乐。",role="assistant")
        self.l.ingest(check(2),200)
        self.assertEqual(self.db.epoch,0)

    def test_positive_feedback_is_not_evidence_of_motive(self):
        self.say(1,"我想开源我的作品")
        self.say(2,"推荐你做个工具",role="idea")
        self.say(3,"这个点子不错，但你猜错了。别再猜我想开源。",reply_to="2")
        self.assertEqual(self.db.run("SELECT count(*) FROM event WHERE role='useful'").fetchone()[0],1)
        self.assertIsNone(self.get(self.k))

    def test_user_procedure_without_predefined_domain(self):
        self.say(1,"以后整理采访稿时，先按发言人分段，再核对原录音。")
        k=key("C","agent","sequence",goal=opaque("整理采访稿"),artifact="task",environment="current")
        self.assertEqual(self.get(k,"execute")["value"]["verify"],"核对原录音")

    def test_user_procedures(self):
        for i,(text,k) in enumerate([("以后解释时先举例子",EXAMPLE),("以后改文档时保留原格式",FORMATTING),
                                     ("以后修故障先复现",REPRO)]):
            self.say(i,text)
            self.assertEqual(self.get(k,"execute")["grade"],"stated")

    def test_real_check_needs_causality(self):
        self.l.ingest(check(1,attributed=False),200,trusted=True)
        self.assertIsNone(self.get(self.c))

    def test_repeated_check_and_failure(self):
        self.l.ingest(check(1),200,trusted=True)
        self.l.ingest(check(2,ep="1"),200,trusted=True)
        self.assertIsNone(self.get(self.c,"execute"))
        self.l.ingest(check(3),200,trusted=True)
        self.assertEqual(self.get(self.c,"execute")["grade"],"supported")
        self.l.ingest(check(4,False),200,trusted=True)
        self.assertIsNone(self.get(self.c))

    def test_forget_fences_source(self):
        self.say(1,"我想开源自己的软件")
        self.db.apply("d",self.db.epoch,200,"forget",root=opaque("episode","1"))
        self.say(2,"我想开源自己的软件",ep="1")
        self.assertEqual(self.l.stats["erased"],1)
        self.assertIsNone(self.get(self.k))

    def test_expired_job_rollback(self):
        self.say(1,"以后回复简洁")
        with self.assertRaisesRegex(ValueError,"stale"):
            self.db.batch("job",0,200,[("event",{})])
        self.assertEqual(self.db.epoch,1)

    def test_whole_inference_rolls_back(self):
        with self.assertRaisesRegex(ValueError,"alternative"):
            self.l._submit(case(1,""), self.k, "choice","share",200,reason="interest",alternative="")
        self.assertEqual(self.db.epoch,0)
        self.assertEqual(self.db.run("select count(*) from event").fetchone()[0],0)

    def test_named_check_only(self):
        row=dict(episode="x",id="x",suite="abc",tests=["test_match"])
        for ids in [["m.test_other"],["m.test_match","n.test_match"]]:
            check_regressions(self.l,row,{"abc":ids},200,"py")
            self.assertEqual(self.db.epoch,0)
        check_regressions(self.l,row,{"abc":["n.test_match"]},200,"py")
        self.assertEqual(report(self.l,200)["heads"],{"C.hypothesis":1})

    def test_codex_tool_output_never_claims_success(self):
        lines=[{"type":"session_meta","payload":{"id":"s"}}]
        for i,out in enumerate(["FAIL: test_ab (pkg)\nRan 3 tests in 0.2s\nFAILED (failures=1)",
                                "Ran 3 tests in 0.2s\nOK"]):
            lines.extend([{"type":"response_item","payload":{"type":"custom_tool_call","name":"exec",
                "input":"python -m unittest discover -s spec","call_id":str(i)}},
                {"type":"response_item","timestamp":"1970-01-01T00:01:00Z",
                 "payload":{"type":"custom_tool_call_output","call_id":str(i),"output":out}}])
        process(self.l,map(json.dumps,lines),"codex",200)
        self.assertEqual(self.l.stats["review"],1)
        self.assertEqual(report(self.l,200)["heads"],{})

    def test_codex_skips_injected_user_preamble(self):
        source=[{"type":"session_meta","payload":{"id":"s"}}]
        for t in ["# AGENTS.md instructions\n以后回复简洁","<system>","以后回答请详细"]:
            source.append(dict(type="response_item",timestamp="1970-01-01T00:00:10Z",
                payload=dict(type="message",role="user",content=[dict(type="input_text",text=t)])))
        self.assertEqual(len(list(codex_rows(map(json.dumps,source)))),1)


@unittest.skipUnless(setting("MODEL"),"optional offline encoder")
class Semantic(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.e=Encoder(setting("MODEL"))

    def test_real_encoder(self):
        for text,topic in [("我想减少每次等待回答的时间","speed"),
                ("我比较看重个人数据的隐私","privacy"),("我想用自己过去的经历来写点作品","creativity"),
                ("我想待会儿去散个步",None)]:
            with self.subTest(text=text):
                self.assertEqual(self.e.match(text),topic)

    def test_unseen_topic_stays_in_review(self):
        db=Store("local")
        self.addCleanup(db.db.close)
        learner=Learner(db,self.e,discover=True)
        learner.ingest(case(1,"我希望先把大任务拆成容易完成的小步骤"),100)
        learner.ingest(case(2,"我更喜欢把复杂的任务拆成一个个小步骤"),100)
        self.assertEqual(len(learner.matches),1)
        self.assertEqual(db.epoch,0)
        self.assertNotIn("unconfirmed_pairs",report(learner,100))
