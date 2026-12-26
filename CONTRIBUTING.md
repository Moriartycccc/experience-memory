# 参与开发

从 Python 3.11 或更新版本和 Git 开始。标准库路径可以在无模型、无网络时运行。

~~~sh
python -B -m unittest discover
python -B em.py demo
~~~

要做更完整的测试，可参考 [本地向量模型配置](design/03-learning.md) 和 [合成实验](design/09-decisions.md)。测试的跳过项与可选依赖有关。Codex 实机探针需本机有 Codex CLI，默认不会在 CI 里运行。

改动记忆逻辑时，请用虚构材料给出可复现的输入、预期行为和反例。检查重试、跨空间隔离、纠正、撤回、到期与来源权限。不要将个人会话作为测试夹具。新增交付文件还需检查 learning/release.py 的打包清单。
