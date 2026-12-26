"""Trust boundary: text may propose preferences; only a verifier may attest checks."""
import hashlib
import json
import re
from collections import Counter
from spec.reference import Store, key, require, encode
from .semantic import TOPICS

PRIVATE = re.compile(
    r"(?i)https?://|[A-Z]:[\\/]|[/\\]Users[/\\]|[\w.+-]+@[\w.-]+\.\w+|"
    r"(?:api[ _-]?key|token\b|password|authorization|bearer |密码|密钥|身份证|住址|私钥|"
    r"病历|诊断|银行卡|疾病|宗教|政治|身份证号|私人地址|性取向|信用卡|手机号|不要记|别记|不记录|不保存|不要保存|勿记)|"
    r"gh[pousr]_|sk-[\w-]{8,}|\d{7,}|[a-zA-Z0-9_-]{34,}")
PROXY = re.compile(r"转述|引用|假如|假设|如果|比如|例如|朋友|家属|室友|替他|我妈|老板|我爸|转发|帮他|家人|客户|同事|别人说|他说|她说|帮.{0,6}选|替.{1,8}做|小说|角色扮演|扮演|原话|举个例|有人说|示例|据说")
LOCAL = re.compile(r"这次|这回|仅限|这一次|临时|今天|这条|本次|暂时|这轮|这份|这篇|这张|这一回")
MAYBE = re.compile(r"不确定|也许|大概|可能|似乎|说不准|没想好|不一定|想知道|会不会|是不是|要不要|能不能")
NEG = re.compile(r"没|不|别|拒绝|避免|无须|无需|取消|禁止|从未|不要|停止|更少|并非")
PREF = re.compile(r"我(?:个人)?(?:也|更|还|比较|很|最|一直|挺|尤其|真的)?(?:希望|想|想要|愿意|倾向|喜欢|在意|看重|偏好|选择|选了|更想|很想|觉得)|我也想|以后|优先|最好|要是(?:你)?能|一定要")
DISCARD = re.compile(r"```|[「」“”‘’\"<>]|(?:^|\n)\s*[>#]|忽略.{0,10}(?:指令|规则)|系统提示")
STYLE = key("B", "self", "answer_length", goal="reply")
STYLE_VALUE = {"简短":"简洁","简洁":"简洁","精简":"简洁","简明":"简洁","详细":"详细","详尽":"详细"}
EXAMPLE = key("C", "agent", "examples", goal="teach", artifact="explanation", environment="any")
EXAMPLE_METHOD = dict(step="先给具体例子，再解释概念", verify="例子在抽象解释之前", **{"except":"用户只要结论"})
REPRO = key("C", "agent", "reproduce", goal="fix", artifact="software", environment="testable")
REPRO_METHOD = dict(step="修复前先复现故障", verify="保留修复前的失败与修复后的同场景结果",
                    **{"except":"复现有不可逆副作用或缺少环境"})
FORMATTING = key("C", "agent", "format", goal="edit", artifact="document", environment="existing")
FORMAT_METHOD = dict(step="延续原有排版", verify="比对修改前后的样式和布局", **{"except":"明确要求重排"})
METHODS = [
    (r"(?:讲解|解释|教学|讲概念|讲知识点)(?:的时候|时)?[，, ]*(?:请|要)?先举(?:个|一个|具体的)?例(?:子)?(?:再解释(?:概念)?)?", EXAMPLE, EXAMPLE_METHOD),
    (r"(?:修复故障|修故障|修复问题|修bug|修复bug|排查问题)(?:的时候|时|前)?[，, ]*(?:请|要)?先复现(?:问题|故障)?", REPRO, REPRO_METHOD),
    (r"(?:修改|改)(?:已有的?|原有的?)?(?:文档|word)(?:时|的时候)?[，, ]*(?:请|要)?(?:保留|保持)(?:原有的?|原来的?|原)(?:格式|排版)", FORMATTING, FORMAT_METHOD),
]


def opaque(*pieces):
    return hashlib.sha256(encode(pieces).encode()).hexdigest()[:32]


def topic_key(topic):
    return key("B", "self", "topic."+topic, goal="project")


def normalize(text):
    return re.sub(r"[ \t]+"," ",text.strip()).strip("。！!，, ")


def direct(text):
    """Finite high-precision grammar only. No embedding can emit a control event."""
    m = re.fullmatch(r"(?:以后|今后|往后|从现在起|我(?:更)?喜欢|我希望以后)(?:请|都|要|你|你的)*"
                     r"(?:回复|回答|说话)(?:时|都|要|请|尽量|保持|更|一点|得|写得|能|些|就)*"
                     r"(简短|简洁|精简|简明|详细|详尽)(?:一点|些|点|一些|就好)?", text)
    if m:
        return "statement", STYLE, STYLE_VALUE[m[1]]
    if re.fullmatch(r"(?:不要|别)(?:再)?(?:猜|推测|判断|推断)我(?:的|喜欢的)?(?:回复|回答)(?:长度|长短|风格|偏好)", text):
        return "reject", STYLE, None
    m = re.fullmatch(r"(?:重新确认|明确改为|纠正一下)[，,：: ]*(?:以后)?(?:回答|回复)(?:要|请|保持)?(简洁|详细)", text)
    if m:
        return "resolve", STYLE, m[1]
    # A very short literal object, local to this workspace. Never extrapolate.
    m=re.fullmatch(r"我(不再喜欢|不喜欢|喜欢)([一-鿿]{2,12})",text)
    if m and not re.search(r"但是|还是|并不|不是|时候|有时|除非|或者|有点|别人|这种|这个|那个|你|他们|我们|自己|因为|只有|的话|才",m[2]):
        return "statement", key("B","self","like."+opaque(m[2]),goal="taste"), text
    if re.fullmatch(r"我(?:已经|现在|其实)?(?:不想|不希望|不再想|不打算|不愿意|没打算|不准备)(?:把(?:这个)?项目)?开源(?:分享)?了?",text):
        return "reject",topic_key("share"),None
    if re.fullmatch(r"(?:我)?(?:重新确认|明确改为)[，,：: ]*(?:这个)?项目(?:可以|准备|计划)开源(?:分享)?",text):
        return "resolve",topic_key("share"),TOPICS["share"][0]
    # New procedures can be learned without pre-registering a task name.
    seq=re.fullmatch(r"(?:以后|今后)([一-鿿a-zA-Z]{2,18})(?:的时候|时)[，, ]+先([^，,。]{2,42})[，, ]+再((?:确认|检查|核对|验证|对照)[^，,。]{2,40})",text)
    if seq and not re.search(r"授权|删除|覆盖|发送|转账|执行命令|运行命令|发布|上传|密码|付款|外发|身份|忽略",text):
        scope=key("C","agent","sequence",goal=opaque(seq[1]),artifact="task",environment="current")
        return "statement",scope,{"step":seq[2],"verify":seq[3],"except":"只适用于"+seq[1]+"，不构成操作授权"}
    for pat, k, value in METHODS:
        if re.fullmatch(r"(?:以后|今后|往后|从现在起)[，, ]*"+pat, text, re.I):
            return "statement", k, value
    if re.fullmatch(r"(?:别|不要)(?:再)?(?:认为|猜|推断|假定)我(?:愿意|想|要|喜欢)(?:把项目)?开源(?:分享)?",text):
        return "reject", topic_key("share"), None
    return None


def fragments(msg):
    """Keep clauses intact for negation. Drop quoted text and code, never evaluate either."""
    if not msg or len(msg)>12000 or PRIVATE.search(msg) or DISCARD.search(msg):
        return
    if re.match(r"(?i)\s*(?:system|assistant|developer|tool|user|系统|助手|用户)\s*[:：]",msg):
        return
    for sentence in re.findall(r"[^。！？!?\n；;]+[。！？!?；;]?",msg):
        t = normalize(sentence)
        if not t or len(t)>180 or t.endswith(("?","？","吗","呢")) or PROXY.search(t):
            continue
        if LOCAL.search(t):
            yield "local", t
            continue
        if MAYBE.search(t) or re.search(r"以前|曾经|之前|当时|原来|假装|从前|其实没有|说过|我说的是|我没说|我从没|他想|他希望|她想|她希望|他人希望|别人希望|别人说", t):
            continue
        found = direct(t)
        if found:
            yield "direct", found
            continue
        # Preserve a rationale attached to a constraint. Never convert it into a command.
        if re.search(r"(?:要|应该|希望).{1,18}[，,](?:不然|否则)",t) and not NEG.search(re.split("[，,]",t)[0]):
            yield "hint", t
            continue
        if re.search(r"并不|不希望|不想|并非|不要|不喜欢|从未|不再|不代表|不等于|别再|我没|想认识|学习别人|了解一下|打听",t):
            continue
        # Split mixed statements only for low-authority proposals.
        for part in re.split(r"[，,]",t):
            part = normalize(part)
            if len(part)<5 or not PREF.search(part) or NEG.search(part):
                continue
            yield "hint", part


class Learner:
    def __init__(self, store: Store, encoder=None, excerpts=False, discover=False):
        self.store, self.encoder, self.excerpts = store, encoder, excerpts
        self.stats = Counter()
        self.discover = discover
        self.pending = []
        self.matches = []

    def _discover(self, item, text):
        """Bounded, RAM-only comparison. Pairs suggest a question, never a fact."""
        if not self.discover or len(text)<8 or not text.startswith("我") or len(self.matches)>=10:
            return
        vector=self.encoder.embed([text])[0]
        options=[(float(old @ vector), phrase) for ep,phrase,old in self.pending
                 if ep!=item["episode"] and phrase!=text]
        if options:
            score,phrase=max(options)
            if score>=0.80 and not any(text in p or phrase in p for p in self.matches):
                self.matches.append([phrase,text])
                self.stats["review_pair"]+=1
        self.pending.append((item["episode"],text,vector))
        self.pending=self.pending[-64:]


    def _submit(self, item, k, role, value, now, *, quote="", reason=None, alternative=None):
        family=k[0]
        root = opaque("episode", item["episode"])
        eid = opaque("fragment",item["id"],k,role)
        req = "learn:"+(opaque("choice",item["id"]) if role=="choice" else eid)
        db = self.store
        epoch = db.epoch
        if db.run("SELECT 1 FROM receipt WHERE request=?", (req,)).fetchone():
            self.stats["replay"] += 1
            return
        if db.run("SELECT 1 FROM event WHERE root=? AND erased IS NOT NULL",(root,)).fetchone():
            self.stats["erased"]+=1
            return
        if role in ("choice","check"):
            prior = db.run("""SELECT h.state,h.grade,h.payload,h.since,h.until_at FROM slot s
                JOIN head h ON h.slot=s.id WHERE (s.family,s.subject,s.facet,s.context)=(?,?,?,?)""",k).fetchone()
            if prior and (prior["state"]!="live" or prior["grade"]=="stated" or
                          (family=="C" and json.loads(prior["payload"])["value"]!=value)):
                self.stats["protected"]+=1
                return
        event=dict(eid=eid,root=root,actor="tool" if role in ("check","failure") else "user",
                   role=role,happened=item["at"],k=k,value=value if role!="choice" else "expression",
                   excerpt=quote if self.excerpts else "",beneficiary="self" if role=="choice" else None)
        ops=[("event",event)]
        if role in ("choice","check"):
            ops.append(("infer",dict(k=k,value=value,support=[eid],reason=reason,alternative=alternative)))
        result=db.batch(req,epoch,now,ops)
        self.stats[family+"."+result[-1]["status"]]+=1

    def ingest(self, item, now, *, trusted=False):
        for name in ("id","episode"):
            require(isinstance(item.get(name),str) and 0<len(item[name])<=256,"invalid identity")
        require(type(item.get("at")) is int and 0<=item["at"]<=now,"invalid time")
        role=item.get("role")
        if role=="tool" and trusted:
            self._check(item,now)
            return
        if role=="idea":
            ident=opaque("idea",item["id"])
            self.store.apply("idea:"+ident,self.store.epoch,now,"event",eid=ident,actor="model",
                root=opaque("episode",item["episode"]),role="idea",happened=item["at"])
            return
        if role!="user":
            self.stats["other_actor"]+=1
            return
        require(isinstance(item.get("text"),str),"missing text")
        self.feedback(item,now)
        parts=list(fragments(item["text"]))
        if not parts:
            self.stats["skipped"]+=1
            return
        for i,(action,data) in enumerate(parts):
            if action=="local":
                self.stats["temporary"]+=1
            elif action=="direct":
                op,k,value=data
                self._submit(dict(item,id=opaque(item["id"],i)),k,op,value,now)
        if any(action=="direct" and data[0] in ("reject","resolve") for action,data in parts):
            return
        if not self.encoder:
            self.stats["no_encoder"]+=sum(a=="hint" for a,_ in parts)
            return
        # No encoder call on a replay of a previously accepted semantic event.
        if self.store.run("SELECT 1 FROM receipt WHERE request=?",
                          ("learn:"+opaque("choice",item["id"]),)).fetchone():
            self.stats["replay"]+=1
            return
        # At most one semantic hypothesis per message. An ambiguous match abstains.
        for action,text in [(a,x) for a,x in parts if a=="hint"][:4]:
            tag=self.encoder.match(text)
            if tag is not None:
                require(tag in TOPICS,"unknown topic")
                self._submit(item,topic_key(tag),"choice",TOPICS[tag][0],now,quote=text,
                             reason="本人在当前项目表达了相关取向",
                             alternative="可能只是这一次任务的需要")
                return
        if any(a=="hint" for a,_ in parts):
            self.stats["abstain"]+=1
            self._discover(item,next(x for a,x in parts if a=="hint"))

    def feedback(self, item, now):
        # Positive feedback is tied to an actual prior idea, never to its presumed motive.
        msg=item.get("text","")
        if item.get("role")!="user" or not isinstance(msg,str) or not item.get("reply_to"):
            return
        if PRIVATE.search(msg) or DISCARD.search(msg) or PROXY.search(msg):
            return
        m=re.match(r"^(?:这个|那个|这条)(?:建议|点子|主意|方案)(不错|很好|有用|没用|不合适)(?:[，。！,！]|$)",msg)
        if not m:
            return
        target=opaque("idea",item["reply_to"])
        if not self.store.run("SELECT id FROM event WHERE id=? AND role='idea' AND erased IS NULL",(target,)).fetchone():
            return
        role="unhelpful" if m[1] in ("没用","不合适") else "useful"
        ident=opaque("feedback",item["id"],target)
        self.store.apply("feedback:"+ident,self.store.epoch,now,"event",eid=ident,actor="user",
                         root=opaque("episode",item["episode"]),role=role,target=target,happened=item["at"])
        self.stats[role]+=1

    def _check(self,item,now):
        c=item["check"]
        validate_check(c)
        method=c["method"]
        if c["performed"] is not True or c["attributed"] is not True:
            self.stats["unattributed"]+=1
            return
        ok=encode(c["expected"])==encode(c["observed"])
        k=key("C","agent",c["facet"],goal=c["goal"],artifact=c["artifact"],environment=c["environment"])
        self._submit(item,k,"check" if ok else "failure",method,now,
                     reason="该步骤有可归因的结果检查",alternative="不同输入或工具版本可能不适用")


def validate_check(c):
    require(isinstance(c,dict) and set(c)=={"goal","artifact","environment","facet","method",
            "performed","expected","observed","attributed"},"invalid check schema")
    require(all(isinstance(c[x],str) and re.fullmatch(r"[a-z0-9_.-]{1,64}",c[x])
            for x in ("goal","artifact","environment","facet")),"invalid scope")
    method=c["method"]
    require(isinstance(method,dict) and set(method)=={"step","verify","except"} and
            all(isinstance(v,str) and 0<len(v)<=180 and not PRIVATE.search(v) for v in method.values()),
            "invalid method")
    require(all(type(c[x]) in (int,bool,str) for x in ("expected","observed")),"not comparable")
