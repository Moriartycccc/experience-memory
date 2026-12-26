"""Projection of a trusted v0.3 check stream. Never parse a chat as a check stream."""
from spec.reference import require, encode
from .engine import validate_check


def verified_rows(rows):
    """Preserve failures and relative order. The caller authenticates the producer."""
    result = []
    scope = None
    for row in rows:
        require(row.get("role") == "tool", "not a tool record")
        check = row.get("check")
        validate_check(check)
        current = (check["goal"], check["artifact"], check["environment"], check["facet"])
        if scope is None:
            scope = current
        require(current == scope, "mixed task scopes")
        require(check["performed"] is True and check["attributed"] is True, "ambiguous result")
        expected, actual = encode(check["expected"]), encode(check["observed"])
        require(max(len(expected), len(actual)) <= 96, "oversized result")
        action = check["method"]
        status = "通过" if expected == actual else "未通过"
        text = (f"任务 {scope[0]}，对象 {scope[1]}，环境 {scope[2]}。"
                f"步骤：{action['step']}。检查：{action['verify']}。"
                f"期望 {expected}，实际 {actual}，本项{status}。例外：{action['except']}。")
        result.append(dict(id=row["id"], episode=row["episode"], at=row["at"], role="check", text=text))
    return result
