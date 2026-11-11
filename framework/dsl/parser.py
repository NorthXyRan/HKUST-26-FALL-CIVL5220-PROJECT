"""Parser for the Text2MBL action language (a small C# subset).

Accepts both the named-argument style (``data/dataset/origin``) and the positional style
(``data/dataset/positional``).  Overloads are resolved by parameter names and by argument
types, including enum membership (a "west" literal can be a direction but not a corner).

Errors never abort the whole program: each bad statement yields a ``ParseIssue`` and is
dropped, so later statements still parse and the verifier can localise the failure.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from .ast import ListLit, Program, Ref, Stmt, UVLit, Value
from .signatures import BY_CALLEE, BY_ID, CORNERS, DIRECTIONS, SETS, SPLITS, Signature

TOKEN_RE = re.compile(r"""
    (?P<ws>\s+)
  | (?P<str>"(?:[^"\\]|\\.)*")
  | (?P<num>-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)
  | (?P<ident>[A-Za-z_]\w*)
  | (?P<punct>[(){}\[\]<>,;:=.])
""", re.VERBOSE)

DECL_TYPES = {"Module", "Unit", "Room", "List<Module>", "var"}


class ParseError(Exception):
    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind


@dataclass
class ParseIssue:
    line: int
    kind: str        # syntax | unknown_function | bad_arguments | undefined_variable | type_error | duplicate_variable
    message: str
    source: str


@dataclass
class _Tok:
    kind: str
    text: str


def _tokenize(text: str) -> list[_Tok]:
    tokens, pos = [], 0
    while pos < len(text):
        m = TOKEN_RE.match(text, pos)
        if not m:
            raise ParseError("syntax", f"unexpected character {text[pos]!r}")
        pos = m.end()
        if m.lastgroup != "ws":
            tokens.append(_Tok(m.lastgroup, m.group()))
    return tokens


def _strip_comments(code: str) -> str:
    return re.sub(r"//[^\n]*", "", code)


def split_statements(code: str) -> list[tuple[int, str]]:
    """Split source into (line_number, statement_text) at top-level semicolons."""
    code = _strip_comments(code)
    out, buf, line, start_line, depth, in_str = [], [], 1, 1, 0, False
    for i, ch in enumerate(code):
        if not buf and ch.isspace():
            if ch == "\n":
                line += 1
            continue
        if not buf:
            start_line = line
        buf.append(ch)
        if ch == '"' and (i == 0 or code[i - 1] != "\\"):
            in_str = not in_str
        elif not in_str:
            if ch in "({[":
                depth += 1
            elif ch in ")}]":
                depth -= 1
            elif ch == ";" and depth == 0:
                out.append((start_line, "".join(buf).strip()))
                buf = []
        if ch == "\n":
            line += 1
    if "".join(buf).strip():
        out.append((start_line, "".join(buf).strip()))
    return out


class _StmtParser:
    def __init__(self, tokens: list[_Tok]):
        self.toks, self.i = tokens, 0

    def peek(self, k: int = 0) -> _Tok | None:
        j = self.i + k
        return self.toks[j] if j < len(self.toks) else None

    def take(self, text: str | None = None, kind: str | None = None) -> _Tok:
        tok = self.peek()
        if tok is None or (text is not None and tok.text != text) or (kind is not None and tok.kind != kind):
            want = text or kind
            got = tok.text if tok else "end of statement"
            raise ParseError("syntax", f"expected {want!r}, got {got!r}")
        self.i += 1
        return tok

    def at(self, text: str) -> bool:
        tok = self.peek()
        return tok is not None and tok.text == text

    # type := IDENT ('<' IDENT '>')?
    def type_name(self) -> str:
        name = self.take(kind="ident").text
        if self.at("<"):
            self.take("<")
            inner = self.take(kind="ident").text
            self.take(">")
            name = f"{name}<{inner}>"
        return name

    def statement(self) -> dict:
        if self.peek() and self.peek().text == "Utils" and self.peek(1) and self.peek(1).text == ".":
            expr = self.expr()
            self.take(";")
            return {"var": None, "decl_type": None, "expr": expr}
        decl_type = self.type_name()
        var = self.take(kind="ident").text
        self.take("=")
        expr = self.expr()
        self.take(";")
        if self.peek() is not None:
            raise ParseError("syntax", f"unexpected {self.peek().text!r} after ';'")
        return {"var": var, "decl_type": decl_type, "expr": expr}

    def expr(self) -> Any:
        tok = self.peek()
        if tok is None:
            raise ParseError("syntax", "unexpected end of statement")
        if tok.text == "new":
            self.take("new")
            type_name = self.type_name()
            if type_name.startswith("List<"):
                elem = type_name[5:-1]
                if self.at("("):
                    self.take("(")
                    self.take(")")
                self.take("{")
                items = []
                while not self.at("}"):
                    items.append(self.expr())
                    if not self.at("}"):
                        self.take(",")
                self.take("}")
                return ListLit(elem, tuple(items))
            if type_name == "UV":
                self.take("(")
                x = self.number()
                self.take(",")
                y = self.number()
                self.take(")")
                return UVLit(x, y)
            return ("call", type_name, self.args())
        if tok.text == "Utils":
            self.take("Utils")
            self.take(".")
            method = self.take(kind="ident").text
            return ("call", f"Utils.{method}", self.args())
        if tok.kind == "str":
            self.i += 1
            return bytes(tok.text[1:-1], "utf-8").decode("unicode_escape")
        if tok.kind == "num":
            return self.number()
        if tok.kind == "ident":
            self.i += 1
            if tok.text == "true":
                return True
            if tok.text == "false":
                return False
            if tok.text == "null":
                return None
            if tok.text == "initial_point":
                return UVLit(0.0, 0.0, "initial_point")
            if self.at("["):
                self.take("[")
                index = int(self.take(kind="num").text)
                self.take("]")
                return ("index", tok.text, index)
            return Ref(tok.text)
        raise ParseError("syntax", f"unexpected {tok.text!r}")

    def number(self) -> float | int:
        text = self.take(kind="num").text
        value = float(text)
        return int(value) if value.is_integer() and "." not in text and "e" not in text.lower() else value

    def args(self) -> list[tuple[str | None, Any]]:
        self.take("(")
        out = []
        while not self.at(")"):
            name = None
            if self.peek() and self.peek().kind == "ident" and self.peek(1) and self.peek(1).text == ":":
                name = self.take().text
                self.take(":")
            out.append((name, self.expr()))
            if not self.at(")"):
                self.take(",")
        self.take(")")
        return out


def _matches(type_: str, value: Any, env: dict[str, str]) -> str | None:
    """Return None if `value` fits parameter type `type_`, else a reason."""
    if type_ in ("Module", "Unit", "Room"):
        if not isinstance(value, Ref):
            return f"expected a {type_} variable"
        if value.name not in env:
            return f"undefined variable {value.name!r}"
        if env[value.name] != type_:
            return f"{value.name!r} is a {env[value.name]}, not a {type_}"
        return None
    if type_ == "List<Module>":
        if not isinstance(value, ListLit) or value.elem_type != "Module":
            return "expected new List<Module> { ... }"
        for item in value.items:
            reason = _matches("Module", item, env)
            if reason:
                return reason
        return None
    if type_ == "List<double>":
        if not isinstance(value, ListLit) or value.elem_type not in ("double", "int", "float"):
            return "expected new List<double> { ... }"
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in value.items):
            return "List<double> items must be numbers"
        return None
    if type_ == "UV":
        return None if isinstance(value, UVLit) else "expected initial_point or new UV(x, y)"
    if type_ == "num":
        return None if isinstance(value, (int, float)) and not isinstance(value, bool) else "expected a number"
    if type_ == "bool":
        return None if isinstance(value, bool) else "expected true/false"
    if not isinstance(value, str):
        return "expected a string"
    allowed = {"dir": DIRECTIONS, "align": DIRECTIONS + ("none",), "corner": CORNERS,
               "split": SPLITS, "set": SETS}.get(type_)
    if allowed and value not in allowed:
        return f"{value!r} not in {list(allowed)}"
    return None


def _bind(sig: Signature, args: list[tuple[str | None, Any]], env: dict[str, str]) -> tuple[dict, tuple, list[str]]:
    """Bind call arguments to a signature. Returns (args, explicit names, problems)."""
    bound: dict[str, Any] = {}
    problems: list[str] = []
    explicit: list[str] = []
    positional_done = False
    for k, (name, value) in enumerate(args):
        if name is None:
            if positional_done:
                problems.append("positional argument after named argument")
                continue
            if k >= len(sig.params):
                problems.append(f"too many arguments ({len(args)} > {len(sig.params)})")
                continue
            name = sig.params[k].name
        else:
            positional_done = True
        param = sig.param(name)
        if param is None:
            problems.append(f"unknown parameter {name!r}")
            continue
        if name in bound:
            problems.append(f"parameter {name!r} given twice")
            continue
        reason = _matches(param.type, value, env)
        if reason:
            problems.append(f"{name}: {reason}")
        bound[name] = value
        explicit.append(name)
    for param in sig.params:
        if param.name not in bound:
            if param.required:
                problems.append(f"missing required parameter {param.name!r}")
            else:
                bound[param.name] = param.default
    ordered = {p.name: bound[p.name] for p in sig.params if p.name in bound}
    return ordered, tuple(explicit), problems


def resolve_call(callee: str, args: list[tuple[str | None, Any]], env: dict[str, str]) -> tuple[Signature, dict, tuple]:
    # The C# library takes `document` first; programs may include it (MainClass.cs style).
    args = [(n, v) for n, v in args if not (n == "document" or (n is None and v == Ref("document")))]
    candidates = BY_CALLEE.get(callee)
    if not candidates:
        known = sorted({s.callee for sigs in BY_CALLEE.values() for s in sigs})
        raise ParseError("unknown_function", f"unknown function {callee!r}; known: {known}")
    results = []
    for sig in candidates:
        bound, explicit, problems = _bind(sig, args, env)
        results.append((len(problems), sig, bound, explicit, problems))
    ok = [r for r in results if r[0] == 0]
    if len(ok) == 1:
        return ok[0][1], ok[0][2], ok[0][3]
    if len(ok) > 1:
        # Prefer the overload with the fewest parameters (the most specific match).
        ok.sort(key=lambda r: len(r[1].params))
        if len(ok[0][1].params) < len(ok[1][1].params):
            return ok[0][1], ok[0][2], ok[0][3]
        raise ParseError("bad_arguments", f"ambiguous call to {callee}: {[r[1].id for r in ok]}")
    best = min(results, key=lambda r: r[0])
    undefined = [p for p in best[4] if "undefined variable" in p]
    kind = "undefined_variable" if undefined else "bad_arguments"
    raise ParseError(kind, f"no overload of {callee} matches; closest {best[1].id}: " + "; ".join(best[4]))


def parse_program(code: str, strict: bool = False) -> tuple[Program, list[ParseIssue]]:
    """Parse a program. With strict=True the first issue raises ParseError."""
    env: dict[str, str] = {}            # variable -> type
    stmts: list[Stmt] = []
    issues: list[ParseIssue] = []
    for line, text in split_statements(code):
        try:
            raw = _StmtParser(_tokenize(text)).statement()
            expr, var, decl_type = raw["expr"], raw["var"], raw["decl_type"]
            if var is not None and var in env:
                raise ParseError("duplicate_variable", f"variable {var!r} is already defined")
            if isinstance(expr, tuple) and expr[0] == "call":
                sig, bound, explicit = resolve_call(expr[1], expr[2], env)
                if var is None and sig.returns is not None and sig.kind == "constructor":
                    raise ParseError("syntax", f"result of {sig.callee} must be assigned to a variable")
                if var is not None:
                    if sig.returns is None:
                        raise ParseError("type_error", f"{sig.callee} returns nothing")
                    if decl_type not in ("var", sig.returns):
                        raise ParseError("type_error", f"{sig.callee} returns {sig.returns}, declared {decl_type}")
                    env[var] = sig.returns
                stmt = Stmt(sid="", sig=sig.id, args=bound, explicit=explicit, var=var,
                            decl_type=decl_type, line=line, source=text)
            elif isinstance(expr, tuple) and expr[0] == "index":
                _, source, index = expr
                if var is None:
                    raise ParseError("syntax", "indexing must be assigned to a variable")
                if source not in env:
                    raise ParseError("undefined_variable", f"undefined variable {source!r}")
                if env[source] != "List<Module>":
                    raise ParseError("type_error", f"{source!r} is a {env[source]}, not a List<Module>")
                if decl_type not in ("var", "Module"):
                    raise ParseError("type_error", f"{source}[{index}] is a Module, declared {decl_type}")
                env[var] = "Module"
                stmt = Stmt(sid="", sig=None, args={}, var=var, decl_type=decl_type,
                            index_of=(source, index), line=line, source=text)
            else:
                raise ParseError("syntax", "statement must be a constructor, a Utils call or an index")
            stmt.sid = f"s{len(stmts) + 1}"
            stmts.append(stmt)
        except ParseError as exc:
            issue = ParseIssue(line, exc.kind, str(exc), text)
            if strict:
                raise ParseError(exc.kind, f"line {line}: {exc}") from None
            issues.append(issue)
    return Program(stmts), issues


def signature_of(stmt: Stmt) -> Signature | None:
    return BY_ID.get(stmt.sig) if stmt.sig else None
