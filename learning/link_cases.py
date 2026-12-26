"""Fictional streams, timestamped so discovery precedes every validation event."""
from .links import LinkStore,link_key,discover,observe,withdraw


def episode(name,at,text,role="user"):
    return [dict(id=name+"-1",episode=name,at=at,role=role,text=text)]


def discovery():
    return [
        episode("puzzle",1,"拼图卡住时朋友拿起一块要替我放上去，我拦住了。告诉我去找什么颜色就好，自己试出来才好玩。"),
        episode("train",2,"昨晚列车晚点，我到站的时候便利店已经打烊了。"),
        episode("song",3,"我在练一首曲子。老师直接示范整句我就只会照着弹。后来他只指出哪一拍不对，我自己琢磨，反倒很有成就感。")
    ]


def followups():
    return [
        episode("weather",11,"下午下雨了，回来时买了一把伞。"),
        episode("code",21,"业余写小程序的时候我没看现成代码，只让同伴指出出错的那一行。我想亲手找出原因。"),
        episode("cooking",31,"周末试烤面包，我请师傅提醒我该观察哪个变化，不想让他直接给出时间和温度。靠自己试才有趣。"),
        episode("deadline",41,"可昨天接了必须马上交付的急活，我直接请同伴把整段程序改好。赶截止时间时我要的是现成的解法，根本没空自己摸索。"),
        episode("change",51,"我改主意了。现在即使时间充足、只是玩谜题或练琴，我也希望先看完整答案再照着试，不再想先自己摸索。")
    ]


def distractors():
    return [
        episode("print",1,"把那本书印成纸质的，是因为合同规定必须签纸质原件。我本人没有纸质阅读偏好。"),
        episode("tablet",2,"我也买了纸质画册，是收藏插画师的签名，平日阅读一直用平板。"),
        episode("tickets",3,"那张票是机器自动打印的，我没有选过票的形式。")
    ]


def work_pool():
    return [
        episode("cards",1,"展签在电脑上能看清，实际贴好后第一排观众挡住了说明。先在展场做等大样张，从观众位置检查才发现遮挡。","check"),
        episode("sound",2,"直播前监听耳机声音正常，观众端没有嘉宾声音。通过观众账号实际收听才发现嘉宾音轨没推送。","check")
    ]


def run(model):
    """Replay a clock, not a statistical evaluation of model performance."""
    db=LinkStore("fictional")
    k=link_key("first","B")
    try:
        def snapshot(t,vote):
            return dict(at=t,vote=vote,**db.inspect_link(k,t,True))
        out=[snapshot(10,discover(db,k,discovery(),10,model))]
        for i,rows in enumerate(followups()):
            t=20+10*i
            out.append(snapshot(t,observe(db,k,rows,t,model)))
        if out[-1]["state"] in ("disputed","live"):
            out.append(snapshot(70,withdraw(db,k,70)))
        return out
    finally:
        db.db.close()


if __name__=="__main__":
    import argparse
    import json
    from .local_model import LocalChat
    parser=argparse.ArgumentParser()
    parser.add_argument("--port",type=int,default=8080)
    parser.add_argument("--model",default="local")
    args=parser.parse_args()
    print(json.dumps(run(LocalChat(args.port,args.model)),ensure_ascii=False,indent=2))
