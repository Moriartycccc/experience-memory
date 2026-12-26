"""Low-cost prompt routing shared by the CLI and daily adapter."""
import re
import unicodedata


# Explicit local vocabulary. No path, storage key or command comes from chat text.
ROUTES = {
    "release": ("打包源码", "导出源码包", "生成源码包", "打包经验记忆", "导出项目源码",
                "源码打包", "打个源码包", "打包项目源码", "构建源码包", "打包这个项目"),
    "minutes": ("整理会议纪要", "整理这份会议纪要", "整理一下会议纪要", "整理会议记录", "写会议纪要"),
    "interview": ("整理采访稿","整理这份采访稿","整理访谈稿","整理访谈记录"),
}
TASKS = {"minutes":"整理会议纪要","interview":"整理采访稿"}
SKIP = re.compile(r"不要|不用|不必|别再|忽略|别用|除外|改为|改成|更正|忘掉|这次|这回|"
                  r"临时|取消|停用|忘记|别按|不再|除非|不需要|这一回|本次|仅限|只是|只要|不要记|不按|不想|先别|暂不|"
                  r"为什么|意思|什么是|是什么意思|要不要|能否|假如|假设|比如|例如|转述|引用|翻译|怎么|如何|[?？]|吗[。! ]*$|[「」“”‘’<>\x60]")
LEAD = re.compile(r"^(?:请|帮我|麻烦|现在|来|继续|接着|再|给我|把|先|开始|直接|一起|一下|你|能否|，|,| )*")


def prefix(prompt):
    if not isinstance(prompt,str) or len(prompt)>2000:
        return None
    text=unicodedata.normalize("NFKC",prompt).strip().casefold()
    if not text or SKIP.search(text):
        return None
    if re.search(r"的(?:意思|流程|方法|原理|要求|经验|例子|脚本|代码|规范)|是什么|教程|是指",text):
        return None
    return LEAD.sub("",text,count=1)


def route(prompt):
    text=prefix(prompt)
    if not text:
        return None
    matches=[kind for kind,aliases in ROUTES.items() if any(a in text for a in aliases)]
    if len(matches)!=1 or not text.startswith(ROUTES[matches[0]]):
        return None
    return matches[0]
