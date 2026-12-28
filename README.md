# 经验记忆 · Experience Memory

[![Tests](https://github.com/Moriartycccc/experience-memory/actions/workflows/test.yml/badge.svg?branch=main)](https://github.com/Moriartycccc/experience-memory/actions/workflows/test.yml)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776ab)](https://www.python.org/)
[![MIT](https://img.shields.io/badge/License-MIT-26734d)](LICENSE)
　简体中文 · [English](README.en.md)

**让 AI 助手记得你纠正过什么，也记得一个方法在什么条件下才管用。**

经验记忆是一个用 Python 和 SQLite 实现的本地记忆原型。它把用户明确说过的要求、工作中验证过的方法和模型提出的猜想分开保存。下一次任务开始时，助手可以按任务条件取回少量相关经验。

[快速体验](#快速体验) · [管理记忆](#看看助手记住了什么) · [试一下自己的要求](#试一下自己的要求) · [接入 Codex](#接入-codex) · [开发与实验](#开发与实验)

## v0.13 · 从原话里学习

“我把一张旧车票留了很多年，背面还有当时画的小猫。” 这句话值得记住。至于这个人是不是喜欢旅行、以后要不要主动推荐车票收藏夹，原话没有告诉我们。

新版把**发生过的事**和**下一次应该怎么做**分开。规则保留明确的要求和已通过检查的方法。可选的本地语言模型重读其余原话，提炼主题、摘要和适用范围，检查每一处引文。相似经历会再次对照，有冲突就暂停；跨场景猜想只进待核对列表。

在管理页打开“经历归纳”，可以查看原话、核对内容或停用。手动点过“确认”和模型自己认为有依据会分别显示。不需要每次都说“请记住”。

~~~sh
python em.py model
python em.py cards
~~~

在支持的 Windows 设备上，先阅读 [本地模型和数据范围](design/15-reflection.md)。选择 **model setup** 才会下载并启用约 2.6 GB 的固定模型和运行时。已安装并信任的学习入口随后会把通过过滤的新发言交给后台。对既有库运行 **relearn** 可重新分析此前仅能搜索的原话，未完成的任务可继续。不上模型也能使用下方的核心功能。

## 快速体验

已有 Git 和 Python 3.11+ 就能运行。克隆后，核心演示可以完全离线运行，无需安装 Python 依赖、下载模型或填写 API 密钥。

~~~sh
git clone https://github.com/Moriartycccc/experience-memory.git
cd experience-memory
python em.py demo
~~~

演示会在临时库中启动 22 次独立的命令调用，实际导入 CSV 并从 SQLite 读回结果。结束后自动清理，不碰你的日常记忆。

~~~text
初次导入   007 → 7
同一次工作重试没有增加证据。两份独立单据通过检查后，方法才可用。
新进程导入 00042 → 00042
反例出现后暂停旧方法。更正与撤回测试通过。演示库已清理。
~~~

**为什么保留编号开头的零这么麻烦？** 因为同一份表里，编号和金额可能长得一样。把所有数字都当文本保存，会给金额计算带来麻烦。

| 发生了什么 | 下次怎么处理 |
|---|---|
| 一份单据用文本列保住了编号，反复重试 | 仍只有一份证据，暂不自动采用 |
| 另一份独立单据也通过了逐字符回读 | 下次导入同类编号时，提供文本列方法和复查步骤 |
| 新任务改成处理金额 | 条件不匹配，不提供这条方法 |
| 上游先把编号 `00086` 转成了整数，写入时前导零已经丢失 | 相同条件下出现反例，暂停方法，重新检查前提 |

演示里的导入程序预先实现了两种处理方式，并根据取回的经验选择其中一种。接入自己的工作流时，需要由可信的检查器提供实际执行结果。[查看演示源码](learning/persistence_demo.py) · [查看真实源码打包检查器](learning/release.py)

## 看看助手记住了什么

可以在本机管理记忆。Windows 用户双击仓库中的 **Open-Memory.cmd**，或在仓库根目录执行以下命令。

~~~sh
python em.py open
~~~

[![本地管理页，使用虚构样例演示记忆、来源和可用操作](design/desk.png)](design/14-desk.md)

点开记忆查看依据，用“试一句话”预览提示。个人要求可以更正，暂时不用的经验可以停用，需要时再恢复。查询历史原话和永久撤回是独立操作。页面只在本机运行，退出或空闲 15 分钟后服务关闭。截图使用虚构数据，新安装的库为空。[查看详细用法和限制](design/14-desk.md)

## 试一下自己的要求

用户明确提出的长期要求可以立刻生效。用一个独立的练习空间，试试关掉终端后还能不能找回来。

~~~sh
python em.py --workspace practice remember 整理会议纪要 "以后先列决定事项，再列待办。"
python em.py --workspace practice show 整理会议记录
python em.py --workspace practice preview "请整理会议纪要"
~~~

这里有意换了说法。程序把“整理会议记录”识别为“整理会议纪要”的别名。`show` 会显示当前有效内容，`preview` 只预览给助手的提示。普通任务名使用规范化后的精确匹配，内置别名有限。

如果只是这一次想先看待办，直接在本轮说明就好。如果以后都想改顺序，可以更正原记录。

~~~sh
python em.py --workspace practice correct 整理会议纪要 "以后先写未解决的问题。" --revision 1
python em.py --workspace practice show 整理会议纪要
~~~

`1` 是全新练习库里的示例版本号。请用 `show` 显示的实际版本，避免覆盖较新的修改。

<details>
<summary>更多命令：查看状态、暂停、重新启用和撤回</summary>

| 操作 | 命令 |
|---|---|
| 查看练习空间状态 | `python em.py --workspace practice status` |
| 暂停第 2 版要求 | `python em.py --workspace practice pause 整理会议纪要 --revision 2` |
| 重新启用 | 先用 `show` 看最新版本，再用 `correct` 明确新内容 |
| 撤回某次来源 | `python em.py --workspace practice forget SOURCE_ID --confirm` |
| 所有命令 | `python em.py --help` |

保存时返回的来源 ID 用于撤回。**撤回不可逆**，会同时停用依赖该来源的判断，旧版本不会自动恢复。始终使用相同的 `--workspace` 或 `--db`。

</details>

## 接入 Codex

**安装一次，之后按任务学习。** 安装并信任学习钩子后，平时说“以后回答简洁一点”就可以了。说“这次详细讲讲”不会重写平时的偏好。工作经验来自可核对的检查结果，不能凭助手自己说“已完成”升级。

| 入口 | 启用方式 | 作用范围 |
|---|---|---|
| [项目技能](.agents/skills/experience-memory/SKILL.md) | 在仓库里使用 $experience-memory | 按需查询和手动更新 |
| 自动学习 | `python em.py install` | 当前项目 |
| 日常聊天 | `python em.py daily` | [受支持的 Windows 目录](design/13-automatic.md) |

安装前请阅读[自动学习与隐私说明](design/13-automatic.md)。安装命令默认生成两种事件的配置，在 Codex 中审核并信任后生效。已有 v0.10 用户需重新运行安装命令并审核变更。只要只读提示可加 `--read-only`。仅克隆、运行演示或安装项目技能，不会开启自动写入。

~~~sh
python em.py memories
python em.py find "会议纪要"
python em.py learning off
python em.py learning on
~~~

想让旧会话也能被查到？`python em.py history` 先清点，确认后用 `python em.py history --apply` 导入。压缩会话需要可选的 zstandard 包。**默认不会回扫历史**。可另行启用[本地语义检索](design/13-automatic.md)。

## 数据与使用边界

- 默认使用 `private/` 下的明文 SQLite。不要提交私人库。命令参数可能留在终端历史中。
- 自动学习可以保存偏好、工作检查结果和选中的用户原话。补学还会保存筛选后的普通用户消息。不会复制整段助手答复或终端输出。过滤器可能漏掉敏感内容，处理敏感任务前请先暂停。
- 自由文本只通过匹配编号提示读取。助手读到的内容可能随请求发送给当前模型服务商。普通执行排除单次猜想。以往的经历不授予操作权限。
- 规则入口支持有限的中文表达、unittest、pytest 与本仓库源码包核验。可选的本地模型用于理解更多自然表达。它不等同于保留完整上下文。[查看、暂停与撤回](design/13-automatic.md)

## 开发与实验

~~~sh
python -B -m unittest discover
~~~

GitHub Actions 在 Windows 和 Ubuntu 上测试 Python 3.11 与 3.12。可选模型未配置时，相关检查会跳过。

| 想了解什么 | 从这里开始 |
|---|---|
| 把经验接进自己的程序 | [请求格式与版本控制](design/10-context.md) · [上下文实现](learning/context.py) |
| 怎样区分用户要求和模型猜测 | [决策规则](design/01-decisions.md) · [数据契约](design/02-contract.md) |
| 怎样从不同经历里寻找共性 | [24 组跨领域实验、误判与局限](design/09-decisions.md) |
| 复现可选语义检索 | [模型和依赖](design/03-learning.md) · [性能边界](design/06-recall.md) |

欢迎用虚构案例提交可复现的问题，尤其是“本该想起却没想起”和“不该套用却套用了”的情况。[参与开发](CONTRIBUTING.md) · [安全与隐私](SECURITY.md)

## 许可证

[MIT License](LICENSE) © 2026 Moriartycccc。第三方依赖和可选模型各自遵循原有许可证。
