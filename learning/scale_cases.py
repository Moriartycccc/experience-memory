"""Deterministic fictional data. These cases are development probes, not a population sample."""
from .link_cases import episode, discovery, followups, distractors, work_pool

OBJECTS="月历 灯罩 画册 单据 桌椅 吊牌 背包 外套 门锁 钥匙 车票 床单 台灯 书签 课表 路线 笔筒 印章 帽子 相机 挂画 花盆 雨伞 地图 水壶 丝带 软垫 手套 窗帘 贴纸 海报 购物袋 尺子 餐具 茶杯 夹子 报纸 明信片 笔记本".split()
PLACES="车站 社区 广场 书店 商场 售票厅 设计室 客厅 厨房 电影院 画廊 体育场 学校 活动室 饭馆 街角 美术馆 公园 邮局 宿舍 办公室 博物馆 图书馆 景区 工作室 地铁口 库房 便利店 接待室 服务台 机场 电梯间 庭院 楼梯口 旅馆".split()
DETAILS="颜色 规格 名称 标签 字体 尺寸 数量 位置 编号 价格 用途 图案 重量 长度 样式 年份 品牌 材质 包装 来源".split()
FORMS=[
    "我在{p}看到了一批{o}，顺便记下了{d}。",
    "整理{p}的{o}清单时，发现{d}和表格里的不同。",
    "我把{p}的{o}按{d}登记在册，准备下周重新整理。",
    "我希望挑选{p}的{o}时先考虑{d}，其他方面随意。",
    "昨天到{p}取了{o}，回来时已经天黑了，还没核对{d}。",
    "早上看了{p}关于{o}的消息，下午又查了{d}。",
    "因为{d}有误，我把{p}的{o}退回去重新换了。",
    "我更看重{p}那批{o}的{d}，外包装倒是无所谓。",
    "笔记中有{p}的{o}和相关的{d}，记在了最后一页。",
    "整理{p}用的{o}时我自己记录{d}，后来交给柜台。",
    "下个月的计划里还要加入{p}的{o}，包括{d}。",
    "我选择了{p}的{o}，因为它的{d}更符合清单上的要求。",
]


def background(size, family="B"):
    import random
    rnd=random.Random(4106)
    universe=len(OBJECTS)*len(PLACES)*len(DETAILS)*len(FORMS)
    for n,x in enumerate(rnd.sample(range(universe),size)):
        x,f=divmod(x,len(FORMS))
        x,d=divmod(x,len(DETAILS))
        x,o=divmod(x,len(OBJECTS))
        line=FORMS[f].format(p=PLACES[x],o=OBJECTS[o],d=DETAILS[d])
        if family=="C":
            line=line.replace("我","工作人员")
        yield episode("filler"+family+str(n),100+n,line,"user" if family=="B" else "check")


def probes():
    old=[
        discovery()[0],
        episode("tea",3,"泡茶的时候，师傅没有直接给我一个固定的秒数，只提醒我留意叶子和茶汤的变化。自己试才有乐趣。"),
        episode("zine",5,"折页印刷前电子预览一切正常，等我把纸折好，才发现页码被压在折缝里。后来先打样再看。"),
        episode("chalk",6,"听别人讲算法时我总想先看一个具体例子，再去理解抽象定义。"),
        episode("daytrip",7,"我希望出门玩的时候每天只定一个目的地，剩下时间随时改变主意。"),
        *distractors()[:2],
    ]
    new=[
        episode("piano",50001,discovery()[2][0]["text"]),
        episode("bake",50002,followups()[2][0]["text"]),
        episode("label",50003,work_pool()[0][0]["text"]),
        episode("law",50004,"了解一条新规定时，我更想先看一个实际案例，再去读条文。"),
        episode("weekend",50005,"我喜欢周末有大片空白，临时想去哪儿都行，不想让计划排满每个小时。"),
        episode("rain",50006,"下午下雨了，回来时买了一把伞。"),
        episode("time",50007,"现在几点了？"),
        episode("oneoff",50008,"仅这次帮我选一份模板，之后不用记。"),
        episode("papers",50009,"票是机器直接印的，因为售票机没提供电子选项，我拿到的是纸质车票。")
    ]
    return old,new,{"piano":"puzzle","bake":"tea","label":"zine","law":"chalk","weekend":"daytrip"}
