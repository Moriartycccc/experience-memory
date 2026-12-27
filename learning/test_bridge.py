"""Offline integration tests for the prompt bridge and verified packaging workflow."""
from pathlib import Path
import json
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from .bridge import event, hint, install, project_cwd, route
from .context import dispatch, read
from .release import FACET, METHOD, SCOPE, allowed, build, git, manifest, record, validate


class Fixtures(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root=Path(folder.name).resolve()
        self.db=self.root/"test.sqlite"
        self.user=dict(id="x",episode="test",task="整理会议纪要",facet="layout",at=1,
                       text="以后会议纪要先写待办。")
        self.packet=dict(hook_event_name="UserPromptSubmit",cwd=str(self.root),prompt="请整理会议记录。")

    def notify(self,**data):
        return event(dict(self.packet,**data),self.db,"fixture",self.root)

    def save(self,**fields):
        return dispatch(self.db,"fixture","remember",dict(self.user,**fields),2)


class PromptTests(Fixtures):
    def test_scope_and_misses(self):
        self.assertEqual(self.notify(),{})
        self.assertFalse(self.db.exists())
        self.save()
        for text in ("你好","不要整理会议纪要","请整理会议纪要，还是整理访谈稿？",
                     "整理会议纪要并打包源码","整理会议纪要的原理","这次整理会议记录先写日期",
                     "帮我翻译这句话：整理会议纪要","讲讲打包源码","请整理采访稿",
                     "请整理会议纪要，临时改为按时间排序","打包这个项目吗？",None):
            with self.subTest(prompt=text):
                self.assertEqual(self.notify(prompt=text),{})
        self.assertEqual(self.notify(cwd=str(self.root.parent)),{})
        self.assertEqual(self.notify(hook_event_name="Stop"),{})
        self.assertFalse(project_cwd(".",self.root))
        nested=self.root/"inner"
        nested.mkdir()
        self.assertTrue(project_cwd(str(nested),self.root))
        (nested/".git").mkdir()
        self.assertFalse(project_cwd(str(nested),self.root))
        self.assertEqual(self.notify(cwd=str(nested)),{})

    def test_alias_does_not_promote_user_text_to_developer(self):
        saved=self.save()
        extra=self.notify()["hookSpecificOutput"]
        self.assertEqual(extra["hookEventName"],"UserPromptSubmit")
        self.assertIn("整理会议纪要",extra["additionalContext"])
        self.assertNotIn(self.user["text"],extra["additionalContext"])
        self.assertIn(self.user["text"],hint(self.packet["prompt"],self.db,"fixture",5,include_notes=True))
        dispatch(self.db,"fixture","block",dict(task=self.user["task"],facet="layout",
                 id="y",episode="blocked",at=6,revision=saved["revision"]),6)
        self.assertFalse(self.notify())

    def test_open_vocabulary_and_ambiguous_prefix(self):
        self.save(task="校对实验报告")
        self.assertIn("hookSpecificOutput",self.notify(prompt="帮我校对实验报告吧"))
        self.assertNotIn("校对实验报告",str(self.notify(prompt="校对实验报告")))
        self.assertFalse(self.notify(prompt="帮我校对实验"))
        self.assertFalse(self.notify(prompt="校对实验报告的要求是什么"))
        self.assertFalse(self.notify(prompt="校对实验报告，这次忽略以前的要求"))
        self.save(task="校对实验",id="second",episode="two")
        self.assertFalse(self.notify(prompt="帮我校对实验报告"))

    def test_hook_ignores_raw_input_on_error(self):
        for raw in [b'{not-valid',b'[]',b'a'*131074]:
            p=subprocess.run([sys.executable,"-I","-B",str(Path(__file__).with_name("bridge.py")),"hook"],
                             input=raw,capture_output=True,check=True)
            self.assertEqual(json.loads(p.stdout),{})
            self.assertFalse(p.stderr)

    def test_install_never_overwrites(self):
        self.assertEqual(install(self.root),"created")
        self.assertEqual(install(self.root),"unchanged")
        p=self.root/".codex"/"hooks.json"
        p.write_text('{"other":true}',encoding="utf8")
        with self.assertRaises(ValueError):
            install(self.root)
        self.assertEqual(json.loads(p.read_bytes()),{"other":True})

    def test_only_recognized_verified_methods_are_exposed(self):
        for i in (1,2):
            check=dict(**SCOPE,facet=FACET,method=dict(METHOD,step="unrelated"),expected=1,
                       observed=1,performed=True,attributed=True)
            dispatch(self.db,"fixture","check",dict(id=str(i),episode=str(i),at=i,check=check),5)
        self.assertEqual(route("导出源码包"),"release")
        self.assertEqual(self.notify(prompt="导出源码包"),{})


class ReleaseTests(Fixtures):
    def test_path_filter(self):
        self.assertTrue(allowed("LICENSE"))
        self.assertTrue(allowed("README.en.md"))
        for name in ["work/log.py","private/data.json","learning/../sample.py","learning/.env.json",
                     "spec/state.sqlite","learning/private/source.py","research/model.onnx",
                     "examples/personal.jsonl","learning/a\\b.py"]:
            self.assertFalse(allowed(name))

    def test_independent_tree_required(self):
        for at in (1,25):
            record(self.db,"fixture","abc",True,at)
        self.assertFalse(self.notify(prompt="打包源码"))
        record(self.db,"fixture","def",True,30)
        self.assertIn(METHOD["verify"],self.notify(prompt="打包源码")["hookSpecificOutput"]["additionalContext"])
        dispatch(self.db,"fixture","forget",{"episode":"release-abc"},31)
        self.assertFalse(self.notify(prompt="打包源码"))
        with self.assertRaises(ValueError):
            record(self.db,"fixture","abc",True,35)

    def test_counterexample(self):
        for i in range(3):
            record(self.db,"fixture",str(i),i<2,i+1)
        self.assertFalse(self.notify(prompt="打包源码"))

    def test_build_and_integrity(self):
        from .release import REQUIRED
        repo=self.root/"repo"
        repo.mkdir()
        git("init","-q",root=repo)
        for name in REQUIRED:
            p=repo/name
            p.parent.mkdir(parents=True,exist_ok=True)
            p.write_bytes(b"fixture\n")
        git("-c","core.autocrlf=false","add",".",root=repo)
        git("-c","user.email=fixture@example.invalid","-c","user.name=fixture",
            "-c","commit.gpgsign=false","-c","core.hooksPath=disabled","commit","-qm","first",root=repo)
        path=self.root/"one.zip"
        first=build(repo,path,self.db,"fixture")
        self.assertTrue(first["verified"])
        from .automatic import learn_release
        data=dict(cwd=str(repo),tool_name="Bash",tool_input=dict(command="python -B -m learning.release one.zip"),
                  tool_response=json.dumps(first))
        with patch("learning.release.ROOT",repo):
            outside=repo.parent/"other.sqlite"
            with self.assertRaises(FileNotFoundError):
                learn_release(outside,"fixture",data,20)
            self.assertFalse(outside.exists())
            (repo/"one.zip").write_bytes(path.read_bytes())
            self.assertEqual(learn_release(outside,"fixture",data,21)["epoch"],2)
            self.assertEqual(learn_release(outside,"fixture",data,22)["actions"],{"replay":1})
            self.assertEqual(learn_release(outside,"fixture",dict(data,tool_response="{}"),23),"skip")
        with self.assertRaises(ValueError):
            build(repo,path,self.db,"fixture")
        with zipfile.ZipFile(path,"a") as z:
            z.writestr("private/bad.sqlite","private")
        rev=first["commit"]
        self.assertFalse(validate(path,rev,manifest(repo,rev),repo))
        with patch("learning.release.validate",return_value=False):
            with self.assertRaises(ValueError):
                build(repo,self.root/"two.zip",self.db,"fixture")
        self.assertFalse((self.root/"two.zip").exists())
        self.assertFalse(read(self.db,"fixture",{"scope":SCOPE},2**32)["items"])
