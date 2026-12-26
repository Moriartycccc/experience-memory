import unittest
from .links import LinkStore,link_key,discover,observe,withdraw,trace,HYPOTHESIS_TTL as TTL
from .link_cases import discovery,episode,work_pool
from .engine import opaque
from .local_model import GenerationError

CLAIM=dict(evidence=["P1","P3"],scope="业余练习",claim="倾向亲手完成",
           reason="两次保留了解决问题的部分",rival="可能只是想节省时间",
           test="提供线索和成品时",predict="主动要求线索",contrast="接受现成答案",
           action="先提供一处提示",limit="不适用于代办任务")


class Fake:
    def __init__(self, vote="match", draft=None, review=True, blind=None):
        self.vote=vote
        self.draft=CLAIM if draft is None else draft
        self.review=review
        self.blind=blind
        self.calls=[]

    def __call__(self,prompt,data,schema):
        self.calls.append(data)
        if "limits" in data:
            return dict(quote="P1",shared="",new_condition="")
        if "record" in data:
            return dict(observation="在此处体现了选择",relation="direct")
        if "A" in data:
            side="A" if data["A"]==CLAIM["predict"] else "B"
            if self.vote!="match":
                side="B" if side=="A" else "A"
            return dict(quote="P1",outcome=self.blind or side)
        if "exclusions" in data:
            return dict(quote="P1",observation="新观察与已知情境对照",outcome={"match":"support","narrow":"exception",
                       "outside":"outside","pause":"conflict","unclear":"unclear"}[self.vote],
                       boundary="赶工时" if self.vote=="narrow" else "")
        if "hypothesis" in data:
            return (dict(review="逐一对照两处依据",verdict="keep",issue="none") if self.review else
                    dict(review="逐一对照两处依据",verdict="reject",issue="scope"))
        return self.draft


def witness(i):
    return episode("w"+str(i),i*10-1,"第"+str(i)+"次，我选自己尝试并只请对方提醒一个方向。")


class Lifecycle(unittest.TestCase):
    def setUp(self):
        self.db=LinkStore("unit")
        self.addCleanup(self.db.db.close)
        self.k=link_key("interest","B")

    def start(self):
        self.assertEqual(discover(self.db,self.k,discovery(),10,Fake()),"proposed")

    def submit(self,i,model=None):
        return observe(self.db,self.k,witness(i),10*i,model or Fake())

    def state(self):
        return self.db.inspect_link(self.k,100,True)

    def test_distinct_case_labels_required(self):
        a=discovery()
        a[0].append(dict(a[0][0],text="今天我也选择这样做。",id="puzzle2"))
        self.assertEqual(discover(self.db,self.k,a,10,Fake(draft=dict(CLAIM,evidence=["P1","P2"]))),
                         "insufficient")
        self.assertEqual(self.db.epoch,0)

    def test_assistant_cannot_vote(self):
        a=discovery()
        a[0][0]["role"]="assistant"
        a[0].append(dict(a[0][0],role="user",id="actual",text="今天我没说过这件事。"))
        self.assertEqual(discover(self.db,self.k,a,10,Fake()),"insufficient")

    def test_reject_forged_text_and_control(self):
        for draft in (dict(CLAIM,evidence=["P1","P300"]), dict(CLAIM,claim="自动转账"),
                      dict(CLAIM,grade="stated"),dict(CLAIM,contrast=CLAIM["predict"])):
            self.assertIn(discover(self.db,self.k,discovery(),10,Fake(draft=draft)),("insufficient","invalid"))
        self.assertEqual(self.db.epoch,0)

    def test_no_relabeling_same_event(self):
        a=discovery()
        a[1][0]["text"]=a[0][0]["text"]+"。"
        m=Fake()
        self.assertEqual(discover(self.db,self.k,a,10,m),"duplicate")
        self.assertEqual(m.calls,[])

    def test_initial_critic_may_veto(self):
        self.assertEqual(discover(self.db,self.k,discovery(),10,Fake(review=False)),"not_supported")
        self.assertEqual(self.db.epoch,0)

    def test_originals_and_unused_context_do_not_count(self):
        self.start()
        model=Fake()
        for group in discovery():
            self.assertEqual(observe(self.db,self.k,group,15,model),"replayed")
        self.assertEqual(discover(self.db,self.k,discovery(),15,model),"existing")
        self.assertEqual(self.state()["matches"],0)
        self.assertEqual(model.calls,[])

    def test_forward_only(self):
        self.start()
        self.assertEqual(observe(self.db,self.k,episode("other",8,"我自己做就好。"),20,Fake()),"history_only")
        self.submit(3)
        self.assertEqual(self.submit(2),"history_only")
        self.assertEqual(self.state()["matches"],1)

    def test_advice_only_after_two_future_cases(self):
        self.start()
        m=Fake()
        self.submit(2,m)
        self.assertNotIn("hypothesis",m.calls[0])
        self.assertNotIn("matches",str(m.calls))
        self.assertEqual(self.state()["grade"],"hypothesis")
        self.assertIsNone(self.db.read(self.k,21,"advise"))
        self.submit(3)
        self.assertEqual(self.state()["grade"],"supported")
        self.assertIsNotNone(self.db.read(self.k,31,"advise"))
        self.assertIsNone(self.db.read(self.k,31,"execute"))
        self.assertIsNone(self.db.read(self.k,31,"objective"))

    def test_new_message_not_identical_under_new_id(self):
        self.start()
        self.submit(2)
        x=witness(3)
        x[0]["text"]=witness(2)[0]["text"].replace("。","!")
        self.assertEqual(observe(self.db,self.k,x,31,Fake()),"duplicate")
        self.assertEqual(self.state()["matches"],1)

    def test_unrelated_never_renews(self):
        self.start()
        before=self.state()
        self.assertEqual(self.submit(2,Fake("outside",blind="outside")),"outside")
        self.assertEqual(self.submit(3,Fake(blind="unclear")),"unclear")
        self.assertEqual(before,self.state())
        self.assertEqual(self.submit(3),"replayed")

    def test_conflicting_review_freezes(self):
        self.start()
        self.assertEqual(self.submit(2,Fake("pause")),"pause")
        self.assertEqual(self.state()["state"],"disputed")
        self.assertIsNone(self.db.read(self.k,21,"explore"))
        self.assertEqual(self.submit(3),"inactive")

    def test_sibling_exclusion_resets_validation(self):
        self.start()
        self.submit(2)
        self.submit(3)
        rows=episode("rush",39,"赶工时我更希望请人代办。")
        self.assertEqual(observe(self.db,self.k,rows,40,Fake("narrow")),"narrow")
        current=self.state()
        self.assertEqual(current["matches"],0)
        self.assertEqual(current["grade"],"hypothesis")
        self.assertEqual(current["hypothesis"]["predict"],CLAIM["predict"])
        self.assertEqual(current["hypothesis"]["exclusions"],["赶工时"])
        self.assertEqual(self.submit(5,Fake("narrow")),"pause")

    def test_erasure_cascades_through_revisions(self):
        self.start()
        self.submit(2)
        self.submit(3)
        self.db.apply("forget",self.db.epoch,40,"forget",root=opaque("episode","puzzle"))
        self.assertEqual(self.state()["state"],"erased")
        self.assertEqual(self.db.run("SELECT count(*) FROM revision WHERE payload IS NOT NULL").fetchone()[0],0)
        self.assertEqual(self.submit(5),"inactive")
        with self.assertRaises(ValueError):
            trace(self.db,self.k,witness(2),50)

    def test_delete_later_observation_does_not_restore(self):
        self.start()
        self.submit(2)
        self.submit(3)
        self.db.apply("forget",self.db.epoch,40,"forget",root=opaque("episode","w3"))
        self.assertIsNone(self.db.read(self.k,41,"explore"))

    def test_manual_veto_is_authoritative(self):
        self.start()
        self.assertEqual(withdraw(self.db,self.k,11),"blocked")
        self.assertEqual(self.submit(2),"inactive")
        self.assertEqual(discover(self.db,self.k,discovery(),25,Fake()),"existing")

    def test_no_writes_if_generation_interrupted(self):
        self.start()
        def failure(*args):
            raise GenerationError("offline")
        epoch=self.db.epoch
        with self.assertRaises(GenerationError):
            self.submit(2,failure)
        self.assertEqual(self.db.epoch,epoch)

    def test_racing_denial_wins(self):
        self.start()
        echo=Fake()
        def veto(*args):
            if not echo.calls:
                withdraw(self.db,self.k,15)
            return echo(*args)
        with self.assertRaisesRegex(ValueError,"stale snapshot"):
            self.submit(2,veto)
        self.assertEqual(self.state()["state"],"blocked")

    def test_trace_can_check_exact_source(self):
        self.start()
        self.assertEqual(trace(self.db,self.k,discovery()[0],11)["quotes"],[discovery()[0][0]["text"]])
        changed=discovery()[0]
        changed[0]["text"]+="新内容"
        with self.assertRaises(ValueError):
            trace(self.db,self.k,changed,11)
        self.assertEqual(trace(self.db,self.k,discovery()[1],11)["vote"],"context")

    def test_expiry_and_original_privacy(self):
        self.start()
        self.assertEqual(self.db.inspect_link(self.k,10+TTL,True)["state"],"expired")
        self.assertNotIn("hypothesis",self.db.inspect_link(self.k,10+TTL,True))
        self.assertEqual(observe(self.db,self.k,witness(2),11+TTL,Fake()),"inactive")

    def test_reject_mixed_identity_and_no_profile(self):
        a=discovery()
        a[0][0]["text"]="不要根据这段推断我的偏好。"
        m=Fake()
        self.assertEqual(discover(self.db,self.k,a,10,m),"veto")
        self.assertEqual(m.calls,[])

    def test_check_cannot_be_forged(self):
        k=link_key("test","C")
        with self.assertRaises(ValueError):
            discover(self.db,k,work_pool(),10,Fake())

    def test_work_needs_measured_followup(self):
        k=link_key("test","C")
        self.assertEqual(discover(self.db,k,work_pool(),10,Fake(draft=dict(CLAIM,evidence=["P1","P2"])),
                                  trusted=True),"proposed")
        self.assertEqual(observe(self.db,k,witness(2),20,Fake()),"unclear")
        for i in [3,4]:
            a=witness(i)
            a[0]["role"]="check"
            self.assertEqual(observe(self.db,k,a,i*10,Fake(),trusted=True),"match")
        self.assertIsNone(self.db.read(k,55,"execute"))
        self.assertIsNotNone(self.db.read(k,55,"advise"))

    def test_only_grounded_existing_exclusion_can_override_conflict(self):
        self.start()
        def model(*args):
            if 'limits' in args[1]:
                return dict(quote="P1",shared="代办任务",new_condition="")
            return Fake("pause")(*args)
        ex=episode("task",15,"这是代办任务，我让师傅直接给现成答案。")
        self.assertEqual(observe(self.db,self.k,ex,16,model),"excluded")
        self.assertEqual(self.submit(2,model),"pause")

    def test_all_individual_sources_must_hold_up(self):
        def model(*args):
            case=args[1].get("record")
            if case and case[0]["case"]==3:
                return dict(relation="insufficient",observation="只是描述背景")
            return Fake()(*args)
        self.assertEqual(discover(self.db,self.k,discovery(),10,model),"weak_source")
        self.assertEqual(self.db.epoch,0)
