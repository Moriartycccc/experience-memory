"""Daily prompt and friendly CLI regression checks, with disposable local data."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from .context import dispatch, location
from .daily import daily_cwd, possible_note, respond
from .release import ROOT, WORKSPACE


class Daily(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp=Path(folder.name).resolve()
        self.chat=self.tmp/"Codex/2026-01-01/new-chat"
        self.chat.mkdir(parents=True)
        self.db=self.tmp/"private"/location(WORKSPACE).name
        self.env=dict(os.environ,CODEX_HOME=str(self.tmp),PYTHONIOENCODING="utf-8")

    def run_cli(self,*cmd,fail=False,local=True):
        flags=["--db",str(self.db)] if local else []
        proc=subprocess.run([sys.executable,"-B",str(ROOT/"em.py"),*flags,*cmd],
                            env=self.env,cwd=self.tmp,capture_output=True,timeout=10)
        self.assertEqual(proc.returncode!=0,fail,proc.stderr.decode("utf8","replace"))
        return proc.stdout.decode("utf8")

    def signal(self,prompt):
        with patch('learning.context.DEFAULT_DIR',self.db.parent):
            response=respond(dict(hook_event_name="UserPromptSubmit",prompt=prompt,cwd=str(self.chat)),
                             self.tmp,self.tmp)
        return response.get("hookSpecificOutput",{}).get("additionalContext","")

    def test_new_chat_boundary(self):
        self.assertTrue(daily_cwd(str(self.chat),self.tmp))
        self.assertFalse(daily_cwd(str(self.tmp),self.tmp))
        self.assertFalse(daily_cwd(str(self.chat.parent),self.tmp))
        self.assertIn("EM9-DAILY",self.signal("经验记忆自检"))
        self.assertFalse(self.db.exists())
        (self.chat/".git").mkdir()
        self.assertFalse(self.signal("经验记忆自检"))

    def test_active_and_inactive(self):
        self.assertIn("SKILL.md",self.signal("经验记忆，记住这条要求"))
        self.assertIn("仓库",self.signal("继续上次的记忆项目"))
        for prompt in ("随便聊聊","帮我打包源码","这次别用经验记忆","帮我整理会议纪要",
                       "解释一下经验记忆的原理","x"*2001):
            self.assertFalse(self.signal(prompt))
        self.assertFalse(self.db.exists())

    def test_preview_alias_and_correction(self):
        task="整理会议记录"
        text="以后先写会议结论。"
        result=self.run_cli("remember",task,text)
        self.assertIn("版本 1",result)
        self.assertIn(text,self.run_cli("show","整理会议纪要"))
        self.assertIn("整理会议纪要",self.signal("请整理会议记录"))
        self.assertNotIn(text,self.signal("请整理会议记录"))
        self.assertFalse(self.signal("这次整理会议记录先写发言人"))
        self.run_cli("remember",task,"更改要求",fail=True)
        self.run_cli("correct",task,"以后先写未决事项。","--revision","1")
        self.run_cli("pause",task,"--revision","1",fail=True)
        self.run_cli("pause",task,"--revision","2")
        self.assertFalse(self.signal("整理会议记录"))
        self.assertIn("blocked",self.run_cli("show",task))

    def test_hash_equivalence_and_retraction(self):
        for i,task in enumerate(("校对实验报告","整理Word文档","整 理 模板")):
            self.assertFalse(possible_note(self.tmp,"请"+task))
            dispatch(self.db,WORKSPACE,"remember",dict(task=task,id=str(i),episode=str(i),at=1,
                     facet="order",text="以后先检查标题。"),2)
            self.assertTrue(possible_note(self.tmp,"请"+task))
            self.assertIn("SKILL.md",self.signal("帮我"+task))
            dispatch(self.db,WORKSPACE,"forget",dict(episode=str(i)),3)
            self.assertFalse(self.signal("帮我"+task))

    def test_explicit_forget(self):
        task="排版论文"
        result=self.run_cli("remember",task,"以后先检查摘要。")
        episode=re.search(r"[a-f0-9]{32}",result)[0]
        self.run_cli("forget",episode,fail=True)
        self.assertTrue(self.signal(task))
        self.run_cli("forget",episode,"--confirm")
        self.assertFalse(self.signal(task))

    def test_user_installer_respects_existing_hooks(self):
        dest=self.tmp/"hooks.json"
        self.run_cli("daily",local=False)
        payload=json.loads(dest.read_bytes())
        self.assertIn("daily.py",payload["hooks"]["UserPromptSubmit"][0]["hooks"][0]["command"])
        self.run_cli("daily",local=False)
        dest.write_text('{"other":true}',encoding="utf8")
        self.run_cli("daily",local=False,fail=True)
        self.assertEqual(json.loads(dest.read_bytes()),{"other":True})
