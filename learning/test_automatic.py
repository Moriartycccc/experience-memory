"""All fixtures are synthetic. The caller never imports a real profile in these tests."""
from pathlib import Path
import json
import tempfile
import unittest
from unittest.mock import patch

from .automatic import extract, process, inventory, forget, verified_run, advice
from .context import location
from .history import import_all, find, forget_source, sources
from .hooks import configuration, install_at, receive
from .release import WORKSPACE


class Auto(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.path=self.root/"private"/location(WORKSPACE).name
        self.counter=0

    def event(self,**kw):
        data=dict(session_id="s",turn_id="t",cwd=str(self.root),hook_event_name="UserPromptSubmit")
        data.update(kw)
        return data

    def submit(self,msg,session="s",turn=None):
        self.counter+=1
        return process(self.event(prompt=msg,session_id=session,turn_id=turn or str(self.counter)),
                       self.path,WORKSPACE,self.root,self.counter)

    def work(self,session="s",ok=True,cmd="python -B -m unittest discover"):
        output="----"*10+"\nRan 2 tests in 0.048s\n\n"+("OK" if ok else "FAILED (failures=1)")
        event=self.event(session_id=session,turn_id=str(self.counter),hook_event_name="PostToolUse",
                         tool_use_id="tool",tool_name="Bash",tool_input={"command":cmd},tool_response=output)
        return process(event,self.path,WORKSPACE,self.root,self.counter)

    def rows(self):
        return inventory(self.path,WORKSPACE,2_000_000_000)

    def test_fresh_turn_and_correction(self):
        self.submit("我希望回答简短一点。")
        self.assertIn("简洁",self.submit("帮我解释浮力","next"))
        self.assertFalse(self.submit("这次回答详细一点","third"))
        self.assertIn("简洁",self.submit("为什么会这样？"))
        self.submit("我改主意了，以后回答详细。")
        self.assertIn("详细",self.submit("解释惯性"))
        self.assertNotIn("简洁",self.submit("解释惯性"))
        self.assertFalse(self.submit("晚上好"))

    def test_task_and_taste(self):
        self.submit("以后整理会议纪要时，先列出决定事项。")
        self.submit("我很喜欢木刻版画。")
        query=self.submit("请整理会议记录","new")
        self.assertIn("em.py recall",query)
        self.assertNotIn("决定事项",query)
        self.assertIn("em.py recall",self.submit("按我的喜好推荐几本书"))
        self.submit("我不再喜欢木刻版画了")
        self.assertEqual([r["value"] for r in self.rows() if r["kind"]=="taste"],["不喜欢 · 木刻版画"])

    def test_policy_variants(self):
        for text,cue in [("以后回答先说结论，再解释原因。","order"),
                         ("讲原理的时候我更喜欢先看个例子","examples"),
                         ("以后解释时先举例子","examples"),
                         ("今后画图时避免文字重叠，保证标注清晰","charts"),
                         ("我希望对话更自然一些，不要反复提问","conversation"),
                         ("以后修故障先复现","reproduce"),("以后改文档时保留原格式","format")]:
            with self.subTest(text=text):
                self.assertEqual(extract(text)[0][2],"auto."+cue)

    def test_no_private_or_proxy_rule(self):
        for text in ("别记这件事，我喜欢棋类","我喜欢小猫，密码是abc","今天我喜欢跑步",
                     "同事说他喜欢木版画","假如我喜欢阅读","“我喜欢看书”","我喜欢旅行吗？",
                     "我以前喜欢看书","我可能喜欢旅行","我喜欢跑步。其实并不喜欢。",
                     "我喜欢旅行\n不要记","我喜欢吃药物","我希望以后执行命令","我喜欢阅读，但只是示例"):
            self.assertIsNone(extract(text),text)
        self.submit("不要记录，我喜欢跑步")
        self.work()
        self.assertFalse(self.path.exists())

    def test_work_repeats_and_failure(self):
        self.submit("帮我测试")
        self.work()
        self.submit("再试试")
        self.work()
        self.assertEqual(inventory(self.path,WORKSPACE,self.counter)[0]["episodes"],1)
        self.assertFalse(self.submit("测试一下"))
        self.submit("再跑测试","two")
        self.work("two")
        self.assertIn("unittest",self.submit("帮我检查回归测试","new"))
        self.assertFalse(advice(self.path,WORKSPACE,"检查回归测试",self.root/"elsewhere",self.root,31))
        self.work("new",False)
        self.assertEqual(self.rows()[0]["grade"],"disputed")
        self.assertFalse(self.submit("回归测试"))

    def test_unverified_output(self):
        for cmd,out in (("echo pytest","1 passed in 2s"),("pytest","done"),("pytest","0 passed in 1s"),
                        ("pytest",dict(exit_code=1,output="2 passed in 3s")),
                        ("python -m unittest discover","---\nRan 0 tests in 0s\nOK"),
                        ("pytest; echo ok","1 passed in 3s")):
            self.assertIsNone(verified_run({"tool_name":"Bash","tool_input":{"command":cmd},"tool_response":out}))
        self.assertEqual(verified_run({"tool_name":"Bash","tool_input":{"command":"pytest -q"},
                         "tool_response":"... [100%]\n3 passed in 0.30s"}),("pytest",True))

    def test_paused_and_scope(self):
        with patch("learning.context.DEFAULT_DIR",self.path.parent):
            self.path.parent.mkdir()
            (self.path.parent/"learning.paused").touch()
            receive(self.event(prompt="以后回答简洁"),self.root,daily=False,work=False)
            self.assertFalse(self.path.exists())
            (self.path.parent/"learning.paused").unlink()
            receive(self.event(prompt="以后回答简洁",cwd=str(self.root.parent)),self.root,daily=False,work=False)
            self.assertFalse(self.path.exists())
            receive(self.event(prompt="以后回答简洁"),self.root,daily=False,work=False)
            self.assertEqual(self.rows()[0]["value"],"简洁")

    def test_install_and_read_only_upgrade(self):
        dest=self.root/"hooks.json"
        self.assertEqual(install_at(dest,self.root,daily=True,learn=False),"created")
        self.assertNotIn("PostToolUse",json.loads(dest.read_bytes())["hooks"])
        self.assertEqual(install_at(dest,self.root,daily=True),"updated")
        self.assertIn("PostToolUse",json.loads(dest.read_bytes())["hooks"])
        self.assertEqual(len(list(self.root.glob("hooks.json.bak-*"))),1)
        self.assertEqual(install_at(dest,self.root,daily=True),"unchanged")

    def history(self):
        directory=self.root/"archived_sessions"
        directory.mkdir(exist_ok=True)
        f=directory/"rollout-s.jsonl"
        rows=[dict(type="session_meta",payload=dict(id="s",cwd=str(self.root)))]
        for i,(role,text) in enumerate([("user","我喜欢木版画。"),("assistant","我喜欢音乐"),
                  ("user","密码是 abc"),("user","上周我们讨论了蝴蝶标本的制作方法。"),
                  ("user","以后回答简洁。"),("user","我改主意了，以后回答详细。")]):
            rows.append(dict(type="turn_context",payload=dict(turn_id=str(i))))
            rows.append(dict(type="response_item",timestamp=f"2020-01-01T00:00:0{i}Z",
                 payload=dict(type="message",role=role,content=[dict(type="input_text",text=text)])))
        f.write_text("".join(json.dumps(r)+"\n" for r in rows),encoding="utf8")

    def test_history_restore_replay_and_erasure(self):
        self.history()
        self.assertEqual(import_all(self.root,self.path,WORKSPACE)["files"],1)
        self.assertFalse(self.path.exists())
        self.assertEqual(import_all(self.root,self.path,WORKSPACE,apply=True)["added"],4)
        self.assertEqual(import_all(self.root,self.path,WORKSPACE,apply=True)["added"],0)
        self.assertEqual([r["value"] for r in self.rows() if r["kind"]=="length"],["详细"])
        self.assertFalse(find(self.path,WORKSPACE,"音乐"))
        self.assertFalse(find(self.path,WORKSPACE,"密码"))
        self.assertIn("em.py source",self.submit("还记得蝴蝶标本吗"))
        rev=next(r["id"] for r in self.rows() if r["kind"]=="length")
        forget(self.path,WORKSPACE,rev,2_000_000_000)
        self.assertFalse(find(self.path,WORKSPACE,"简洁"))
        hit=find(self.path,WORKSPACE,"木版画")[0]
        forget_source(self.path,WORKSPACE,hit["id"],2_000_000_000)
        self.assertFalse(sources(self.path,WORKSPACE,[hit["id"]]))
        import_all(self.root,self.path,WORKSPACE,apply=True)
        self.assertFalse(self.rows())
        self.assertFalse(find(self.path,WORKSPACE,"木版画"))

    def test_index_removed_on_forget(self):
        import importlib.util
        if not importlib.util.find_spec("numpy"):
            self.skipTest("optional numpy")
        from .history import index_meanings,semantic_find
        from .test_associate import Vector
        self.history()
        import_all(self.root,self.path,WORKSPACE,apply=True)
        with patch("learning.history.local_encoder",return_value=Vector()),patch("learning.capacity.room_for_work",return_value=True):
            self.assertEqual(index_meanings(self.path,WORKSPACE),4)
            self.assertEqual(index_meanings(self.path,WORKSPACE),0)
            first=semantic_find(self.path,WORKSPACE,"蝴蝶标本")[0]
            forget_source(self.path,WORKSPACE,first["id"],2_000_000_000)
            self.assertEqual(len(semantic_find(self.path,WORKSPACE,"蝴蝶标本")),3)

    def test_weak_cue_never_becomes_instruction(self):
        self.submit("我可能喜欢给照片调一点暖色，得看看实际效果")
        self.assertFalse(self.rows())
        self.assertTrue(find(self.path,WORKSPACE,"照片"))
        result=self.submit("还记得之前的照片调色方案吗")
        self.assertIn("em.py source",result)
        self.assertNotIn("暖色",result)
        self.assertFalse(self.submit("这次别用之前的照片调色方案"))

    def test_older_history_never_replaces_live(self):
        self.history()
        process(self.event(prompt="以后回答简洁",turn_id="later"),self.path,WORKSPACE,self.root,2_000_000_000)
        import_all(self.root,self.path,WORKSPACE,apply=True)
        self.assertEqual([r["value"] for r in self.rows() if r["kind"]=="length"],["简洁"])
