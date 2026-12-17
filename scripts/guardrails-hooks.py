#!/usr/bin/env python3
"""AST-based house-rule hooks (things a line regex cannot see).

bare-replace: a statement consisting of `x.replace(<str literal>, <str literal>)`
whose result is discarded. Strings are immutable, so this is a silent no-op;
os.replace / Path.replace are renames and take non-literal args, so the
two-string-literal shape is the discriminator.

defused-parseerror: a module that imports defusedxml but still catches only
`ParseError`. defusedxml signals an attack (entity expansion, DTD, external
reference) with DefusedXmlException, a ValueError subclass, NOT ParseError,
so `except ET.ParseError` lets the attack path escape unwrapped. The handler
must also name ValueError, DefusedXmlException, or Exception.

fixed-wait (`--fixed-wait`, hook no-fixed-wait-py): any `x.wait_for_timeout(...)`
call, and a `sleep` / `time.sleep` / `asyncio.sleep` statement when what runs
next clicks or types. "Next" is the statement that runs after the sleep, out of
its block if the sleep ends one (try -> else -> finally, loop -> else, and a
loop's next pass), and of that statement only what runs first: its header and
the first statement of each block it can enter. A def runs only its decorators
and defaults; a class body runs now, so its first statement is what runs first.
Excused by a `# qa-wait-ok: <why>` comment on any line the call spans.
This was a pygrep hook until 2026-10-17: a call the formatter wrapped over three
lines slipped past it, and --multiline reported only the first hit in a file.

mutmut-pragma (`--mutmut-pragma`, hook no-ignored-mutmut-pragma): a trailing
`# pragma: no mutate` that mutmut 3 does not read as covering its own line.
mutmut reads a trailing pragma only on the line a statement starts on, and only
when the comment ends that statement: inside brackets (an argument, an `or`
chain the formatter wrapped) it is ignored, and after a statement spanning lines
it covers the first line, not the one it sits on. data-aggregator-mcp #342
(2026-10-19) added two inside brackets; both suppressed nothing and the nightly
kept their mutants. Several lines take a `# pragma: no mutate start` / `end`
pair, each on a line of its own (those are not trailing, so not checked here).

dollar-anchor (`--dollar-anchor`, hook no-dollar-anchored-match): a pattern
literal that is meant to match the whole value but ends in `$`. Without
MULTILINE, `$` also matches before a trailing newline, so `^[A-Z0-9]+$` passes
"Q9LIV2\\n", which then fails downstream (a raw httpx InvalidURL) or reaches a
path. Whole-value means it starts with `^` or `\\A` (re.compile, re.match,
re.search), or it is given to re.match. Use `\\Z`, or `re.fullmatch` with no
anchors. re.fullmatch, MULTILINE patterns and a `\\s*$` ending (it already takes
the newline) are not checked. Excused by a
`# dollar-ok: <why>` comment on any line the call spans. plant-genomics-mcp
made this miss twice (GENE_TREE_ID_RE, then `_UNIPROT_ACCESSION_RE`), the
second after a lesson about the first.
"""

import ast
import io
import re
import sys
import tokenize
from pathlib import Path

N_REPLACE_ARGS = 2  # str.replace(old, new); renames never pass two literals
COVERS_DEFUSED = {"ValueError", "DefusedXmlException", "Exception", "BaseException"}
INTERACT = frozenset(
    {
        "click",
        "dblclick",
        "focus",
        "hover",
        "tap",
        "press",
        "press_sequentially",
        "type",
        "fill",
    }
)
QA_WAIT_OK = re.compile(r"qa-wait-ok:[ \t]*\S")
DEFS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
TRY = tuple(getattr(ast, n) for n in ("Try", "TryStar") if hasattr(ast, n))
LOOPS = (ast.For, ast.AsyncFor, ast.While)
BLOCK = (ast.stmt, ast.excepthandler, ast.match_case)
EXCUSE = "(or '# qa-wait-ok: <why>' on the call)"
MSG_WAIT_FOR_TIMEOUT = "wait_for_timeout is a fixed sleep: wait for the state " + EXCUSE
MSG_SLEEP_THEN_ACT = "a sleep, then a click or key press: wait for the state " + EXCUSE


def _is_str_literal(node):
    return isinstance(node, ast.Constant) and isinstance(node.value, str)


def bare_replace(tree, _src):
    for node in ast.walk(tree):
        if not isinstance(node, ast.Expr) or not isinstance(node.value, ast.Call):
            continue
        call = node.value
        if not (isinstance(call.func, ast.Attribute) and call.func.attr == "replace"):
            continue
        old_new = call.args[:2]
        if len(old_new) == N_REPLACE_ARGS and all(_is_str_literal(a) for a in old_new):
            yield node.lineno, "bare str.replace() discards its result (silent no-op)"


def _imports_defusedxml(tree):
    # Short lines on purpose: synced repos format-check at 88 AND at 100.
    for node in ast.walk(tree):
        modules = []
        if isinstance(node, ast.Import):
            modules = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            modules = [node.module or ""]
        if any(m.split(".")[0] == "defusedxml" for m in modules):
            return True
    return False


def _exc_names(handler_type):
    """Trailing names of the exception(s) an `except` clause catches."""
    nodes = handler_type.elts if isinstance(handler_type, ast.Tuple) else [handler_type]
    out = []
    for n in nodes:
        if isinstance(n, ast.Name):
            out.append(n.id)
        elif isinstance(n, ast.Attribute):
            out.append(n.attr)
    return out


def defused_parseerror(tree, _src):
    if not _imports_defusedxml(tree):
        return
    for node in ast.walk(tree):
        if not isinstance(node, ast.ExceptHandler) or node.type is None:
            continue
        names = _exc_names(node.type)
        if "ParseError" in names and not COVERS_DEFUSED.intersection(names):
            msg = (
                "except ParseError with defusedxml imported: DefusedXmlException is a "
                "ValueError, not a ParseError; the attack path escapes unwrapped"
            )
            yield node.lineno, msg


def _excused_lines(src):
    """Lines with a real `# qa-wait-ok: <why>` comment; a string does not count."""
    lines = set()
    for tok in tokenize.generate_tokens(io.StringIO(src).readline):
        if tok.type == tokenize.COMMENT and QA_WAIT_OK.search(tok.string):
            lines.add(tok.start[0])
    return lines


def _excused(node, ok_lines):
    return any(n in ok_lines for n in range(node.lineno, node.end_lineno + 1))


def _is_sleep(call):
    f = call.func
    if isinstance(f, ast.Name):
        return f.id == "sleep"
    return (
        isinstance(f, ast.Attribute)
        and f.attr == "sleep"
        and isinstance(f.value, ast.Name)
        and f.value.id in {"time", "asyncio"}
    )


def _stmt_call(stmt):
    """The call a bare expression statement makes, `await` unwrapped; else None."""
    if not isinstance(stmt, ast.Expr):
        return None
    value = stmt.value.value if isinstance(stmt.value, ast.Await) else stmt.value
    return value if isinstance(value, ast.Call) else None


def _runs_first(node):
    """What `node` runs first: a def its decorators and defaults (its body runs
    later); a try its body; any other node its expressions and the first
    statement of each block it can enter."""
    if isinstance(node, DEFS):
        a = node.args
        deco = getattr(node, "decorator_list", [])
        return [*deco, *a.defaults, *(d for d in a.kw_defaults if d)]
    out = []
    for field, value in ast.iter_fields(node):
        if isinstance(value, ast.AST):
            out.append(value)
        elif not isinstance(value, list):
            continue  # a name, constant or flag: nothing runs
        elif value and isinstance(value[0], ast.stmt):
            if field == "body" or not isinstance(node, TRY):
                out.append(value[0])
        elif field != "handlers":
            out.extend(v for v in value if isinstance(v, ast.AST))
    return out


def _interacts(stmt):
    """Does what `stmt` runs first click or type?"""
    stack = [stmt]
    while stack:
        node = stack.pop()
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in INTERACT
        ):
            return True
        stack.extend(_runs_first(node))
    return False


def _positions(tree):
    """Each statement, handler and match case -> (parent, field, index)."""
    where = {}
    for parent in ast.walk(tree):
        for field, value in ast.iter_fields(parent):
            if isinstance(value, list):
                for i, child in enumerate(value):
                    if isinstance(child, BLOCK):
                        where[child] = (parent, field, i)
    return where


def _then(parent, field):
    """Blocks of `parent` that run when its `field` block ends normally."""
    if isinstance(parent, LOOPS) and field == "body":
        return ("orelse",)
    if isinstance(parent, TRY):
        then = {"body": ("orelse", "finalbody"), "orelse": ("finalbody",)}
        return then.get(field, ("finalbody",) if field == "handlers" else ())
    return ()


def _successors(stmt, where):
    """The statements that can run after `stmt` ends normally: the next one, and
    the first statement of every loop whose body it ends (the next pass). Past
    the end of a function or the module, the caller resumes, unseen."""
    out = []
    node = stmt
    while node in where:
        parent, field, i = where[node]
        block = getattr(parent, field)
        if isinstance(node, ast.stmt) and i + 1 < len(block):
            return [*out, block[i + 1]]
        if isinstance(parent, DEFS):
            return out
        if isinstance(parent, LOOPS) and field == "body":
            out.append(block[0])
        for f in _then(parent, field):
            if getattr(parent, f):
                return [*out, getattr(parent, f)[0]]
        node = parent
    return out


def fixed_wait(tree, src):
    ok = _excused_lines(src)
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "wait_for_timeout"
            and not _excused(node, ok)
        ):
            yield node.lineno, MSG_WAIT_FOR_TIMEOUT
    where = _positions(tree)
    for stmt in where:
        call = _stmt_call(stmt)
        if not (call and _is_sleep(call)) or _excused(stmt, ok):
            continue
        if any(_interacts(nxt) for nxt in _successors(stmt, where)):
            yield stmt.lineno, MSG_SLEEP_THEN_ACT


MUTMUT_PRAGMA = re.compile(r"#\s*pragma:.*no mutate")
MSG_PRAGMA = (
    "mutmut ignores a trailing '# pragma: no mutate' here (inside brackets, or after a"
    " statement spanning lines): end a one-line statement with it, or wrap the lines"
    " in '# pragma: no mutate start' / '# pragma: no mutate end'"
)
_STMT_BREAK = (tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT)


def mutmut_pragma(_tree, src):
    start = None  # the line the statement being read started on
    tokens = list(tokenize.generate_tokens(io.StringIO(src).readline))
    for i, tok in enumerate(tokens):
        if tok.type in _STMT_BREAK:
            start = None
        elif tok.type == tokenize.COMMENT:
            trailing = tok.line[: tok.start[1]].strip() != ""
            if trailing and MUTMUT_PRAGMA.search(tok.string):
                ends_statement = tokens[i + 1].type == tokenize.NEWLINE
                if not (ends_statement and start == tok.start[0]):
                    yield tok.start[0], MSG_PRAGMA
        elif tok.type not in (tokenize.NL, tokenize.ENCODING) and start is None:
            start = tok.start[0]


DOLLAR_OK = re.compile(r"dollar-ok:[ \t]*\S")
MSG_DOLLAR = (
    "a whole-value pattern ending in '$' also matches before a trailing newline:"
    " end it with \\Z, or use re.fullmatch (or '# dollar-ok: <why>' on the call)"
)
_RE_CALLS = {"compile": 1, "match": 2, "search": 2}  # positional index of flags
_INLINE_FLAGS = re.compile(r"\(\?([aiLmsux]+)\)")


def _re_bindings(tree):
    """Names bound to the re module, and to re.compile / match / search, by any import."""
    mods, funcs = {"re"}, {}
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            mods |= {a.asname or a.name for a in n.names if a.name == "re"}
        elif isinstance(n, ast.ImportFrom) and n.module == "re" and not n.level:
            for a in n.names:
                if a.name in _RE_CALLS:
                    funcs[a.asname or a.name] = a.name
    return mods, funcs


def _is_re_module(expr, mods):
    if isinstance(expr, ast.Name):
        return expr.id in mods
    # __import__("re")
    return (
        isinstance(expr, ast.Call)
        and isinstance(expr.func, ast.Name)
        and expr.func.id == "__import__"
        and len(expr.args) == 1
        and isinstance(expr.args[0], ast.Constant)
        and expr.args[0].value == "re"
    )


def _re_call(node, mods, funcs):
    """'compile' / 'match' / 'search' for a call into re by any spelling; else None."""
    f = node.func
    if isinstance(f, ast.Attribute) and _is_re_module(f.value, mods):
        return f.attr if f.attr in _RE_CALLS else None
    if isinstance(f, ast.Name):
        return funcs.get(f.id)
    return None


def _pattern_text(expr):
    """A literal pattern's text; an f-string's with each {field} as one character."""
    if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
        return expr.value
    if isinstance(expr, ast.JoinedStr):
        text = ""
        for v in expr.values:
            text += v.value if isinstance(v, ast.Constant) else "\x00"
        return text
    return None


def _flag_names(expr, mods):
    """Names of re flags in a flags expression; None if it is not plain re.X | re.Y."""
    names = set()
    for n in ast.walk(expr):
        if isinstance(n, ast.Attribute) and _is_re_module(n.value, mods):
            names.add(n.attr)
        elif isinstance(n, ast.Name) and n.id not in mods and n.id != "__import__":
            return None  # a variable: what it holds is unknown
    return names


def _ends_in_dollar(pat, verbose):
    if verbose:
        pat = pat.rstrip()
    if not pat.endswith("$"):
        return False
    slashes = len(pat) - len(pat[:-1].rstrip("\\")) - 1
    if slashes % 2:  # an escaped '\$' is a literal dollar sign
        return False
    # '\s*$' already takes a trailing newline: it matches what '\s*\Z' does
    return not pat[:-1].endswith("\\s*")


def _dollar_ok_lines(src):
    lines = set()
    for tok in tokenize.generate_tokens(io.StringIO(src).readline):
        if tok.type == tokenize.COMMENT and DOLLAR_OK.search(tok.string):
            lines.add(tok.start[0])
    return lines


def dollar_anchor(tree, src):
    ok = None
    mods, funcs = _re_bindings(tree)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        kind = _re_call(node, mods, funcs)
        if kind is None or not node.args:
            continue
        text = _pattern_text(node.args[0])
        if text is None:
            continue
        flags = set()
        given = [kw.value for kw in node.keywords if kw.arg == "flags"]
        if len(node.args) > _RE_CALLS[kind]:
            given.append(node.args[_RE_CALLS[kind]])
        for expr in given:
            names = _flag_names(expr, mods)
            if names is None:
                break
            flags |= names
        else:
            lead = _INLINE_FLAGS.match(text)
            if lead:
                flags |= set(lead.group(1).upper())
                text = text[lead.end() :]
            if flags & {"M", "MULTILINE"}:
                continue
            whole = kind == "match" or text.startswith(("^", "\\A"))
            if whole and _ends_in_dollar(text, bool(flags & {"X", "VERBOSE"})):
                ok = _dollar_ok_lines(src) if ok is None else ok
                if not _excused(node, ok):
                    yield node.lineno, MSG_DOLLAR


CHECKS = (bare_replace, defused_parseerror)
FIXED_WAIT_CHECKS = (fixed_wait,)
MUTMUT_PRAGMA_CHECKS = (mutmut_pragma,)
DOLLAR_ANCHOR_CHECKS = (dollar_anchor,)


def check_files(paths, checks=CHECKS):
    rc = 0
    for p in paths:
        src = Path(p).read_text(encoding="utf-8")
        try:
            tree = ast.parse(src, filename=p)
        except SyntaxError as e:  # let ruff report syntax; do not mask it as a rule hit
            print(f"{p}: skipped (SyntaxError: {e.msg})", file=sys.stderr)
            continue
        hits = sorted(hit for check in checks for hit in check(tree, src))
        for line, msg in hits:
            print(f"{p}:{line}: {msg}")
            rc = 1
    return rc


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["--fixed-wait"]:
        sys.exit(check_files(args[1:], FIXED_WAIT_CHECKS))
    if args[:1] == ["--mutmut-pragma"]:
        sys.exit(check_files(args[1:], MUTMUT_PRAGMA_CHECKS))
    if args[:1] == ["--dollar-anchor"]:
        sys.exit(check_files(args[1:], DOLLAR_ANCHOR_CHECKS))
    sys.exit(check_files(args))
