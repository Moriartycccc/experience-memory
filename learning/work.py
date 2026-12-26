"""Regression lessons. A transcript can nominate a case but never run a command."""
import re
from .engine import opaque, require


def propose(store, row, now):
    for name in row["tests"]:
        if not re.fullmatch(r"test_[A-Za-z0-9_]{1,115}", name):
            continue
        eid = opaque("nomination",row["id"],name)
        store.apply("review:"+eid,store.epoch,now,"event",eid=eid,
                    root=opaque("episode",row["episode"]),actor="model",role="idea",
                    happened=row["at"],value={"suite":row["suite"],"test":name,
                    "count":row["size"],"status":"requires_named_check"})


def check_regressions(learner, row, verified, now, environment):
    """verified is a map of suite -> exact successful test ids from a trusted runner.
    Passing the guard is evidence that it runs now, not that it solved the bug."""
    ids=verified.get(row["suite"],())
    for name in row["tests"]:
        matches=[x for x in ids if x.rsplit(".",1)[-1]==name]
        if len(matches)!=1 or not re.fullmatch(r"test_[A-Za-z0-9_]{1,115}",name):
            continue
        test=matches[0]
        require(re.fullmatch(r"[\w.]{1,170}",test),"invalid test identifier")
        method={"step":"回归时单独复查 "+name.replace("_"," ")+" ["+opaque(test)[:10]+"]",
                "verify":"确认该测试实际执行、未跳过且断言通过",
                "except":"适用模块或测试语义改变时重新审核"}
        item={"id":opaque(row["id"],test,environment),"episode":row["episode"],
              "role":"tool","at":now,
              "check":{"goal":"regression","artifact":"python","environment":environment,
                       "facet":"guard."+opaque(test),"performed":True,"attributed":True,
                       "expected":True,"observed":True,"method":method}}
        learner.ingest(item,now,trusted=True)
