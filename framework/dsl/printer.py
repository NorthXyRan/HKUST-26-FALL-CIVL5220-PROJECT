"""AST -> C# source in the Text2MBL style (named or positional arguments)."""

from __future__ import annotations

import json

from .ast import ListLit, Program, Ref, Stmt, UVLit, Value
from .signatures import BY_ID


def fmt_value(value: Value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "null"
    if isinstance(value, Ref):
        return value.name
    if isinstance(value, (int, float)):
        if isinstance(value, float) and value.is_integer() and abs(value) < 1e15:
            return str(int(value))
        return repr(value)
    if isinstance(value, str):
        return json.dumps(value)
    if isinstance(value, UVLit):
        if value.name:
            return value.name
        return f"new UV({fmt_value(value.x)}, {fmt_value(value.y)})"
    if isinstance(value, ListLit):
        return f"new List<{value.elem_type}> {{ " + ", ".join(fmt_value(v) for v in value.items) + " }"
    raise TypeError(f"cannot print {value!r}")


def print_stmt(stmt: Stmt, style: str = "named") -> str:
    if stmt.index_of:
        source, index = stmt.index_of
        return f"{stmt.decl_type or 'Module'} {stmt.var} = {source}[{index}];"
    sig = BY_ID[stmt.sig]
    parts = []
    for param in sig.params:
        value = stmt.args[param.name]
        parts.append(f"{param.name}: {fmt_value(value)}" if style == "named" else fmt_value(value))
    call = ("new " + sig.callee if sig.kind == "constructor" else sig.callee) + "(" + ", ".join(parts) + ");"
    if stmt.var is None:
        return call
    return f"{stmt.decl_type if stmt.decl_type and stmt.decl_type != 'var' else sig.returns} {stmt.var} = {call}"


def print_program(program: Program, style: str = "named", annotate: bool = False) -> str:
    lines = []
    for stmt in program.stmts:
        text = print_stmt(stmt, style)
        if annotate:
            tag = f"[{stmt.sid}]"
            if stmt.satisfies:
                tag += " satisfies: " + ", ".join(stmt.satisfies)
            text += f"  // {tag}"
        lines.append(text)
    return "\n".join(lines)
