# 从大批历史中自主发现联系

第三阶段 · v0.6 · 本地索引、后台复核、限频展示

这个版本解决的问题是如何找到值得一起读的几段原文，以及什么时候应该安静。v0.5 负责对这些原文提出可被推翻的判断。v0.6 增加了材料选择与展示边界。调用者可以只提供获得授权的经历流，不必逐一指定哪两件事有关。

## 运行边界

- 前台调用 Inbox.take 只查询与当前经历绑定的已完成结果。缺少结果、超时、数据库正在写入、不是探索模式时，返回空值。程序不等待向量计算或生成。只有调用端遵守此边界，才能获得相同的响应特性。
- 后台可以接受一段新经历，也可以扫描尚未检查过的历史。扫描用有上限的分页游标，优先处理新记录。每批之间保存位置，新加入的记录不会反复挤走旧记录。
- 这是一套可以嵌入客户端的接口。没有安装系统服务、修改 AGENTS.md、设置开机启动或给任何实际会话注入内容。需要宿主提交有权限的完成记录，或从命令行显式导入。
- 不同用户或不同授权范围使用不同的数据库。B 的用户表达与 C 的工具检查各自筛选。工作材料必须来自受信任的检查器。模型生成的解释、助手自己的总结不能当作用户证言。

## 一段新经历如何找到旧经历

1. **先判断值不值得找。** 检查发言人、临时限定和拒绝推断，降低普通事务、重复样板与简单问答的触发率。对长文本保留首尾用于编码，不能把被截取的摘要当成原文。
2. **建立两路索引。** 量化中文 BGE 生成 512 维语义向量，存为半精度。十二组随机投影把它放入相应的桶；查询时还尝试翻转最不确定的位。另一路取最多 64 个相邻汉字词组或英文词，找到适用理由中少见的共同表述。
3. **限制查询规模。** 每个桶最多取两端各 16 个编号，历史很长时也有机会找到早期案例。利用命中、相似度和样板重复度排序，最多对 192 条原文向量打分，最多展开 48 条候选正文。相似记录会折叠。一个桶的中部记录可能漏掉，稀有词也可能引入无关内容。
4. **可选的取舍概括。** 让本地生成模型分别概括这一条记录里“怎样做”和“想获得或避免什么”，再做一组向量和词组索引。它无权写入偏好。额外通道读取有上限的索引项和最近 64 个概括，最多比较 128 个概括向量。稀疏覆盖下，概括过的材料存在额外曝光的可能。
5. **用原文判定联系。** 送给生成模型的最多只有当前经历加两条旧经历，总计不超过 3000 字。提出判断后，每条引用还要单独经受复核，再进行整体反证检查。即使模型找出旧记录之间的关系，只要没有引用本次触发记录，也不展示。
6. **等待合适的机会。** 建议只与原触发经历绑定。前台不把过期建议带到下一个不相关的问题。模型产生的建议必须被视为可能有误的资料；不能变成执行指令或额外权限。

## 多想一步的成本与停止规则

| 位置 | 默认上限 | 到达上限时 |
|---|---|---|
| 宿主后台队列 | 8 项，单线程处理 | 拒绝新任务，调用方应保留原事件 |
| 单次历史扫描 | 24 条，最多启动 1 次关联复核 | 保存游标，下次接着走 |
| 关联复核 | 同一库每小时最多启动 3 次，每个来源 24 小时内只参与一次 | 不发起请求。失败也占预算 |
| 可选概括 | 每小时最多启动 4 次，每条材料仅尝试一次 | 跳过。模型失败或放弃也占预算 |
| 生成请求 | 每次关联最多 5 次调用，调用间检查是否空闲 | 不在前台重试 |
| 投递 | 最长保留 15 分钟，取用后全库冷却 6 小时 | 过期、用过或冷却中的内容不展示 |
| 系统资源 | 默认要求可用物理内存至少 1024 MiB | 跳过或暂停后台工作 |

以上是工程起点，不是经过人群验证的最佳参数。限频以本地库记录为准。删除来源会级联移除相应的历史记录，不能把限频机制作为严格计费或安全边界。后台发出的单次模型请求无法保证中途立即中止。宿主应在前台推理、游戏或其他高负载任务前调用 busy，恢复空闲后调用 available。系统默认只测可用内存，不自动判断所有 GPU 或 CPU 负载。

## 本地使用

在项目根目录操作。向量模型按 [v0.3 指南](03-learning.md) 准备。生成模型按 [v0.4 指南](04-episodes.md) 启动。命令只使用显式指定的 UTF-8 输入，不自动扫描聊天目录。每行一个 JSON 事件，同一经历的事件要连续，且时间有序。episode 与 id 使用稳定的不透明标识。不要以不同 ID 反复导入同一段经历。

```powershell
python -B -m learning.recall index --input examples/discovery.ndjson --workspace trial --db work/trial.sqlite
python -B -m learning.recall find --episode song --workspace trial --db work/trial.sqlite --details
python -B -m learning.recall sweep --workspace trial --db work/trial.sqlite --port 8080
python -B -m learning.recall status --workspace trial --db work/trial.sqlite --details
```

find 只做检索。sweep 自动挑选近期值得复核的一条经历；后续运行继续从游标检查旧记录。可选 --abstract 会在后台尝试建立取舍索引；也可用 frame 单独为一条记录建立概括。consider 适合宿主已经有新完成的经历 ID 时使用。若状态报告显示 song 有建议，可以读取一次，或明确封锁它。

```powershell
python -B -m learning.recall take --episode song --workspace trial --db work/trial.sqlite
python -B -m learning.recall dismiss --episode song --workspace trial --db work/trial.sqlite
```

新建议返回的 track 可供 v0.5 的 observe 使用，继续验证后来的独立证据。后续验证不会因为检索命中而自动增加。不同触发记录有不同标识，跨标识的近义判断还不能保证全局消歧。

### 集成示意

下面是宿主生命周期中的几个独立调用。只在空闲时对已授权的完整经历发起联想。前台在之后的合适时刻尝试取一次，没有结果就继续对话。不要把后台重活改成在回复之前同步运行。

```python
from learning.association_index import Archive
from learning.associate import Background
from learning.local_model import LocalChat
from learning.quick import Inbox
from learning.semantic import Encoder

path = "work/trial.sqlite"
Archive("trial", path).db.close()
inbox = Inbox(path, "trial")
worker = Background(path, "trial", lambda: Encoder("work/bge-zh"), LocalChat(8080))
worker.submit("song", mode="explore")
# 稍后，仍在讨论同一件事时
item = inbox.take("song", mode="explore")
# 宿主退出时
worker.close()
inbox.close()
```

新事件尚未进入库时，宿主可以改用 submit_completed(rows, mode="explore")。队列不是持久化消息系统。队列满时返回 False；忙碌超过等待时间、系统资源不足或进程退出可能丢弃工作，原始资料仍由宿主管理。命令行的进程启动、模型加载与存档处理耗时不属于常驻前台接口的测量。

## 数据与隐私

关联库需要回查原文，因而**会以明文保存所选文本**、时间、标识、向量及索引。默认不上传，不直接接入其他个人记忆库。即使没有保存模型概括的明文，其向量和词组索引也应视作敏感数据。--details 会把本地标识打印到终端。外部模型服务是否留日志由该服务决定。

使用 python -B -m learning --db work/trial.sqlite --workspace trial --forget song 使该来源从索引和已知派生关系中失效，并阻止相同 ID 重新导入。它不能清除原输入文件、外部备份或磁盘残页。不要把真实存档、模型或配置密钥加入发布包。若原始内容有变，请先纠正或撤回旧事件，不能用同一 ID 静默替换历史。

## 如何复查性能与误触发

```powershell
python -B -m learning.benchmark --size 20000 --rounds 5000
python -B -m unittest discover
```

基准只使用人工编写与模板生成的虚构经历，在临时目录创建并清理数据库。它测量批量索引、候选召回和常驻读取。它不会下载模型或发起生成请求。development 是调试用的对应关系。additional 是另外写的跨领域例子，静默规则调整时也参考过它们，不能称为盲测。找到预期记录只证明进入了候选集。模型能否正确理解、是否值得在当下说出，是另外两个问题。
