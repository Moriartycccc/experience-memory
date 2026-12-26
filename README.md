# 经验记忆 · Experience Memory

**让一次纠正，改变下次做事的方式。** 一个本地运行的 Python + SQLite 记忆原型，可选接入 Codex。

导入表格时，编号 007 变成了 7。你发现应当把编号按文本读取。两份独立单据都通过回读检查后，下次导入编号列时，程序就能找到这条方法。处理金额列时它会保持安静。出现反例，方法暂停。

[English overview](#english-overview) · [快速开始](#快速开始) · [接入 Codex](#接入-codex) · [证据与边界](#证据与边界) · [参与开发](CONTRIBUTING.md)

## 快速开始

在仓库根目录运行。核心功能需要 Python 3.11 或更新版本，无需下载模型、联网或配置 API 密钥。

~~~sh
python em.py demo
~~~

演示会在独立临时目录里用 22 次命令调用验证经验的形成、复用、暂停与撤回。输出包含这两项结果。

~~~text
初次导入   007 → 7
新进程导入 00042 → 00042
~~~

想试自己的要求，可以用单独的练习空间。下面的命令会保存一条本地记录。请用虚构内容练习，避开密钥和个人资料。

~~~sh
python em.py --workspace practice remember 整理会议纪要 "以后先列决定事项，再列待办。"
python em.py --workspace practice show 整理会议记录
python em.py --workspace practice preview "请整理会议纪要"
~~~

修改前先用 show 查看当前版本。下面的 1 和 2 对应全新练习库，换库时用实际版本号。

~~~sh
python em.py --workspace practice correct 整理会议纪要 "以后先写未解决的问题。" --revision 1
python em.py --workspace practice pause 整理会议纪要 --revision 2
~~~

| 需要做什么 | 命令 |
|---|---|
| 查看当前空间与记录数量 | python em.py status |
| 看全部命令 | python em.py --help |
| 只预览本轮会收到的提示 | python em.py preview "请整理采访稿" |
| 修改已暂停的要求并重新启用 | 使用 correct 和当前版本 |
| 撤回某一来源及依赖内容 | python em.py forget SOURCE_ID --confirm |

始终带上相同的 --workspace 或 --db。保存时会给出来源 ID，撤回前请核对。`forget` 不可撤销。可改用标准输入传入正文，减少命令历史中的明文。

## 接入 Codex

三个入口按需使用。没有安装 Codex 也可以用命令行和 Python 接口。

| 入口 | 怎样启用 | 做什么 |
|---|---|---|
| 项目技能 | 在仓库里使用 $experience-memory | 根据任务读取经验，在明确授权后更新 |
| 本仓库自动提示 | python em.py install | 只为当前仓库生成项目级配置 |
| 日常聊天试用 | python em.py daily | 在初始化过的 Codex 用户目录创建 hooks.json，只适配下述目录布局 |

钩子安装不会授予信任，也不会覆盖不同的已有配置。先检查代码和命令，再按 [Codex 官方说明](https://developers.openai.com/codex/hooks/) 审核项目和钩子。在新会话发送 **经验记忆自检** 可验证日常入口。可以在 /hooks 中停用。移动仓库或 Python 后须核对路径。

日常入口面向 Windows 的 Documents/Codex/年-月-日/会话目录和 codex-work 工作区根目录。用户级钩子进程可能在其他目录启动，但会先检查路径并退出。它只读本次提交，不扫描聊天、不自动保存、不向外部服务发送请求。个人要求命中时只附加读取提示。后续模型读取的内容可能随会话传给当前服务商。详见 [接入与性能](design/12-daily.md)。

## 证据与边界

- **用户明确要求**可以直接使用。本轮例外不覆盖长期偏好。明确更正后只读取新版本。
- **工作方法**要求目标、产物和环境一致。两次可归因的独立成功才能支持方法，同一次工作反复重跑不加票。检查器是受信任的输入端。
- **联想**保留为待验证的想法。普通执行上下文排除单次猜测。记忆不能授权对外操作，也不替代事实核验。
- 默认数据库位于 private/，使用明文 SQLite。每个使用者与独立项目请使用不同的空间和文件。不要提交个人数据库。详见 [数据安全](SECURITY.md)。

## 继续阅读

[持久经验接口](design/10-context.md) · [Codex 与源码检查器](design/11-codex.md) · [跨经历实验](design/09-decisions.md) · [架构演进](design/01-decisions.md) · [研究笔记](research/03-design.md)

## English overview

Experience Memory is a local-first Python and SQLite prototype for reusing verified experience across sessions. Run **python em.py demo** with Python 3.11+ to try it offline. The demo uses temporary data. The optional Codex integration requires separate review. Explicit preferences, independently checked procedures and tentative hypotheses have different permissions. Storage is plaintext. The core needs no model or API key.

This project is experimental.

## License

本项目采用 [MIT 许可证](LICENSE)。第三方依赖和可选模型各自遵循原有许可证。

Released under the [MIT License](LICENSE). Third-party dependencies and optional models retain their own licenses.
