# 第三阶段深化 · 从完整经历提出新判断

v0.4 提供一条独立的生成式学习路径。用户选择一段已经发生的经历，本地模型阅读原文，提出一种能影响下次选择的解释。判断只能进入探索范围。原先的显式规则、八主题语义模型和工具检查仍可单独运行。

## 提取什么

假如用户删掉了一段台词，可能因为节奏、预算、字幕错误，或者他想让观众自己看懂。只看动作无法区分这些解释。输入应包括当时的目标、助手的回应、用户后来的解释与例外，以及工作任务中能够复查的结果。

| 字段 | 需要回答的问题 |
|---|---|
| situation | 在什么具体情境下，这条经验可能适用？ |
| takeaway | 这段经历让我们对哪个选择有了新的理解？ |
| because | 哪些观察支持这个解释？ |
| alternative | 同样的现象还有什么别的解释？ |
| limit | 哪些情况下应当停用这个判断？ |
| next | 下次可以具体改变哪一步？ |
| check | 如何观察这一步有没有帮助？ |

B 关注用户在某种情况下的取舍。C 关注工作方法和验证途径。两个字母限定的是任务，同一个模型可以处理剪辑、陈列、决策、沟通等不同内容。没有在提示词里列举主题，也不调用八主题分类器。模型可以不提出任何判断。每个方向一次至多提出一项。

## 怎样防止模型把推测当成事实

1. 接入层确定发言人、事件顺序和边界。B 在模型调用前优先识别明确拒绝推测本人偏好的表述。匹配时停止，无需把判断交给模型。这个语言过滤器不能识别所有委婉说法。一次输入限一个独立 episode，最多 32 条、总计 3100 个字符。超限直接拒绝，不自动剪掉结尾。敏感内容和部分提示注入模式也会拒绝。过滤只是辅助，不能保证识别全部敏感文字。
2. 程序按顺序给原文片段编号。第一次模型调用提出候选并选择片段编号，程序按编号取回原句，核对 JSON 字段、发言人、字符位置和连续原文。B 只能引用本人，C 还能引用通过可信接口提供的检查。助手回复只用于理解上下文。
3. 第二次独立请求向同一个模型提交原资料和候选，请它寻找反证。两次生成有相关性，无法当成两个独立证人的意见。模型复核也可能出错。
4. 只有核对通过且复核保留的内容可以入库。记录模型来源、原文编号、消息标识摘要、字符位置和片段指纹。位置采用从零开始的 Unicode 字符序号，末端不含。没有专门存储整段对话或原文引文的字段，但生成的结论仍可能复述原话。数据库是明文。
5. 新判断只存为 hypothesis，默认 30 天。模型来源用 control 边连接，不作为独立的支持票。它不能触发工具，不能改变项目权限，不能充当用户的明示要求或一项通过的工作检查。

## 当后续经历改变先前判断

- 同一空间、经历和方向形成一个稳定位置，标识不取决于模型给出的标题。完全相同的已接受输入重放时不再次生成，也不增加票数。未通过的候选不持久化，重新运行可再次调用模型。
- 重新输入完整记录且尾部有新的本人表达或适用检查时，先验证旧前缀，再停用旧候选。新判断至少要引用一条新增证据。超时、拒答或忽略新内容时，旧判断保持停用。只有新增助手文字时不刷新。
- 原地改写旧消息、截取另一段或改变选择起点会导致 changed_input。此时拒绝覆盖，原记录仍在。需要删除时用原始 episode 执行 forget。新的独立案例请使用不同的 episode。Codex 文件按会话 ID 界定同一经历，选择两段不同位置并非两个独立案例。
- 模型计算在事务之外。提交时重新检查数据库版本，过期结果不得覆盖更晚的修改。用户可以封锁候选。不同经历中的近义推断尚未统一消歧，不保证一次封锁能覆盖其他场景。

## 本地复现

主程序只用 Python 标准库，需另行运行可信的本地聊天服务。使用支持 JSON Schema 的 llama.cpp 兼容端点。以下为本次参考配置，不要求将模型放进仓库。

| 组件 | 参考文件 |
|---|---|
| [模型仓库](https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF/tree/a06e946bb6b655725eafa393f4a9745d460374c9) | Qwen3-4B-Instruct-2507-Q4_K_M.gguf，2,497,281,120 字节 |
| 模型 SHA-256 | 3605803b982cb64aead44f6c1b2ae36e3acdb41d8e46c8a94c6533bc4c67e597 |
| [llama.cpp b13640](https://github.com/ggml-org/llama.cpp/releases/tag/b13640) | llama-b13640-bin-win-vulkan-x64.zip |
| Windows 压缩包 SHA-256 | 0ff553d37a61fd652bc60baabbc88cf7b6a4160efe4919c1171841877406eb8b |

服务仅绑定 127.0.0.1。以下示例假设已经安装 llama-server，模型在 work 文件夹，work/local-key 为自己准备的随机密钥文件。选择未占用的端口，在独立终端运行服务。不要将密钥写进示例代码、日志或仓库。

```powershell
llama-server -m work/Qwen3-4B-Instruct-2507-Q4_K_M.gguf --host 127.0.0.1 --port 8080 --api-key-file work/local-key --no-webui -ngl 99 -c 6144 -np 1
```

另一个终端从项目根目录运行以下命令。客户端只连接数字回环地址，不经系统代理，不跟随重定向。必须自行确认接收方是自己控制的本地推理进程，不能使用将请求转发外部的代理。

```powershell
$env:EXPERIENCE_MEMORY_LOCAL_KEY = (Get-Content -LiteralPath work/local-key -Encoding UTF8 -Raw).Trim()
python -B -m learning.cases --port 8080
python -B -m learning.reflect work/episode.jsonl --workspace local --focus B --port 8080 --show
```

不指定 --db 时只用内存。若要保留候选，使用专用的 --db work/ideas.sqlite。--show 只用于本地查看，会显示可能涉及私人的判断。--model 是本地服务接受的模型别名。输入为 UTF-8 JSONL，每行一个对象。身份由可信接入端标注，不能由模型自行声明。

```json
{"id":"m1","episode":"a","at":1700000000,"role":"user","text":"大家讨论时我没选得票最多的方案。"}
{"id":"m2","episode":"a","at":1700000001,"role":"assistant","text":"你不喜欢投票吗？"}
{"id":"m3","episode":"a","at":1700000002,"role":"user","text":"投票没问题，但唯一负责夜班的人还没看到改动。我想听他先说说具体影响。"}
```

- 默认 messages 接受 user 和 assistant。--source codex 仅投递指定日志里过滤后的用户消息，避免把工具日志、系统指令或含大量附件的助手输出送入模型。--first 与 --last 是从 1 开始、包含两端的筛选编号。上下文依赖助手表述时，应改用已经核对过的 messages 格式。
- 工作场景通过 Python 的 reflect_into(db, rows, "C", model, now, verified=True) 接受 check。只在宿主能够验证事件来自检查器时设置此标记。对带有规范化期望值的检查记录，候选的引用须覆盖每一类期望值及至少一个已有的失败项。超过三类时应先划分更小的完整问题；不应为通过检查而删去反例。默认命令行不接受自称是检查器的文本。可显式选择 --source checks --focus C，导入自己控制的 v0.3 检查器结果。该选项由调用人担保来源，不对文件签名作认证。同一段要求目的、目标、环境与检查维度一致，缺少实际操作或无法归因时整段拒绝。当前 C 只生成待验证方法，不提高已执行次数。
- 离线查看不需要模型。运行 python -B -m learning.reflect --workspace local --db work/ideas.sqlite --show。加 --reject 并附候选 ID 可停用该项。运行 python -B -m learning --workspace local --db work/ideas.sqlite --forget a 可清除经历 a 在该库中的内容，包含同根的其他学习结果。
- 运行 python -B -m unittest discover 可检查结构化边界。两项原有 BGE 集成检查需要设置 EXPERIENCE_MEMORY_MODEL。执行真实生成请另运行 learning.cases，不以模拟模型的单元测试代替真实推理。

## 本地核对一项工作经验

examples/expiry.ndjson 是项目内部四次检查的可复放结果，测试数据是虚构的。旧版 617c965 和当前版分别处理两种情况。两份年代久远的独立材料首次被归纳时，旧版错误拒绝，当前版允许归纳。已有一份材料支撑的猜想到期后，重新拿同一份材料与另一份合并时，两版都拒绝计票。两条路径相似，但期望结果不同。仅给模型看前一条路径，很容易丢掉限制条件。

```powershell
python -B -m learning.reflect examples/expiry.ndjson --source checks --focus C --workspace trial --db work/guard.sqlite --show
python -B -m learning.reflect examples/film.ndjson --focus B --workspace trial --db work/guard.sqlite --show
python -B -m learning.reflect examples/film.ndjson --focus B --workspace trial --db work/guard.sqlite --evidence
```

第一条回放正反例，可能因缺少一种结果的引用而不写入。第二条回放剪辑对话。第三条命令不调用模型。只有候选处于有效期且提供的原始文件与之前输入一致，才按字符位置重读引文，重新校验发言人、消息和片段指纹。若没有候选、文件已经被修改或判断被封锁，不展示证据。对于检查器输入，回查对象是格式化后的检查记录。它仅核实模型引用了什么，无法证明来稿本身属实。

## 尚未解决

这一版的重点是归纳开放主题与控制证据质量。它没有在长期对话中自动切分事件，也没有持续监听、跨经历提升置信度或自动把候选注入每次回答。完整对话的选择会影响结果。逐字核对只能证明这句话出现过，不能证明模型给出的解释正确。
