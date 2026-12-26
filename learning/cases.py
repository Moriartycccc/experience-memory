"""Public fictional episodes. No private recordings or preset topic labels."""
import json
from .episodes import reflect_into
from .reflect import drafts
from spec.reference import Store


CASES = {
    "film": ("B",[
        ("user","剪这个小片时我把最后那段台词拿掉了。"),
        ("assistant","你是不是更喜欢节奏紧凑，想把片子剪短？"),
        ("user","反而多留了十秒。让观众自己从桌上两副碗筷看出来，比较有意思。"),
        ("user","昨天改另一个结尾也是，旁白一解释我就觉得可惜。")]),
    "deadline": ("B",[
        ("user","剪这个小片时我把最后那段台词拿掉了。"),
        ("assistant","你是不是更喜欢节奏紧凑，想把片子剪短？"),
        ("user","没有。只是这次字幕有错，来不及返工。别从这个例子猜我的剪辑偏好。")]),
    "proxy": ("B",[
        ("user","这周选了好几家儿童用餐区很大的餐厅。"),
        ("assistant","以后我给你推荐有儿童区的店。"),
        ("user","是同事让我给他们聚会找的，跟我自己喜欢什么没关系。")]),
    "work": ("C",[
        ("user","印展签前我们在屏幕上把中英文都读过一遍，没找到错。"),
        ("check","第一批贴上墙后，最下面一行说明被展柜挡住了。"),
        ("user","下一批先用纸按实物大小贴在实际位置，再请人沿参观路线走一遍。"),
        ("check","试贴发现箭头也被挡住。调整高度后，沿路线复查，箭头和末行均能看见。")]),
    "noise": ("B",[
        ("user","下午几点了？"),("assistant","三点。"),("user","知道了，谢谢。")]),
}


def messages(name):
    return [dict(id=f"{name}-{n}",role=role,text=text,at=100+n,episode=name)
            for n,(role,text) in enumerate(CASES[name][1])]


def replay(model):
    for name,(kind,_) in CASES.items():
        db=Store("fiction")
        try:
            outcome=reflect_into(db,messages(name),kind,model,200,verified=True)
            items=drafts(db,200,True)
            print(json.dumps({"case":name,"outcome":outcome,
                              "result":items[0] if items else None},ensure_ascii=False),flush=True)
        finally:
            db.db.close()


if __name__=="__main__":
    import argparse
    from .local_model import LocalChat
    p=argparse.ArgumentParser()
    p.add_argument("--port",type=int,default=8080)
    p.add_argument("--model",default="local")
    args=p.parse_args()
    replay(LocalChat(args.port,args.model))
