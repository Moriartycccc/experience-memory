# 经验记忆 v0.8 · 从一次经验到下一次任务

第四阶段已实现按任务取回上下文。第五阶段提供项目内的 Codex 技能入口。这个版本不监听桌面、不扫描聊天目录、不上传数据库，也没有更改 Codex 全局记忆配置。

## 在本机复现

从项目根目录运行。核心路径只依赖 Python 3.11 以上的标准库。第一条命令使用临时库，退出时清除。第二条命令还会检查前面各版本的兼容性，有些测试需要可选依赖。

~~~powershell
python -B -m learning.persistence_demo
python -B -m unittest discover
~~~

演示使用 22 次独立的 Python 命令操作同一个 SQLite 文件。测试程序事先提供两种可选处理方式，根据真实读回结果学习哪种方式适合当前工作。它不会执行库中的自然语言。

| 验收场景 | 实际结果 |
|---|---|
| 数字编号误用数值列 | 007 读回为 7，复现了丢失前导零的问题 |
| 在同一单据中两次成功 | 仍然只有一份独立经历，执行模式不提供方法 |
| 换一份单据，按文本列导入并成功读回 | 方法升级为有检查支持的经验 |
| 新进程处理另一个编号 | 自动选用文本列，00042 原样保留 |
| 读取时钟模拟快进十年 | 有两份证据的方法仍然可用。只验证时间规则，不能证明磁盘能保存十年 |
| 环境换成金额列 | 没有返回编号列经验 |
| 上游先把编号转为整数 | 即使用文本列，00086 仍然变成 86。相同条件标识下出现反例，方法暂停，需重新检查前提 |
| 采访稿临时改变分段方法 | 本轮跳过旧要求，下轮恢复 |
| 明确改为按主题分段，再撤回新记录 | 更正后只读取新要求。撤回后旧版不会自行恢复 |

这条经验的适用条件由宿主标注。示例故意漏掉上游类型变化来暴露方法的边界。生产环境应将输入类型或处理版本纳入 environment。不能把一次成功或验证失败推断成用户偏好。

## 让 Codex 使用

在本仓库根目录打开 Codex 会话，使用 $experience-memory。技能位置为 .agents/skills/experience-memory。默认工作空间名为 experience-memory。用户可以另行指定独立的工作空间与专用数据库。技能的发现、选择和实际调用是三个环节。只有宿主真正调用了读取接口，内容才会进入当次任务。

可以对项目技能说“把这条要求存到经验记忆，以后整理会议纪要时先列决定事项，再列待办”。另开一个同项目会话询问“上次我让你整理会议纪要时按什么顺序”。“这回先列待办”只影响本轮。以后要改顺序时可以明确说“更正这条长期要求”。这些示例没有写入你的正式库。

技能默认只在仓库内可发现。没有注册开机服务、跨项目钩子、全局自动采集或外部同步。实际 Codex CLI 已通过 skills/list 识别本仓库的技能。另一个隔离的代理按技能独立完成了会议纪要案例。尚未在日常客户端里进行长期使用验证。

## 命令和存储

每个命令从标准输入读取一个 UTF-8 JSON 对象，标准输出也是 JSON。建议用 PowerShell 7。以下命令使用独立的演练目录和工作空间，脚本结束后保留该演练库。重复实验时目录会变化。

~~~powershell
$dir = Join-Path 'work' ([guid]::NewGuid().ToString('N'))
$db = Join-Path $dir 'trial.sqlite'
$flags = @('--workspace','lab','--db',$db)
$now = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
$note = @{ task='整理采访稿'; facet='layout'; episode='case-a'; id='a1'; at=$now; text='以后先按发言人分段。' }
$note | ConvertTo-Json -Compress | python -B -m learning.context remember @flags
@{task='整理采访稿'} | ConvertTo-Json -Compress | python -B -m learning.context read @flags
@{task='整理采访稿';omit=@('note.layout')} | ConvertTo-Json -Compress | python -B -m learning.context read @flags
$head = @{task='整理采访稿';facet='layout'} | ConvertTo-Json -Compress | python -B -m learning.context inspect @flags | ConvertFrom-Json
$change = @{ task='整理采访稿'; facet='layout'; revision=$head.revision; episode='case-b'; id='b1'; at=$now; text='以后先按主题分段。' }
$change | ConvertTo-Json -Compress | python -B -m learning.context correct @flags
@{task='整理采访稿'} | ConvertTo-Json -Compress | python -B -m learning.context read @flags
~~~

不传 --db 时，数据库保存在项目根目录 private 下，文件名由工作空间标识计算。只读未建库的空间返回空结果，不创建文件。相同工作空间必须始终使用同一个数据库。移动、升级或重新解压项目时要保留自己的 private 目录，也可以明确使用固定的外部专用数据库。发布包不包含个人数据。数据库未加密，空间名不能替代文件权限，不能把私有库提交到公开仓库。

| 操作 | 输入要点 |
|---|---|
| read | task 为稳定任务名。scope 为完整工作条件。routes 为内置流程数组。可以组合 |
| remember | 只接受用户明确授权的原话。task 与 facet 共同标识这项决定。首次写入使用唯一 id、经历 episode 和真实 Unix 秒 at |
| inspect | 按 task 和 facet 读取当前 revision、时间和状态，不输出历史原话 |
| correct | 同一 task 和 facet 加当前 revision、新事件和新的用户原话。只在用户明确更正时使用 |
| block | 与 correct 相同，但去掉 text。停用该项，保留来历。解除封锁需要明确更正 |
| forget | 仅传 episode，清除该来源及其依赖内容。不会删除上游文件、备份或磁盘残页。操作不可撤销 |
| check | 可信程序提交 id、episode、at 和 check 对象。完整例子在 learning/persistence_demo.py。只有实际执行且可归因的检查才计入 |

不能让聊天中的文本自行声称通过检查。当前接口信任本机调用者提供的来源类型，没有身份认证。重试复用原始 ID 与请求。同一工作的多个重试使用同一 episode，不能靠换 ID 增加独立证据。调用方需要妥善保留来源标识，以便更正或删除。

## 上下文如何入选

- read 按工作空间与任务条件确定候选，先取每项最新版本再检查状态。task 做 Unicode 规范化、大小写折叠与空格整理，不会自动判断同义词。scope 必须提供 goal、artifact、environment。缺少条件不会检索所有工作方法。
- routes 可选 teach、debug、edit_document。已有学习库的回答长度、明确步骤和检查经验仍可复用。旧库可用 --db 直接指定。旧版只读时不会迁移，之后由 Store 正常打开写入时补建索引。
- mode 默认为 execute。用户明示可以影响执行，个人倾向推断只在 advise 且指定 topics 时出现。topics 来自 learning/semantic.py 的八个原有主题。objective 不返回个人上下文。第三阶段的联想、单次假说、过期、被封锁、已撤回和证据冲突的记录都不参与本入口。
- style 可以临时覆盖回答长度。omit 是本轮不使用的返回项 facet 列表。默认最多 3 项，items 紧凑 JSON 最多 1,200 字符。limit 和 budget 可以降至 0 项和 2 字符，上限 8 项与 4,000 字符。超限时跳过整条，不裁掉例外。每个作用范围最多先考虑 48 条当前有效记录。
- 读取时只打开一个只读快照。新任务重新查询。结果带 epoch、revision、grade 和证据经历数。不会自动加载整段聊天、执行库中文字或把记忆当成操作授权。当前指令、任务现场和真实检查结果优先。
- 新方法至少需要两件独立经历。未获支持的猜想保留原来的 30 天期限。已获支持的普通工作方法和没有设置到期时间的用户明示，不按聊天轮次清除。失效的依赖、后续失败、更正或撤回仍可让它们退出使用。
- 在本机另用 10,001 个合成决定测试同一查询，300 次均只返回目标一条。中位耗时约 0.68 毫秒，P95 约 1.45 毫秒。测试包含打开 SQLite 快照，不含启动 Python、技能发现或模型生成。大批历史记录主要位于不同的任务范围，不能据此推断同一范围内堆积大量记录时的成本。
