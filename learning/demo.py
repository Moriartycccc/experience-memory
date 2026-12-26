"""Two short examples, using invented inputs. No database or network required."""
import argparse
from spec.reference import Store, key
from .engine import Learner, STYLE, topic_key
from .semantic import Encoder


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--model")
    args=p.parse_args()
    db=Store("demo")
    l=Learner(db, Encoder(args.model) if args.model else None)
    scope=key("C","agent","columns",goal="export",artifact="csv",environment="v1")
    def show(k):
        v=db.read(k,100,"explore")
        print("  ",v["grade"] if v else "停用或无结果",v["value"] if v else "")
    for i,text in enumerate(["以后回答请简洁。","这次回答详细。","以后回答请详细。","我希望你讲原理时配上一个真实案例"]):
        print(text)
        l.ingest(dict(id="q"+str(i),episode="conversation",role="user",at=i,text=text),100)
        show(STYLE if i<3 else topic_key("examples"))
    for i, (episode,result) in enumerate([("job1","007"),("job1","007"),("job2","007"),("job3","7")]):
        print(episode, "观察值",result)
        check=dict(goal="export",artifact="csv",environment="v1",facet="columns",
                   method={"step":"编号按文本写出","verify":"读回编号仍保留前导零","except":"不适用于数值计算列"},
                   performed=True,attributed=True,expected="007",observed=result)
        l.ingest(dict(id="t"+str(i),episode=episode,role="tool",at=10+i,check=check),100,trusted=True)
        show(scope)
    db.db.close()


if __name__=="__main__":
    main()
