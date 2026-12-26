"""Run a real SQLite import across independent CLI processes, using fictional identifiers."""
import csv
from io import StringIO
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time

from .context import read

SCOPE = dict(goal="import",artifact="csv",environment="sqlite_codes")
METHOD = dict(step="编号列用 TEXT 类型导入",verify="读回编号并逐字符比较原始值",
              **{"except":"参与数值运算的列不适用"})


def import_value(original, preserve):
    """Exercise SQLite type affinity, rather than mocking its result."""
    with StringIO("code\n"+original+"\n") as stream:
        value=next(csv.DictReader(stream))["code"]
    db=sqlite3.connect(":memory:")
    try:
        db.execute("CREATE TABLE sample(code TEXT)" if preserve else "CREATE TABLE sample(code NUMERIC)")
        db.execute("INSERT INTO sample VALUES (?)",(value,))
        return str(db.execute("SELECT code FROM sample").fetchone()[0])
    finally:
        db.close()


def invoke(path, action, payload, workspace="fiction"):
    proc=subprocess.run([sys.executable,"-B","-m","learning.context",action,"--workspace",workspace,
                         "--db",str(path)],input=json.dumps(payload).encode(),capture_output=True,
                        timeout=12)
    if proc.returncode:
        raise RuntimeError("context subprocess failed: "+action)
    return json.loads(proc.stdout)


def exercise(path):
    now=int(time.time())-100
    count=0
    def call(action,data):
        nonlocal count
        count+=1
        return invoke(path,action,data)
    def lookup(scope=SCOPE):
        return call("read",{"scope":scope})["items"]
    def trial(i,episode,original,perform):
        current=lookup()
        # A method can select a pre-defined handler, never executable text.
        should_preserve=any(x["facet"]=="code_type" and x["value"]==METHOD for x in current)
        observed=import_value(original, should_preserve or perform)
        if perform:
            check=dict(**SCOPE,facet="code_type",method=METHOD,performed=True,attributed=True,
                       expected=original,observed=observed)
            call("check",dict(id=f"run{i}",episode=episode,at=now+i,check=check))
        return dict(input=original,output=observed,used_memory=should_preserve)
    initial=trial(1,"baseline","007",False)
    if initial["output"]!="7":
        raise AssertionError("baseline did not reproduce")
    trial(2,"order-a","007",True)
    after_one=lookup()
    trial(3,"order-a","0012",True)
    after_retry=lookup()
    trial(4,"order-b","00093",True)
    supported=lookup()
    automatic=trial(5,"new-session","00042",False)
    future=read(path,"fiction",{"scope":SCOPE},now+10*365*86400)["items"]
    other=lookup(dict(SCOPE,environment="sqlite_amounts"))
    # A distinct input exercises a real limitation of the same text-column method.
    # Passing an integer to SQLite already lost the zeros upstream.
    original="00086"
    observed=import_value(str(int(original)),True)
    check=dict(**SCOPE,facet="code_type",method=METHOD,performed=True,attributed=True,
               expected=original,observed=observed)
    call("check",dict(id="run6",episode="order-c",at=now+6,check=check))
    after_failure=lookup()
    if not (not after_one and not after_retry and len(supported)==1 and
            supported[0]["episodes"]==2 and supported[0]["grade"]=="supported" and
            automatic["used_memory"] and automatic["output"]=="00042" and
            future==supported and not other and not after_failure and original!=observed):
        raise AssertionError("persistence invariant failed")

    note=dict(id="user1",episode="letter-a",task="整理采访稿",facet="layout",at=now+7,
              text="以后整理采访稿时，先按发言人分段。")
    first=call("remember",note)
    query={"task":note["task"]}
    saved=call("read",query)
    once=call("read",dict(query,omit=["note.layout"]))
    restored=call("read",query)
    new=dict(note,id="user2",episode="letter-b",at=now+8,revision=first["revision"],
             text="以后整理采访稿时，先按采访主题分段。")
    call("correct",new)
    corrected=call("read",query)
    call("forget",{"episode":"letter-b"})
    forgotten=call("read",query)
    if not (saved==restored and saved["items"][0]["value"]==note["text"] and
            not once["items"] and corrected["items"][0]["value"]==new["text"] and
            not forgotten["items"]):
        raise AssertionError("correction invariant failed")
    return dict(processes=count,initial=initial,after_one=after_one,after_retry=after_retry,
                supported=supported,automatic=automatic,simulated_ten_years=future,
                other_environment=other,counterexample=dict(input=original,output=observed),
                after_failure=after_failure,original=saved,temporary=once,restored=restored,
                corrected=corrected,forgotten=forgotten)


def main():
    with tempfile.TemporaryDirectory() as folder:
        result=exercise(Path(folder)/"demo.sqlite")
        sys.stdout.buffer.write((json.dumps(result,ensure_ascii=False,indent=2)+"\n").encode())


if __name__=="__main__":
    main()
