# 01　五套系统到底做了什么

2026-12-23 · 源码静态审阅 · 链接固定到提交与行号

我们关心两个问题。B 指 AI 能从长期交往中理解一个人的意图和偏好，并且允许这个人改变。C 指 AI 能从纠正和工作结果中形成有适用条件的方法。下文把代码路径、提示词要求、上游测试与本项目判断分开。提示词描述意图，测试说明维护者防范过什么，都不能当成本地复跑结果。

| 系统 | 最值得借鉴 | 直接照搬的风险 |
|---|---|---|
| Honcho | 原话、演绎、归纳分开，保留来源 | 多条观察可能来自同一件事 |
| ACE | 对具体经验条目反馈，增量维护 | 模型对效果的自评可能被当作成功 |
| Hindsight | 程序处理时间、证据失效和检索融合 | 排名靠前仍可能不适合当前决定 |
| Mastra | 后台处理与前台生效分开 | 压缩后的内容可能丢掉关键例外 |
| Letta Code | 常驻内容与可展开目录分层，隔离并发更新 | 顺利合并的文本也可能在语义上冲突 |

## Honcho · 如何从原话形成对人的理解

**写入。** [提取提示](https://github.com/plastic-labs/honcho/blob/d9f13c6ee0930c86839d92b707393633baffd86b/src/deriver/prompts.py#L67-L87)要求只把目标参与者表达的内容当作对其本人的观察。其他人的话可以解释“第一个”指什么。原因、限定和目的要与主张放在一起。[来源映射](https://github.com/plastic-labs/honcho/blob/d9f13c6ee0930c86839d92b707393633baffd86b/src/utils/representation.py#L745-L775)将批次内的位置换成消息 ID，过滤越界项。该路径初次写入的是显式观察。[保存路径](https://github.com/plastic-labs/honcho/blob/d9f13c6ee0930c86839d92b707393633baffd86b/src/deriver/deriver.py#L243-L303)按观察者处理存储和失败。

**推断。** [后台组织逻辑](https://github.com/plastic-labs/honcho/blob/d9f13c6ee0930c86839d92b707393633baffd86b/src/dreamer/orchestrator.py#L156-L181)将演绎和归纳分开。演绎处理推论、更新、冲突，归纳从显式观察和演绎结果中找模式。[归纳提示](https://github.com/plastic-labs/honcho/blob/d9f13c6ee0930c86839d92b707393633baffd86b/src/dreamer/specialists.py#L1104-L1166)要求至少两条来源观察，按数量建议置信等级。这是提示策略，不能据此宣称概率经过校准。[执行预算](https://github.com/plastic-labs/honcho/blob/d9f13c6ee0930c86839d92b707393633baffd86b/src/dreamer/specialists.py#L113-L152)还为最后的写入预留轮次，防止搜索耗光预算。

**容易漏看的细节。** [受限会话视图](https://github.com/plastic-labs/honcho/blob/d9f13c6ee0930c86839d92b707393633baffd86b/src/utils/representation.py#L14-L27)对推断的来源覆盖采取保守策略，仅认可显式层可安全按会话过滤。看得到一条结论所在的会话，未必有权看到推断依据的全部会话。[原文引注测试](https://github.com/plastic-labs/honcho/blob/d9f13c6ee0930c86839d92b707393633baffd86b/tests/crud/test_conclusion_source_messages.py#L395-L480)包含沿多层推断找回原话的情形。[重建用户卡片](https://github.com/plastic-labs/honcho/blob/d9f13c6ee0930c86839d92b707393633baffd86b/src/dreamer/specialists.py#L1281-L1294)刻意不给模型看旧卡，减少已撤回信息被旧摘要带回来的机会，[测试](https://github.com/plastic-labs/honcho/blob/d9f13c6ee0930c86839d92b707393633baffd86b/tests/dreamer/test_card_refresh.py#L354-L395)区分刷新与重建。

**取舍。** 保留来源图，另外记录独立事件。一次选择产生三条观察，经两轮摘要后仍只有一次选择。不能用引用次数给猜测升级。若证据跨越私人和共享空间，默认只在两边都获准的范围里使用。用户可另行确认一条不含私人细节的通用经验。

## ACE · 如何让纠正改变下一次工作

**循环。** [执行主循环](https://github.com/ace-agent/ace/blob/82709de050e1db6e6ef2f07bcb0393560b94992a/ace/ace.py#L504-L608)把本次涉及的条目和反馈交给反思器。即便题目答对，也可以回看哪些条目起了作用。整理器按频率工作，之后可选地执行相似项分析。[计数器](https://github.com/ace-agent/ace/blob/82709de050e1db6e6ef2f07bcb0393560b94992a/playbook_utils.py#L50-L94)按 ID 更新有益和有害次数。[相似项分析器](https://github.com/ace-agent/ace/blob/82709de050e1db6e6ef2f07bcb0393560b94992a/ace/core/bulletpoint_analyzer.py#L150-L201)借助向量相似度形成候选组，合并另有模型路径。

**论文和代码有距离。** [整理器校验](https://github.com/ace-agent/ace/blob/82709de050e1db6e6ef2f07bcb0393560b94992a/ace/core/curator.py#L381-L403)说明此处完整支持 ADD。[实际应用操作](https://github.com/ace-agent/ace/blob/82709de050e1db6e6ef2f07bcb0393560b94992a/playbook_utils.py#L96-L159)里更新和合并等分支没有作为同等可执行操作实现。另有可选的去重模块，不能据此认为整个项目只会新增。更细的一点是，[样例控制流](https://github.com/ace-agent/ace/blob/82709de050e1db6e6ef2f07bcb0393560b94992a/ace/ace.py#L504-L561)在隐藏标准答案文本时仍能传入预测是否匹配的反馈。不能把这种条件等同于日常聊天中用户没说话。

**取舍。** 给每条方法分版本。分别记录“被提供”“被采用”“对应检查通过”“用户认可”，只允许后两者在各自能证明的范围内支持经验。文件正常打开只说明文件有效，无法证明排版令人满意。失败时先定位失败步骤，工具超时不直接否定编辑方法。允许收窄、停用和恢复旧版。

## Hindsight · 当新旧事实打架时谁来决定

**读。** [检索接口](https://github.com/hindsightai/hindsight/blob/605f5a9b51ca84a01efe8785b1323ee8170b7ba4/hindsight-api-slim/hindsight_api/engine/search/retrieval.py#L1-L52)组织语义、词法、图和时间通道。[融合实现](https://github.com/hindsightai/hindsight/blob/605f5a9b51ca84a01efe8785b1323ee8170b7ba4/hindsight-api-slim/hindsight_api/engine/search/fusion.py#L28-L92)含来源限额和倒数排名融合，另有[交替合并](https://github.com/hindsightai/hindsight/blob/605f5a9b51ca84a01efe8785b1323ee8170b7ba4/hindsight-api-slim/hindsight_api/engine/search/fusion.py#L132-L161)。倒数排名融合把同一候选在不同列表中的 1/(常数+排名) 相加，不需要假设各路原始分数可比。[重排](https://github.com/hindsightai/hindsight/blob/605f5a9b51ca84a01efe8785b1323ee8170b7ba4/hindsight-api-slim/hindsight_api/engine/search/reranking.py#L182-L243)在相应配置下使用相关性为主、时间与证据量为辅的调整。

**写。** [事实到动作的转换](https://github.com/hindsightai/hindsight/blob/605f5a9b51ca84a01efe8785b1323ee8170b7ba4/hindsight-api-slim/hindsight_api/engine/consolidation/consolidator.py#L1042-L1151)让模型判断事实之间的关系，程序负责新旧顺序和引用合并。旧记录迟到时，不能让处理顺序决定当前状态。[提交前重读](https://github.com/hindsightai/hindsight/blob/605f5a9b51ca84a01efe8785b1323ee8170b7ba4/hindsight-api-slim/hindsight_api/engine/consolidation/consolidator.py#L3320-L3345)会检查整理期间来源是否改变。[撤回逻辑](https://github.com/hindsightai/hindsight/blob/605f5a9b51ca84a01efe8785b1323ee8170b7ba4/hindsight-api-slim/hindsight_api/engine/reflect/retractions.py#L108-L158)区分记忆事实和其他引用类型。[上游测试](https://github.com/hindsightai/hindsight/blob/605f5a9b51ca84a01efe8785b1323ee8170b7ba4/hindsight-api-slim/tests/test_mental_model_retractions.py#L329-L436)覆盖事实失效、删除、页面过时和后续刷新。

**取舍。** 先过滤可见范围、撤回状态和版本，再做相关性排序。时间要区分“哪天发生”“哪天生效”和“哪天录入”。新消息“这一次详细讲”不能覆盖之前的长期简洁偏好。对原始证据撤回，先让受影响的认知停止参与回答，重建可稍后完成。

## Mastra · 后台写完和前台能用是两件事

**运行。** [观测配置](https://github.com/mastra-ai/mastra/blob/35d8f6167f7b6477ac176fe7c06c2d1a2cfb57ee/packages/memory/src/processors/observational-memory/observational-memory.ts#L729-L806)分别处理后台缓冲、激活和阻塞阈值，且受作用范围和显式配置影响。[异步写入](https://github.com/mastra-ai/mastra/blob/35d8f6167f7b6477ac176fe7c06c2d1a2cfb57ee/packages/memory/src/processors/observational-memory/observation-strategies/async-buffer.ts#L158-L258)区分已提交、重复和未提交，后续索引失败不能把已经存好的块误报成从未产生。部分提取值可先于观察文本激活，不能假设所有派生状态同时可见。

**失效。** [记录世代检查](https://github.com/mastra-ai/mastra/blob/35d8f6167f7b6477ac176fe7c06c2d1a2cfb57ee/packages/memory/src/processors/observational-memory/record-lineage.ts#L1-L31)确认后台任务启动时的版本仍是当前版本的祖先。用户清空再新建同名会话后，旧任务不能写进新会话。[测试](https://github.com/mastra-ai/mastra/blob/35d8f6167f7b6477ac176fe7c06c2d1a2cfb57ee/packages/memory/src/processors/observational-memory/__tests__/lineage-reset.test.ts#L29-L62)覆盖这类竞争条件。[反思提示](https://github.com/mastra-ai/mastra/blob/35d8f6167f7b6477ac176fe7c06c2d1a2cfb57ee/packages/memory/src/processors/observational-memory/reflector-agent.ts#L194-L232)在压缩压力下允许对细节取舍，不能把压缩文本当成原始证据。

**取舍。** 当前轮明确纠正可以立刻遮蔽旧认知。跨会话归纳和索引在后台完成。每次提交都核对作用域世代及来源版本。前台超时可少拿记忆，绝不绕过失效检查。

## Letta Code · 哪些内容应该经常出现

[原仓库入口](https://github.com/letta-ai/letta/blob/8816d3a8516893bfdc0fa14bfb1235226012e295/README.md#L1-L7)已将当前实现指向 Letta Code。旧版 SDK 的记忆块和当前文件式实现需要分开讨论。

**选择。** [格式判定](https://github.com/letta-ai/letta-code/blob/c789bae2ede2902d081e9837fced056eb1c83c4c/src/agent/memory-format.ts#L6-L39)中，v1 把 system 目录下的 Markdown 看作核心，v2 以根级 Markdown 为核心。v2 嵌套目录的可见投影要求沿途有 MEMORY.md，并单独排除 skills 路径。[反思用的父记忆快照](https://github.com/letta-ai/letta-code/blob/c789bae2ede2902d081e9837fced056eb1c83c4c/src/cli/helpers/reflection-memory-v2.ts#L43-L79)取可见目录和有长度上限的核心内容。这个路径只说明反思任务怎样拿快照，不能推出每个客户端每轮都用同一份文本。

**并发。** [反思工作区](https://github.com/letta-ai/letta-code/blob/c789bae2ede2902d081e9837fced056eb1c83c4c/src/agent/memory-worktree.ts#L772-L846)把更新隔离后再合并，冲突有可重试状态。[回合后同步](https://github.com/letta-ai/letta-code/blob/c789bae2ede2902d081e9837fced056eb1c83c4c/src/agent/memory-post-turn-sync.ts#L22-L60)设置等待边界。

**取舍。** 用一个小而稳定的索引告诉模型能展开什么。日常只给当前适用的内容。学习任务也应基于版本快照提交差异。即使两条互相矛盾的认知写在不同文件，文本合并没有冲突，语义仍须重判。

## 依赖与开源边界

截至固定快照，GitHub 元数据将 [Honcho](https://github.com/plastic-labs/honcho/blob/d9f13c6ee0930c86839d92b707393633baffd86b/LICENSE) 标作 AGPL-3.0、[ACE](https://github.com/ace-agent/ace/blob/82709de050e1db6e6ef2f07bcb0393560b94992a/LICENSE.txt) 与 [Letta Code](https://github.com/letta-ai/letta-code/tree/c789bae2ede2902d081e9837fced056eb1c83c4c) 标作 Apache-2.0、[Hindsight](https://github.com/hindsightai/hindsight/tree/605f5a9b51ca84a01efe8785b1323ee8170b7ba4) 标作 MIT。Mastra 仓库整体未给出单一可判定标识，[memory 包清单](https://github.com/mastra-ai/mastra/blob/35d8f6167f7b6477ac176fe7c06c2d1a2cfb57ee/packages/memory/package.json#L60-L66)标作 Apache-2.0。以上仅用于定位，若引入实际依赖应按具体版本及子目录核对。第一阶段只记录独立分析与链接，没有引入上游实现。
