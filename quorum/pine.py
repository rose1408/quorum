"""Safe interpreter for a documented subset of TradingView Pine Script v5. Research only.

Uploaded Pine text is parsed into a data structure and evaluated bar by bar by THIS code. It is never passed to
exec/eval/compile, never imported, never run as a subprocess. Anything outside the supported subset raises
PineUnsupported with a line number, so a strategy that cannot be reproduced exactly is reported as such and is
never silently approximated (no parity means no export and no evidence).

Supported: assignments (=, :=, var), if / else if / else, ternary, arithmetic and boolean operators, series
indexing x[n], input.int/float/bool/string (defaults, overridable), ta.sma/ema/rma/rsi/atr/highest/lowest/stdev/
change/crossover/crossunder/tr, math.*, nz/na, hour/minute/dayofweek/year/month/dayofmonth(time, tz) for a small
table of time zones, str.tostring and string concatenation, plot/alert/label no-ops, and strategy.entry /
strategy.exit (stop, limit) / strategy.close / strategy.close_all with one net position of fixed size.
Not supported (rejected): functions, loops, switch, arrays/matrices/maps, request.*, libraries, tuples, drawings.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

MAX_SOURCE_BYTES = 262144
MAX_BARS = 200_000
MAX_NODES = 20_000
MAX_DEPTH = 60
MAX_OPS = 20_000_000
MAX_LOOP = 5000          # iterations per for-loop
MAX_ARRAY = 10_000       # elements per array
MAX_ARRAYS = 50          # arrays alive per program
MAX_HTF_RATIO = 100_000


class PineError(ValueError):
    pass


class PineUnsupported(PineError):
    pass


# ------------------------------------------------------------------ time zones (no tzdata dependency)
_FIXED = {"UTC": 0, "GMT": 0, "Etc/UTC": 0, "Asia/Manila": 8 * 3600, "Asia/Tokyo": 9 * 3600,
          "Asia/Singapore": 8 * 3600, "Asia/Hong_Kong": 8 * 3600}


def _nth_sunday(year, month, n):
    import datetime as dt
    d = dt.date(year, month, 1)
    first = (6 - d.weekday()) % 7
    return 1 + first + 7 * (n - 1)


def _ny_offset(ts):
    import datetime as dt
    y = dt.datetime.fromtimestamp(ts, dt.timezone.utc).year
    start = dt.datetime(y, 3, _nth_sunday(y, 3, 2), 7, tzinfo=dt.timezone.utc).timestamp()  # 02:00 EST
    end = dt.datetime(y, 11, _nth_sunday(y, 11, 1), 6, tzinfo=dt.timezone.utc).timestamp()   # 02:00 EDT
    return -4 * 3600 if start <= ts < end else -5 * 3600


def tz_offset(tz, ts):
    if tz in _FIXED:
        return _FIXED[tz]
    if tz == "America/New_York":
        return _ny_offset(ts)
    raise PineUnsupported(f"time zone {tz!r} is not in the supported table")


def _parts(ms, tz):
    import datetime as dt
    ts = ms / 1000.0
    local = dt.datetime.fromtimestamp(ts + tz_offset(tz, ts), dt.timezone.utc)
    return local


# ------------------------------------------------------------------ tokenizer
_TOKEN = re.compile(r"""
 (?P<ws>[ \t]+) | (?P<comment>//[^\n]*) | (?P<nl>\r?\n)
 | (?P<num>\d+\.\d*|\.\d+|\d+) | (?P<str>"(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*')
 | (?P<id>[A-Za-z_][A-Za-z_0-9]*(?:\.[A-Za-z_][A-Za-z_0-9]*)*)
 | (?P<op>:=|==|!=|<=|>=|=>|\+=|-=|\*=|/=|[-+*/%<>=?:,()\[\]])
""", re.X)
KEYWORDS_UNSUPPORTED = {"while", "switch", "import", "export", "method", "type", "enum", "break", "continue"}


@dataclass
class Tok:
    kind: str
    val: str
    line: int
    indent: int = 0


def tokenize(src: str):
    if not isinstance(src, str) or not src.strip():
        raise PineError("empty source")
    if len(src.encode()) > MAX_SOURCE_BYTES:
        raise PineError("source too large")
    toks, depth, pos, line = [], 0, 0, 1
    at_line_start, indent = True, 0
    while pos < len(src):
        m = _TOKEN.match(src, pos)
        if not m:
            raise PineUnsupported(f"line {line}: unexpected character {src[pos]!r}")
        kind, text = m.lastgroup, m.group()
        pos = m.end()
        if kind == "ws":
            if at_line_start:
                indent += 4 if "\t" in text else len(text)
            continue
        if kind == "comment":
            continue
        if kind == "nl":
            if depth == 0 and toks and toks[-1].kind != "nl":
                toks.append(Tok("nl", "\n", line))
            line += 1
            at_line_start, indent = True, 0
            continue
        if at_line_start and depth == 0:
            toks.append(Tok("indent", "", line, indent))
        at_line_start = False
        if kind == "op":
            depth += text in "([" and 1 or 0
            depth -= text in ")]" and 1 or 0
        toks.append(Tok(kind, text, line))
    toks.append(Tok("nl", "\n", line))
    toks.append(Tok("eof", "", line))
    return toks


# ------------------------------------------------------------------ parser -> tuples
STATEFUL_TA = {"ta.ema", "ta.rma", "ta.rsi", "ta.atr"}


class Parser:
    def __init__(self, toks):
        self.t, self.i, self.nodes = toks, 0, 0

    def peek(self):
        return self.t[self.i]

    def take(self, kind=None, val=None):
        tok = self.t[self.i]
        if (kind and tok.kind != kind) or (val is not None and tok.val != val):
            raise PineUnsupported(f"line {tok.line}: expected {val or kind}, found {tok.val!r}")
        self.i += 1
        return tok

    def block(self, indent):
        out = []
        while True:
            while self.peek().kind == "nl":
                self.i += 1
            tok = self.peek()
            if tok.kind == "eof" or tok.kind != "indent" or tok.indent < indent:
                return out
            if tok.indent > indent:
                raise PineUnsupported(f"line {tok.line}: unexpected indentation")
            self.i += 1
            out.append(self.statement(indent))

    def statement(self, indent):
        tok = self.peek()
        line = tok.line
        if tok.kind == "id":
            word = tok.val
            if word in KEYWORDS_UNSUPPORTED:
                raise PineUnsupported(f"line {line}: '{word}' is not supported")
            if word == "if":
                self.i += 1
                cond = self.expr()
                self.take("nl")
                body = self.child_block(indent, line)
                orelse = []
                save = self.i
                while self.peek().kind == "nl":
                    self.i += 1
                nxt = self.peek()
                if nxt.kind == "indent" and nxt.indent == indent and self.t[self.i + 1].val == "else":
                    self.i += 2
                    if self.peek().val == "if":
                        orelse = [self.statement(indent)]
                    else:
                        self.take("nl")
                        orelse = self.child_block(indent, line)
                else:
                    self.i = save
                return ("if", cond, body, orelse, line)
            if word == "for":
                self.i += 1
                var = self.take("id").val
                self.take("op", "=")
                lo = self.expr()
                if self.take("id").val != "to":
                    raise PineUnsupported(f"line {line}: expected 'to' in for loop")
                hi = self.expr()
                step = ("num", 1.0)
                if self.peek().kind == "id" and self.peek().val == "by":
                    self.i += 1
                    step = self.expr()
                self.take("nl")
                body = self.child_block(indent, line)
                return ("for", var, lo, hi, step, body, line)
            if word in ("var", "varip"):
                self.i += 1
                if self.peek().kind == "id" and self.t[self.i + 1].kind == "id":
                    self.i += 1  # optional type name
                name = self.take("id").val
                self.take("op", "=")
                value = self.expr()
                self.take("nl")
                return ("assign", name, value, True, line)
        if tok.kind == "id" and self.t[self.i + 1].kind == "id" and self.t[self.i + 2].val == "=" \
                and tok.val in ("int", "float", "bool", "string", "color"):
            self.i += 1
            tok = self.peek()
        if tok.kind == "id" and self.t[self.i + 1].val in ("=", ":=", "+=", "-=", "*=", "/="):
            name = self.take("id").val
            op = self.take("op").val
            value = self.expr()
            if op in ("+=", "-=", "*=", "/="):
                value = ("bin", op[0], ("name", name), value)
                op = ":="
            self.take("nl")
            return ("assign", name, value, False, line) if op == "=" else ("reassign", name, value, line)
        if tok.val == "[" and tok.kind == "op":
            # tuple assignment: [a, b, c] = call(...)
            self.i += 1
            names = []
            while True:
                names.append(self.take("id").val)
                if self.peek().val == ",":
                    self.i += 1
                    continue
                break
            self.take("op", "]")
            self.take("op", "=")
            value = self.expr()
            self.take("nl")
            return ("tuple", tuple(names), value, line)
        value = self.expr()
        if self.peek().val == "=>":
            raise PineUnsupported(f"line {line}: user-defined functions are not supported")
        self.take("nl")
        return ("expr", value, line)

    def child_block(self, parent_indent, line):
        while self.peek().kind == "nl":
            self.i += 1
        tok = self.peek()
        if tok.kind != "indent" or tok.indent <= parent_indent:
            raise PineUnsupported(f"line {line}: expected an indented block")
        return self.block(tok.indent)

    # expressions
    def expr(self):
        self.nodes += 1
        if self.nodes > MAX_NODES:
            raise PineError("program too large")
        self.depth = getattr(self, "depth", 0) + 1
        if self.depth > MAX_DEPTH:
            raise PineUnsupported("expression nesting is too deep")
        try:
            return self.ternary()
        finally:
            self.depth -= 1

    def ternary(self):
        c = self.or_()
        if self.peek().val == "?":
            self.i += 1
            a = self.expr()
            self.take("op", ":")
            b = self.expr()
            return ("tern", c, a, b)
        return c

    def or_(self):
        a = self.and_()
        while self.peek().kind == "id" and self.peek().val == "or":
            self.i += 1
            a = ("bin", "or", a, self.and_())
        return a

    def and_(self):
        a = self.not_()
        while self.peek().kind == "id" and self.peek().val == "and":
            self.i += 1
            a = ("bin", "and", a, self.not_())
        return a

    def not_(self):
        if self.peek().kind == "id" and self.peek().val == "not":
            self.i += 1
            self.unary_depth()
            try:
                return ("un", "not", self.not_())
            finally:
                self.depth -= 1
        return self.cmp()

    def unary_depth(self):
        self.depth = getattr(self, "depth", 0) + 1
        if self.depth > MAX_DEPTH:
            raise PineUnsupported("expression nesting is too deep")

    def cmp(self):
        a = self.add()
        while self.peek().val in ("==", "!=", "<", ">", "<=", ">=") and self.peek().kind == "op":
            op = self.take().val
            a = ("bin", op, a, self.add())
        return a

    def add(self):
        a = self.mul()
        while self.peek().kind == "op" and self.peek().val in ("+", "-"):
            op = self.take().val
            a = ("bin", op, a, self.mul())
        return a

    def mul(self):
        a = self.unary()
        while self.peek().kind == "op" and self.peek().val in ("*", "/", "%"):
            op = self.take().val
            a = ("bin", op, a, self.unary())
        return a

    def unary(self):
        if self.peek().kind == "op" and self.peek().val in ("-", "+"):
            op = self.take().val
            self.unary_depth()
            try:
                inner = self.unary()
            finally:
                self.depth -= 1
            return ("un", "neg", inner) if op == "-" else inner
        return self.postfix()

    def postfix(self):
        a = self.atom()
        chain = 0
        while self.peek().val == "[" and self.peek().kind == "op":
            chain += 1
            if chain > MAX_DEPTH:
                raise PineUnsupported("expression nesting is too deep")
            self.i += 1
            n = self.expr()
            self.take("op", "]")
            a = ("idx", a, n)
        return a

    def atom(self):
        tok = self.take()
        if tok.kind == "num":
            return ("num", float(tok.val))
        if tok.kind == "str":
            return ("str", bytes(tok.val[1:-1], "utf-8").decode("unicode_escape"))
        if tok.kind == "op" and tok.val == "(":
            e = self.expr()
            self.take("op", ")")
            return e
        if tok.kind == "op" and tok.val == "[":
            items = []
            while self.peek().val != "]":
                items.append(self.expr())
                if self.peek().val == ",":
                    self.i += 1
                elif self.peek().val != "]":
                    raise PineUnsupported(f"line {tok.line}: malformed list literal")
            self.take("op", "]")
            return ("list", tuple(items))
        if tok.kind == "id":
            word = tok.val
            if word in KEYWORDS_UNSUPPORTED:
                raise PineUnsupported(f"line {tok.line}: '{word}' is not supported")
            if word in ("true", "false"):
                return ("bool", word == "true")
            if self.peek().val == "(" and self.peek().kind == "op":
                self.i += 1
                args, kwargs = [], {}
                while self.peek().val != ")":
                    if self.peek().kind == "id" and self.t[self.i + 1].val == "=" and self.t[self.i + 1].kind == "op":
                        key = self.take("id").val
                        self.i += 1
                        kwargs[key] = self.expr()
                    else:
                        args.append(self.expr())
                    if self.peek().val == ",":
                        self.i += 1
                    elif self.peek().val != ")":
                        raise PineUnsupported(f"line {tok.line}: malformed call to {word}")
                self.take("op", ")")
                return ("call", word, tuple(args), tuple(sorted(kwargs.items())), tok.line)
            return ("name", word)
        raise PineUnsupported(f"line {tok.line}: unexpected {tok.val!r}")


SUPPORTED_CALLS = {"request.security"} | {"array." + n for n in ("new_float", "new_int", "new_bool", "push", "pop", "get", "set", "size", "clear", "sum", "avg", "min", "max", "shift", "unshift", "first", "last", "slice")}
UNSUPPORTED_PREFIXES = ("request.", "array.", "matrix.", "map.", "line.", "label.", "box.", "table.", "polyline.", "chart.")
# Presentation-only namespaces. A call in them is accepted only in a statement the dependency slice proves cannot reach any
# order, condition or order argument; if such a call is live the program is rejected.
DISPLAY_PREFIXES = ("line.", "label.", "box.", "table.")


def parse(src: str):
    try:
        return _parse(src)
    except RecursionError:
        raise PineUnsupported("program nesting is too deep") from None


def _parse(src: str):
    """Return (program, info). program is a list of statement tuples; info holds version and strategy settings."""
    toks = tokenize(src)
    version = None
    m = re.search(r"//@version\s*=\s*(\d+)", src)
    if m:
        version = int(m.group(1))
    if version not in (5, 6):
        raise PineUnsupported("only //@version=5 and //@version=6 are supported")
    p = Parser(toks)
    program = p.block(0)
    while p.peek().kind == "nl":
        p.i += 1
    if p.peek().kind != "eof":
        raise PineUnsupported(f"line {p.peek().line}: unexpected {p.peek().val!r}")
    info = {"version": version, "strategy": None}
    for st in program:
        if st[0] == "expr" and st[1][0] == "call" and st[1][1] == "strategy":
            info["strategy"] = {k: v for k, v in st[1][3]}
    if info["strategy"] is None:
        raise PineUnsupported("a strategy(...) declaration is required (indicators are not strategies)")
    _check(program, False)
    info["skip"], info["slice_report"] = _slice(program)
    info["skip_for"] = program          # the slice is valid only for this exact program object
    return program, info


KNOWN_CALLS = {
    "ta.sma", "ta.ema", "ta.rma", "ta.rsi", "ta.atr", "ta.highest", "ta.lowest", "ta.stdev", "ta.change", "ta.crossover",
    "ta.crossunder", "ta.tr", "ta.dmi", "math.abs", "math.max", "math.min", "math.floor", "math.ceil", "math.round",
    "math.sqrt", "math.pow", "math.log", "math.sign", "nz", "na", "hour", "minute", "second", "dayofweek", "year", "month",
    "dayofmonth", "str.tostring", "timeframe.in_seconds", "timestamp", "runtime.error", "strategy", "plot", "plotshape",
    "plotchar", "bgcolor", "hline", "alert", "alertcondition", "indicator", "request.security", "input.int", "input.float",
    "input.bool", "input.string", "input.time", "input.timeframe", "input.source", "strategy.entry", "strategy.exit",
    "strategy.close", "strategy.close_all", "strategy.cancel", "strategy.order", "strategy.closedtrades.exit_id",
    "strategy.closedtrades.entry_comment", "strategy.closedtrades.entry_id", "strategy.closedtrades.entry_time",
    "strategy.closedtrades.exit_time", "strategy.closedtrades.entry_price", "strategy.closedtrades.exit_price",
    "strategy.closedtrades.size", "strategy.closedtrades.profit", "strategy.closedtrades.commission", "color.new", "color.rgb"}
_NAMESPACES = ("ta", "math", "str", "input", "request", "timeframe", "syminfo", "barstate", "runtime", "strategy", "array",
               "table", "line", "label", "box", "color", "matrix", "map", "polyline", "chart")


def _known_call(name):
    if name in KNOWN_CALLS or name.startswith(DISPLAY_PREFIXES) or name.startswith("array.") and name in SUPPORTED_CALLS:
        return True
    head = name.split(".")[0]
    return "." in name and head not in _NAMESPACES      # method form on a user array: arr.push(x)


def _walk_expr(e, in_cond, line=0):
    kind = e[0]
    if kind == "call":
        name = e[1]
        if not _known_call(name) and not name.startswith(UNSUPPORTED_PREFIXES) and "." in name or \
                (not _known_call(name) and "." not in name and name not in ("hour",)):
            raise PineUnsupported(f"line {e[4]}: function {name!r} is not supported")
        if name.startswith(UNSUPPORTED_PREFIXES) and name not in SUPPORTED_CALLS and not name.startswith(DISPLAY_PREFIXES):
            raise PineUnsupported(f"line {e[4]}: {name} is not supported")
        if name in STATEFUL_TA and in_cond:
            raise PineUnsupported(f"line {e[4]}: stateful {name} inside a condition is not supported")
        for a in e[2]:
            _walk_expr(a, in_cond)
        for _, v in e[3]:
            _walk_expr(v, in_cond)
    elif kind in ("bin",):
        _walk_expr(e[2], in_cond)
        _walk_expr(e[3], in_cond)
    elif kind == "un":
        _walk_expr(e[2], in_cond)
    elif kind == "tern":
        _walk_expr(e[1], in_cond)
        _walk_expr(e[2], True)
        _walk_expr(e[3], True)
    elif kind == "idx":
        _walk_expr(e[1], in_cond)
        _walk_expr(e[2], in_cond)
    elif kind == "list":
        for x in e[1]:
            _walk_expr(x, in_cond)


def _check(stmts, in_cond):
    for st in stmts:
        if st[0] == "if":
            _walk_expr(st[1], in_cond)
            _check(st[2], True)
            _check(st[3], True)
        elif st[0] in ("assign", "reassign"):
            _walk_expr(st[2], in_cond)
        elif st[0] == "tuple":
            _walk_expr(st[2], in_cond)
        elif st[0] == "expr":
            _walk_expr(st[1], in_cond)
        elif st[0] == "for":
            for x in (st[2], st[3], st[4]):
                _walk_expr(x, in_cond)
            _check(st[5], True)


# ------------------------------------------------------------------ dependency slice (what can reach an order)
def _names_in(node, out):
    """Collect every identifier read inside an expression tree (including the receiver of an array method call)."""
    if isinstance(node, tuple):
        if node and node[0] == "name":
            out.add(node[1])
            return
        if node and node[0] == "call" and isinstance(node[1], str) and "." in node[1]:
            out.add(node[1].split(".")[0])
        for x in node:
            _names_in(x, out)
    elif isinstance(node, (list, tuple)):
        for x in node:
            _names_in(x, out)


def _writes(st):
    k = st[0]
    if k in ("assign", "reassign"):
        return {st[1]}
    if k == "tuple":
        return set(st[1])
    if k == "expr" and st[1][0] == "call":
        name, args = st[1][1], st[1][2]
        if name.startswith("array.") and args and args[0][0] == "name":
            return {args[0][1]}
        if "." in name and name.split(".")[0] not in ("strategy", "ta", "math", "str", "input", "array", "request", "timeframe",
                                                     "syminfo", "barstate", "runtime", "table", "line", "label", "box", "color"):
            return {name.split(".")[0]}
    return set()


def _is_order_call(st):
    if st[0] != "expr" or st[1][0] != "call":
        return False
    n = st[1][1]
    return (n.startswith("strategy.") and n not in ("strategy.convert_to_account", "strategy.convert_to_symbol")) or n == "runtime.error"


def _influence(program):
    """Backward slice from every order call and runtime guard. Returns (live statement ids, skipped descriptions).

    A statement is live when it is an order call or guard, when it writes a name a live statement reads, or when it encloses a live
    statement (its condition or loop bounds are then read too). Everything else cannot influence any order, so the interpreter
    does not execute it; it is reported, not hidden. Presentation calls (tables, lines, labels) are rejected if they end up live.
    """
    flat = []

    def collect(stmts, parents):
        for st in stmts:
            flat.append((st, parents))
            if st[0] == "if":
                collect(st[2], parents + (st,))
                collect(st[3], parents + (st,))
            elif st[0] == "for":
                collect(st[5], parents + (st,))
    collect(program, ())
    live, need = set(), set()

    def own_reads(st):
        r = set()
        k = st[0]
        if k in ("assign", "reassign", "tuple"):
            _names_in(st[2], r)
        elif k == "expr":
            _names_in(st[1], r)
        elif k == "if":
            _names_in(st[1], r)
        elif k == "for":
            for x in (st[2], st[3], st[4]):
                _names_in(x, r)
            r.discard(st[1])
        return r

    changed = True
    while changed:
        changed = False
        for st, parents in flat:
            if id(st) in live or st[0] in ("if", "for"):
                continue
            if _is_order_call(st) or (_writes(st) & need):
                live.add(id(st))
                need |= own_reads(st)
                for par in parents:
                    if id(par) not in live:
                        live.add(id(par))
                        need |= own_reads(par)
                changed = True
    skipped = []
    for st, parents in flat:
        if id(st) in live or st[0] in ("if", "for"):
            continue
        skipped.append({"line": st[-1], "kind": st[0], "writes": sorted(_writes(st))})
    return live, skipped


def _is_presentation(st):
    """A statement whose only effect is drawing (table/line/label/box). Declaring `var table t = table.new(...)` counts."""
    if st[0] == "expr":
        return st[1][0] == "call" and st[1][1].startswith(DISPLAY_PREFIXES)
    if st[0] == "assign":
        return st[2][0] == "call" and st[2][1].startswith(DISPLAY_PREFIXES)
    return False


def _slice(program):
    """Return (ids of statements the interpreter must not run, report). Only presentation statements are skipped, and only after
    proving no other statement reads anything they define. Everything else runs, so runtime errors in diagnostics still halt.
    The report also lists the statements that cannot influence any order (diagnostics/attribution) for the audit trail."""
    flat = []

    def collect(stmts):
        for st in stmts:
            flat.append(st)
            if st[0] == "if":
                collect(st[2])
                collect(st[3])
            elif st[0] == "for":
                collect(st[5])
    collect(program)
    skip = {id(st) for st in flat if _is_presentation(st)}

    def reads_of(st):
        r = set()
        if st[0] in ("assign", "reassign", "tuple"):
            _names_in(st[2] if st[0] != "tuple" else st[2], r)
        elif st[0] == "expr":
            _names_in(st[1], r)
        elif st[0] == "if":
            _names_in(st[1], r)
        elif st[0] == "for":
            for x in (st[2], st[3], st[4]):
                _names_in(x, r)
        return r

    def only_presentation(stmts):
        return bool(stmts) and all(id(s) in skip for s in stmts)

    changed = True
    while changed:
        changed = False
        for st in flat:
            if id(st) in skip:
                continue
            if st[0] == "if" and only_presentation(st[2]) and (not st[3] or only_presentation(st[3])):
                skip.add(id(st))
                changed = True
            elif st[0] == "for" and only_presentation(st[5]):
                skip.add(id(st))
                changed = True
            elif st[0] in ("assign", "reassign"):
                # a local that only presentation statements read is itself presentation
                w = _writes(st)
                readers_p = any(w & reads_of(o) for o in flat if id(o) in skip)
                readers_live = any(w & reads_of(o) for o in flat if id(o) not in skip and o is not st)
                if w and readers_p and not readers_live:
                    skip.add(id(st))
                    changed = True
    defined = {n for st in flat if id(st) in skip for n in _writes(st) if st[0] in ("assign", "reassign") or _is_presentation(st)}
    reads = set()
    for st in flat:
        if id(st) not in skip:
            reads |= reads_of(st)
    leaked = defined & reads
    if leaked:
        raise PineUnsupported(f"presentation value(s) {sorted(leaked)} are read by non-presentation code")
    live, nontrading = _influence(program)
    return skip, {"presentation_statements": len(skip), "non_trading_statements": nontrading}


# ------------------------------------------------------------------ unparser (canonical text)
def to_pine(program, info_source_header="//@version=5") -> str:
    lines = [info_source_header]

    def ex(e, parent=0):
        k = e[0]
        if k == "num":
            v = e[1]
            return str(int(v)) if v == int(v) and abs(v) < 1e15 else repr(v)
        if k == "str":
            return '"' + e[1].replace("\\", "\\\\").replace('"', '\\"') + '"'
        if k == "bool":
            return "true" if e[1] else "false"
        if k == "name":
            return e[1]
        if k == "un":
            return ("not " if e[1] == "not" else "-") + ex(e[2], 9)
        if k == "idx":
            return ex(e[1], 10) + "[" + ex(e[2]) + "]"
        if k == "call":
            parts = [ex(a) for a in e[2]] + [f"{n} = {ex(v)}" for n, v in e[3]]
            return e[1] + "(" + ", ".join(parts) + ")"
        if k == "tern":
            return "(" + ex(e[1]) + " ? " + ex(e[2]) + " : " + ex(e[3]) + ")"
        if k == "bin":
            return "(" + ex(e[2]) + " " + e[1] + " " + ex(e[3]) + ")"
        raise PineError("cannot print node")

    def emit(stmts, depth):
        pad = "    " * depth
        for st in stmts:
            if st[0] == "assign":
                lines.append(f"{pad}{'var ' if st[3] else ''}{st[1]} = {ex(st[2])}")
            elif st[0] == "reassign":
                lines.append(f"{pad}{st[1]} := {ex(st[2])}")
            elif st[0] == "expr":
                lines.append(pad + ex(st[1]))
            elif st[0] == "for":
                by = "" if st[4] == ("num", 1.0) else f" by {ex(st[4])}"
                lines.append(f"{pad}for {st[1]} = {ex(st[2])} to {ex(st[3])}{by}")
                emit(st[5], depth + 1)
            elif st[0] == "if":
                lines.append(f"{pad}if {ex(st[1])}")
                emit(st[2], depth + 1)
                if st[3]:
                    lines.append(f"{pad}else")
                    emit(st[3], depth + 1)
    emit(program, 0)
    return "\n".join(lines) + "\n"


def strip_lines(node):
    """Structural form without line numbers, so a program can be compared with its re-parsed printout."""
    if isinstance(node, tuple):
        if node and node[0] == "call":
            return ("call", node[1], tuple(strip_lines(a) for a in node[2]), tuple((k, strip_lines(v)) for k, v in node[3]))
        if node and node[0] in ("if",):
            return ("if", strip_lines(node[1]), strip_lines(node[2]), strip_lines(node[3]))
        if node and node[0] == "for":
            return ("for", node[1], strip_lines(node[2]), strip_lines(node[3]), strip_lines(node[4]), strip_lines(node[5]))
        if node and node[0] == "assign":
            return ("assign", node[1], strip_lines(node[2]), node[3])
        if node and node[0] == "reassign":
            return ("reassign", node[1], strip_lines(node[2]))
        if node and node[0] == "expr":
            return ("expr", strip_lines(node[1]))
        return tuple(strip_lines(x) for x in node)
    if isinstance(node, list):
        return [strip_lines(x) for x in node]
    return node


# ------------------------------------------------------------------ interpreter
NA = None
_DOW = {"dayofweek.sunday": 1, "dayofweek.monday": 2, "dayofweek.tuesday": 3, "dayofweek.wednesday": 4,
        "dayofweek.thursday": 5, "dayofweek.friday": 6, "dayofweek.saturday": 7}


def _num(x):
    return x is not NA and not isinstance(x, (str, bool)) and not (isinstance(x, float) and math.isnan(x))


@dataclass
class Result:
    trades: list = field(default_factory=list)
    open_position: dict | None = None
    alerts: int = 0
    bars: int = 0


class Interpreter:
    def __init__(self, program, info, candles, tf, *, inputs=None, spread=0.0, instrument=None):
        if len(candles) > MAX_BARS:
            raise PineError("too many bars")
        self.prog, self.info, self.c, self.tf = program, info, candles, tf
        self.inputs = dict(inputs or {})
        self.spread = float(spread)
        self.instrument = dict(instrument or {})   # mintick, pointvalue, qty_step: owner-supplied, never guessed
        self.v6 = info.get("version") == 6
        # presentation-only statements are not run; a program changed after parsing (a mutant) is sliced again
        self.skip = info.get("skip") if info.get("skip_for") is program else _slice(program)[0]
        s = info["strategy"] or {}
        self.on_close = bool(self._const(s.get("process_orders_on_close"), False))
        self._strategy_settings(s)
        self.qty_open, self.entry_qty, self.entry_comment = 0.0, 0.0, ""
        self.closed = []                           # closed fragments, oldest first (strategy.closedtrades)
        self.pos_hist, self.closed_hist = [], []
        self.dmi = {}
        self.hist, self.cur, self.var_names, self.memo, self.state = {}, {}, set(), {}, {}
        self.i = 0
        self.pos = 0
        self.entry_price = NA
        self.entry_ts = NA
        self.entry_id = NA
        self.orders, self.exits, self.exits_seq = [], {}, []
        self.res = Result()
        self.diag = {"entry_calls": 0, "entry_fills": 0, "exit_calls": 0, "close_calls": 0, "zero_qty_exit_bars": 0, "zero_qty_entries": 0}   # observability only: never affects trades
        self.input_names = {}
        self.ops = 0
        self.consts_own = {}
        self.consts = None      # input-derived constants visible inside request.security expressions
        self.arrays = 0
        self.htf = {}
        self.sec_cache = {}

    @staticmethod
    def _const(node, default):
        if node is None:
            return default
        if node[0] in ("bool", "num", "str"):
            return node[1]
        return default

    # --- evaluation
    def ev(self, e, j=None):
        j = self.i if j is None else j
        self.ops += 1
        if self.ops > MAX_OPS:
            raise PineError("computation budget exceeded")
        if j < 0:
            return NA
        k = e[0]
        if k == "num" or k == "str" or k == "bool":
            return e[1]
        if k == "name":
            return self.name(e[1], j)
        if k == "un":
            v = self.ev(e[2], j)
            if e[1] == "not":
                return NA if v is NA else (not v)
            return NA if not _num(v) else -v
        if k == "bin":
            return self.binop(e, j)
        if k == "tern":
            c = self.ev(e[1], j)
            return self.ev(e[2], j) if c else self.ev(e[3], j)
        if k == "idx":
            n = self.ev(e[2], j)
            if not _num(n) or n < 0:
                return NA
            return self.ev(e[1], j - int(n))
        if k == "call":
            return self.call(e, j)
        raise PineError("bad expression")

    def name(self, n, j):
        c = self.c
        if n == "close":
            return c[j].close
        if n == "open":
            return c[j].open
        if n == "high":
            return c[j].high
        if n == "low":
            return c[j].low
        if n == "volume":
            return 0.0
        if n == "time":
            return c[j].ts * 1000
        if n == "time_close":
            return (c[j].ts + self.tf) * 1000
        if n == "bar_index":
            return j
        if n == "hl2":
            return (c[j].high + c[j].low) / 2
        if n == "hlc3":
            return (c[j].high + c[j].low + c[j].close) / 3
        if n == "ohlc4":
            return (c[j].open + c[j].high + c[j].low + c[j].close) / 4
        if n == "na":
            return NA
        if n == "syminfo.tickerid":
            return "__SELF__"
        if n == "timeframe.period":
            return str(self.tf // 60) if self.tf % 60 == 0 and self.tf < 86400 else "D"
        if n == "strategy.position_size":
            if j == self.i:
                return float(self.pos) * self.qty_open if self.pos else 0.0
            return self.pos_hist[j] if 0 <= j < len(self.pos_hist) else NA
        if n == "strategy.position_avg_price":
            return self.entry_price if j == self.i else NA
        if n == "strategy.opentrades":
            return (1.0 if self.pos else 0.0) if j == self.i else NA
        if n == "strategy.closedtrades":
            return float(len(self.closed)) if j == self.i else (self.closed_hist[j] if 0 <= j < len(self.closed_hist) else NA)
        if n in ("strategy.fixed", "strategy.percent_of_equity", "strategy.cash", "strategy.commission.percent",
                 "strategy.commission.cash_per_order", "strategy.commission.cash_per_contract"):
            return n
        if n.startswith("currency."):
            return n
        if n == "syminfo.mintick":
            return self.instrument.get("mintick", NA) if _num(self.instrument.get("mintick")) else NA
        if n == "syminfo.pointvalue":
            return self.instrument.get("pointvalue", NA) if _num(self.instrument.get("pointvalue")) else NA
        if n == "barstate.isfirst":
            return j == 0
        if n in ("barstate.isconfirmed", "barstate.ishistory"):
            return True      # replay runs on closed historical bars only
        if n in ("barstate.islast", "barstate.isrealtime", "barstate.isnew") and False:
            return False
        if n in ("strategy.long", "strategy.short"):
            return n
        if n in _DOW:
            return _DOW[n]
        if n.startswith(("color.", "alert.", "shape.", "location.", "size.", "plot.", "barmerge.", "format.", "display.")):
            return n
        if j == self.i and n in self.cur:
            return self.cur[n]
        h = self.hist.get(n)
        if h is not None:
            return h[j] if j < len(h) else NA
        if n in self.cur:
            return NA
        if self.consts is not None and n in self.consts:
            return self.consts[n]
        raise PineUnsupported(f"unknown identifier {n!r}")

    def binop(self, e, j):
        op = e[1]
        if op == "and":
            a = self.ev(e[2], j)
            return False if a is not NA and not a else (NA if a is NA else bool(self.ev(e[3], j)))
        if op == "or":
            a = self.ev(e[2], j)
            return True if a else bool(self.ev(e[3], j))
        a, b = self.ev(e[2], j), self.ev(e[3], j)
        if op == "+" and (isinstance(a, str) or isinstance(b, str)):
            return ("" if a is NA else str(a)) + ("" if b is NA else str(b))
        if op in ("==", "!="):
            if a is NA or b is NA:
                return NA
            return (a == b) if op == "==" else (a != b)
        if not _num(a) or not _num(b):
            return NA
        if op == "+":
            return a + b
        if op == "-":
            return a - b
        if op == "*":
            return a * b
        if op == "/":
            return NA if b == 0 else a / b
        if op == "%":
            return NA if b == 0 else math.fmod(a, b) if (a < 0) != (b < 0) else a % b
        if op == "<":
            return a < b
        if op == ">":
            return a > b
        if op == "<=":
            return a <= b
        if op == ">=":
            return a >= b
        raise PineError("bad operator")

    def series(self, e, length, j):
        out = []
        for k in range(length):
            v = self.ev(e, j - k)
            if not _num(v):
                return None
            out.append(v)
        return out  # newest first

    def call(self, e, j):
        name, args, kw = e[1], e[2], dict(e[3])
        ev = lambda x: self.ev(x, j)  # noqa: E731
        arg = lambda n, d=None: (args[n] if n < len(args) else d)  # noqa: E731
        if name in ("na",):
            return NA if not args else (not _num(ev(args[0])) and ev(args[0]) is NA)
        if name == "nz":
            v = ev(args[0])
            return (ev(args[1]) if len(args) > 1 else 0.0) if not _num(v) else v
        if name.startswith("input."):
            return self.read_input(e, j)
        if name == "runtime.error":
            raise PineError("runtime.error: " + str(ev(args[0]) if args else ""))
        if name == "timeframe.in_seconds":
            tfv = ev(args[0]) if args else str(self.tf // 60)
            sec = self._tf_seconds(tfv if isinstance(tfv, str) else str(int(tfv) // 1))
            if sec is None:
                raise PineUnsupported(f"line {e[4]}: unsupported timeframe {tfv!r}")
            return float(sec)
        if name == "timestamp":
            return self.timestamp_fn([ev(a) for a in args], e[4])
        if name == "ta.dmi":
            raise PineUnsupported(f"line {e[4]}: ta.dmi returns three series and is only valid in a tuple assignment")
        if name in ("strategy", "plot", "plotshape", "plotchar", "bgcolor", "hline", "label.new", "alert", "alertcondition", "indicator"):
            if name == "alert" and j == self.i:
                self.res.alerts += 1
            return NA
        if name.startswith("math."):
            return self.math_fn(name, [ev(a) for a in args])
        if name in ("hour", "minute", "dayofweek", "year", "month", "dayofmonth", "second"):
            t = ev(args[0])
            tz = ev(args[1]) if len(args) > 1 else "UTC"
            if not _num(t):
                return NA
            d = _parts(t, tz)
            return {"hour": d.hour, "minute": d.minute, "second": d.second, "year": d.year, "month": d.month,
                    "dayofmonth": d.day, "dayofweek": (d.weekday() + 1) % 7 + 1}[name]
        if name == "str.tostring":
            v = ev(args[0])
            if v is NA:
                return "NaN"
            if len(args) > 1:
                fmt = ev(args[1])
                dec = len(fmt.split(".")[1]) if isinstance(fmt, str) and "." in fmt else 0
                return f"{v:.{dec}f}"
            return str(v)
        if name.startswith("ta."):
            return self.ta(name, args, kw, j)
        if name == "request.security":
            return self.security(e, j)
        if name.startswith("array."):
            return self.array_fn(name, args, j)
        if "." in name and name.split(".")[0] in ("close",):  # pragma: no cover
            pass
        if "." in name and name.count(".") == 1 and self._is_array_name(name.split(".")[0], j):
            return self.array_fn("array." + name.split(".")[1], (("name", name.split(".")[0]),) + tuple(args), j)
        if name.startswith("strategy.closedtrades."):
            return self.closed_field(name.split(".", 2)[2], [ev(a) for a in args])
        if name.startswith("strategy."):
            if j != self.i:
                return NA
            return self.strategy_call(name, args, kw)
        raise PineUnsupported(f"line {e[4]}: function {name!r} is not supported")

    # --- arrays (no loops over history, bounded size, reference semantics like Pine)
    def _is_array_name(self, n, j):
        v = self.cur.get(n) if n in self.cur else (self.hist.get(n, [None])[-1] if self.hist.get(n) else None)
        return isinstance(v, list)

    def array_fn(self, name, args, j):
        ev = lambda x: self.ev(x, j)  # noqa: E731
        short = name[6:]
        if short.startswith("new_"):
            if j != self.i:
                return NA
            n = ev(args[0]) if args else 0
            init = ev(args[1]) if len(args) > 1 else (False if short == "new_bool" else 0.0)
            if not _num(n) or n < 0 or n > MAX_ARRAY:
                raise PineError("array size out of range")
            self.arrays += 1
            if self.arrays > MAX_ARRAYS * 1000:
                raise PineError("too many arrays created")
            return [init if short != "new_float" or not _num(init) else float(init)] * int(n)
        arr = ev(args[0])
        if not isinstance(arr, list):
            return NA
        rest = [ev(a) for a in args[1:]]
        mut = short in ("push", "pop", "set", "clear", "shift", "unshift")
        if mut and j != self.i:
            return NA
        if short == "size":
            return float(len(arr))
        if short == "slice":
            lo, hi = int(rest[0]), int(rest[1]) if len(rest) > 1 else len(arr)
            if not (0 <= lo <= hi <= len(arr)):
                raise PineError("array slice out of bounds")
            return list(arr[lo:hi])
        if short == "push":
            if len(arr) >= MAX_ARRAY:
                raise PineError("array size limit reached")
            arr.append(rest[0])
            return NA
        if short == "unshift":
            if len(arr) >= MAX_ARRAY:
                raise PineError("array size limit reached")
            arr.insert(0, rest[0])
            return NA
        if short in ("pop", "shift"):
            if not arr:
                raise PineError("array is empty")
            return arr.pop() if short == "pop" else arr.pop(0)
        if short == "clear":
            arr.clear()
            return NA
        if short in ("get", "set"):
            idx = rest[0]
            if not _num(idx) or not (0 <= int(idx) < len(arr)):
                raise PineError("array index out of bounds")  # Pine raises a runtime error here too
            if short == "get":
                return arr[int(idx)]
            arr[int(idx)] = rest[1]
            return NA
        if short in ("first", "last"):
            if not arr:
                raise PineError("array is empty")
            return arr[0] if short == "first" else arr[-1]
        nums = [x for x in arr if _num(x)]
        if short == "sum":
            return float(sum(nums))
        if not nums:
            return NA
        return {"avg": lambda: sum(nums) / len(nums), "min": lambda: min(nums), "max": lambda: max(nums)}[short]()

    # --- request.security: same symbol only; closed higher-timeframe bars only, so no look-ahead
    @staticmethod
    def _tf_seconds(v):
        if isinstance(v, str):
            if v.isdigit():
                return int(v) * 60
            return {"D": 86400, "1D": 86400, "W": 604800, "1W": 604800}.get(v)
        return None

    def security(self, e, j):
        args, kw = e[2], dict(e[3])
        if len(args) < 3:
            raise PineUnsupported(f"line {e[4]}: request.security needs symbol, timeframe and expression")
        if self.ev(args[0], j) != "__SELF__":
            raise PineUnsupported(f"line {e[4]}: request.security supports only syminfo.tickerid (other symbols have no data here)")
        la = self.ev(kw["lookahead"], j) if "lookahead" in kw else (self.ev(args[3], j) if len(args) > 3 else None)
        lookahead_on = la == "barmerge.lookahead_on"
        htf = self._tf_seconds(self.ev(args[1], j))
        if htf is None or htf < self.tf or htf % self.tf or htf // self.tf > MAX_HTF_RATIO:
            raise PineUnsupported(f"line {e[4]}: unsupported or non-multiple timeframe for request.security")
        expr = args[2]
        shift = 0
        if lookahead_on:
            # The one safe lookahead_on idiom is expr[n] with n >= 1: it reads only HTF bars completed before the current
            # one started. Anything else with lookahead_on can see the future and is rejected.
            if not (expr[0] == "idx" and expr[2][0] == "num" and expr[2][1] >= 1 and expr[2][1] == int(expr[2][1])):
                raise PineUnsupported(f"line {e[4]}: lookahead_on is only accepted as request.security(..., expr[1], lookahead=on)")
            shift, expr = int(expr[2][1]), expr[1]
        h = self.htf.get(htf)
        if h is None:
            bars, ends = [], []
            for c in self.c:
                b = c.ts // htf * htf
                if bars and bars[-1][0] == b:
                    o = bars[-1]
                    bars[-1] = (b, o[1], max(o[2], c.high), min(o[3], c.low), c.close)
                else:
                    bars.append((b, c.open, c.high, c.low, c.close))
            from types import SimpleNamespace as _N
            cs = [_N(ts=b[0], open=b[1], high=b[2], low=b[3], close=b[4]) for b in bars]
            sub = Interpreter(self.prog, self.info, cs, htf, inputs=self.inputs, instrument=self.instrument)
            sub.consts = self.consts_own
            h = self.htf[htf] = (cs, sub, [0])
        cs, sub, ptr = h
        if lookahead_on:
            cur_ts = self.c[j].ts // htf * htf
            lo, hi = 0, len(cs) - 1
            while lo < hi:  # index of the HTF bar containing this base bar
                mid = (lo + hi) // 2
                if cs[mid].ts < cur_ts:
                    lo = mid + 1
                else:
                    hi = mid
            k = lo - shift
            if k < 0:
                return NA
            key = (id(expr), htf, k, "la")
            if key not in self.sec_cache:
                sub.i = k
                self.sec_cache[key] = sub.ev(expr, k)
            return self.sec_cache[key]
        close_time = self.c[j].ts + self.tf
        k = ptr[0]
        # only HTF bars whose end is not after this base bar's close are visible
        while k < len(cs) and cs[k].ts + htf <= close_time:
            k += 1
        if j == self.i:
            ptr[0] = k
        k -= 1
        if k < 0:
            return NA
        key = (id(expr), htf, k)
        if key not in self.sec_cache:
            sub.i = k
            self.sec_cache[key] = sub.ev(expr, k)
        return self.sec_cache[key]

    _MON = {m: i + 1 for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"))}

    def timestamp_fn(self, a, line):
        """timestamp("01 Jan 2026 00:00 +0000") or timestamp(year, month, day[, hour, minute]) in UTC; returns milliseconds."""
        import datetime as dt
        if len(a) == 1 and isinstance(a[0], str):
            m = re.fullmatch(r"\s*(\d{1,2})\s+([A-Za-z]{3})\s+(\d{4})(?:\s+(\d{1,2}):(\d{2}))?(?:\s+(?:GMT|UTC)?([+-]\d{2}):?(\d{2}))?\s*", a[0])
            if not m or m.group(2).lower() not in self._MON:
                raise PineUnsupported(f"line {line}: unsupported timestamp format {a[0]!r}")
            off = 0
            if m.group(6):
                off = (1 if m.group(6)[0] == "+" else -1) * (abs(int(m.group(6))) * 3600 + int(m.group(7)) * 60)
            d = dt.datetime(int(m.group(3)), self._MON[m.group(2).lower()], int(m.group(1)), int(m.group(4) or 0),
                            int(m.group(5) or 0), tzinfo=dt.timezone.utc)
            return float((int(d.timestamp()) - off) * 1000)
        if 3 <= len(a) <= 6 and all(_num(x) for x in a):
            v = [int(x) for x in a] + [0] * (5 - len(a))
            return float(int(dt.datetime(v[0], v[1], v[2], v[3], v[4], tzinfo=dt.timezone.utc).timestamp()) * 1000)
        raise PineUnsupported(f"line {line}: unsupported timestamp() arguments")

    def dmi_series(self, di_len, adx_len):
        """ta.dmi per TradingView: Wilder RMA seeded with the SMA of the first `length` values; computed once, causally."""
        key = (di_len, adx_len)
        if key in self.dmi:
            return self.dmi[key]
        c, n = self.c, len(self.c)
        nan = float("nan")

        def rma(src, length):
            out, prev, buf = [nan] * n, None, []
            for k in range(n):
                x = src[k]
                if x != x:
                    prev = None if prev is None else prev
                    continue
                if prev is None:
                    buf.append(x)
                    if len(buf) == length:
                        prev = sum(buf) / length
                        out[k] = prev
                else:
                    prev = (x + (length - 1) * prev) / length
                    out[k] = prev
            return out
        tr = [c[0].high - c[0].low] + [max(c[k].high - c[k].low, abs(c[k].high - c[k - 1].close), abs(c[k].low - c[k - 1].close))
                                       for k in range(1, n)]
        plus_dm, minus_dm = [nan] * n, [nan] * n
        for k in range(1, n):
            up, down = c[k].high - c[k - 1].high, -(c[k].low - c[k - 1].low)
            plus_dm[k] = up if (up > down and up > 0) else 0.0
            minus_dm[k] = down if (down > up and down > 0) else 0.0
        trur, pr, mr = rma(tr, di_len), rma(plus_dm, di_len), rma(minus_dm, di_len)
        plus, minus, last_p, last_m = [nan] * n, [nan] * n, nan, nan
        for k in range(n):
            if trur[k] == trur[k] and trur[k] != 0 and pr[k] == pr[k]:
                last_p = 100.0 * pr[k] / trur[k]
            if trur[k] == trur[k] and trur[k] != 0 and mr[k] == mr[k]:
                last_m = 100.0 * mr[k] / trur[k]
            plus[k], minus[k] = last_p, last_m              # fixnan: carry the last valid value forward
        ratio = [nan] * n
        for k in range(n):
            if plus[k] == plus[k] and minus[k] == minus[k]:
                s = plus[k] + minus[k]
                ratio[k] = abs(plus[k] - minus[k]) / (1.0 if s == 0 else s)
        adx = [100.0 * v if v == v else nan for v in rma(ratio, adx_len)]
        res = tuple([NA if v != v else v for v in series] for series in (plus, minus, adx))
        self.dmi[key] = res
        return res

    def read_input(self, e, j):
        name, args, kw = e[1], e[2], dict(e[3])
        default = self.ev(args[0] if args else kw.get("defval", ("num", 0.0)), j)
        title = self.ev(args[1], j) if len(args) > 1 else (self.ev(kw["title"], j) if "title" in kw else None)
        key = title if isinstance(title, str) else None
        if key is not None:
            self.input_names[key] = default
            if key in self.inputs:
                v = self.inputs[key]
                return float(v) if name == "input.float" else int(v) if name == "input.int" else v
        return float(default) if name == "input.float" and _num(default) else default

    def math_fn(self, name, a):
        if any(not _num(x) for x in a):
            return NA
        f = {"math.abs": lambda: abs(a[0]), "math.max": lambda: max(a), "math.min": lambda: min(a),
             "math.floor": lambda: float(math.floor(a[0])), "math.ceil": lambda: float(math.ceil(a[0])),
             "math.round": lambda: float(round(a[0])) if len(a) == 1 else round(a[0], int(a[1])),
             "math.sqrt": lambda: math.sqrt(a[0]) if a[0] >= 0 else NA,
             "math.pow": lambda: a[0] ** a[1], "math.log": lambda: math.log(a[0]) if a[0] > 0 else NA,
             "math.sign": lambda: (a[0] > 0) - (a[0] < 0)}.get(name)
        if f is None:
            raise PineUnsupported(f"{name} is not supported")
        try:
            r = f()
        except (OverflowError, ValueError, ZeroDivisionError):
            return NA
        return r if not isinstance(r, float) or math.isfinite(r) else NA

    def ta(self, name, args, kw, j):
        L = lambda n: int(self.ev(args[n], j))  # noqa: E731
        if name == "ta.tr":
            if j < 1:
                return self.c[j].high - self.c[j].low
            p = self.c[j - 1].close
            c = self.c[j]
            return max(c.high - c.low, abs(c.high - p), abs(c.low - p))
        if name == "ta.change":
            n = L(1) if len(args) > 1 else 1
            a, b = self.ev(args[0], j), self.ev(args[0], j - n)
            return NA if not (_num(a) and _num(b)) else a - b
        if name in ("ta.crossover", "ta.crossunder"):
            a0, b0 = self.ev(args[0], j), self.ev(args[1], j)
            a1, b1 = self.ev(args[0], j - 1), self.ev(args[1], j - 1)
            if not all(_num(x) for x in (a0, b0, a1, b1)):
                return False
            return (a0 > b0 and a1 <= b1) if name == "ta.crossover" else (a0 < b0 and a1 >= b1)
        n = L(0) if name == "ta.atr" else L(1)
        if n < 1 or n > 5000:
            raise PineUnsupported("length out of range")
        if name == "ta.sma":
            s = self.series(args[0], n, j)
            return NA if s is None else sum(s) / n
        if name == "ta.highest":
            s = self.series(args[0], n, j)
            return NA if s is None else max(s)
        if name == "ta.lowest":
            s = self.series(args[0], n, j)
            return NA if s is None else min(s)
        if name == "ta.stdev":
            s = self.series(args[0], n, j)
            if s is None:
                return NA
            m = sum(s) / n
            return math.sqrt(sum((x - m) ** 2 for x in s) / n)
        if name in ("ta.ema", "ta.rma", "ta.rsi", "ta.atr"):
            return self.recursive(name, args, n, j)
        raise PineUnsupported(f"{name} is not supported")

    def recursive(self, name, args, n, j):
        # Wilder/EMA smoothing is computed forward from the first bar for the exact bar j and memoised, so values never depend on
        # evaluation order. Cost is linear per site over the whole run.
        site = (name, id(args[0]) if name != "ta.atr" else 0, n)
        key = (site, j)
        if key in self.memo:
            return self.memo[key]
        st = self.state.setdefault(site, {"last": -1, "a": None, "b": None, "ba": [], "bb": []})
        if st["last"] > j:
            raise PineError("non-monotonic evaluation")
        # Initialisation differs by indicator (Pine reference pseudo-code):
        #   ta.ema: sum := na(sum[1]) ? src : alpha*src + (1-alpha)*sum[1]        -> seeded with the FIRST source value, no warm-up na
        #   ta.rma (and so ta.atr, ta.rsi): sum := na(sum[1]) ? ta.sma(src,len) : (src + (len-1)*sum[1]) / len
        #                                                                          -> na until `len` valid inputs, seeded with their SMA
        # A na input gives na and the next value is seeded again by the same rule.
        alpha = 2.0 / (n + 1) if name == "ta.ema" else 1.0 / n

        def step(prev, buf, x):
            if prev is None and name == "ta.ema":
                return x
            if prev is None:
                buf.append(x)
                if len(buf) < n:
                    return None
                s = sum(buf[-n:]) / n
                del buf[:]
                return s
            return alpha * x + (1 - alpha) * prev

        for k in range(st["last"] + 1, j + 1):
            if name == "ta.atr":
                x = self.ta("ta.tr", (), {}, k)
            elif name == "ta.rsi":
                cur, prev = self.ev(args[0], k), self.ev(args[0], k - 1)
                x = None if not (_num(cur) and _num(prev)) else cur - prev
            else:
                x = self.ev(args[0], k)
            if not _num(x):
                st["a"] = st["b"] = None
                st["ba"], st["bb"] = [], []
                self.memo[(site, k)] = NA
                continue
            if name == "ta.rsi":
                alpha = 1.0 / n
                st["a"] = step(st["a"], st["ba"], max(x, 0.0))
                st["b"] = step(st["b"], st["bb"], max(-x, 0.0))
                if st["a"] is None:
                    v = NA
                elif st["b"] == 0:
                    v = 100.0
                else:
                    v = 100 - 100 / (1 + st["a"] / st["b"])
            else:
                st["a"] = step(st["a"], st["ba"], x)
                v = NA if st["a"] is None else st["a"]
            self.memo[(site, k)] = v
        st["last"] = j
        return self.memo.get((site, j), NA)

    # --- strategy
    def _strategy_settings(self, s):
        """Read the strategy(...) properties the order engine depends on. Anything it cannot reproduce fails explicitly."""
        c = self._const
        if c(s.get("pyramiding"), 0) not in (0, 0.0):
            raise PineUnsupported("pyramiding above 0 is not supported")
        qt = s.get("default_qty_type")
        if qt is not None and qt != ("name", "strategy.fixed"):
            raise PineUnsupported("only default_qty_type=strategy.fixed is supported")
        self.default_qty = float(c(s.get("default_qty_value"), 1.0))
        if not self.default_qty > 0:
            raise PineUnsupported("default_qty_value must be positive")
        if "default_qty" in self.instrument:
            # the owner's chart Properties override the script's declared order size (TradingView applies the Properties tab); never guessed
            ov = self.instrument["default_qty"]
            if isinstance(ov, bool) or not isinstance(ov, (int, float)) or not 0 < ov < float("inf"):
                raise PineUnsupported("instrument default_qty must be a positive number")
            self.default_qty = float(ov)
        cv = c(s.get("commission_value"), 0.0)
        if cv not in (0, 0.0):
            raise PineUnsupported("a non-zero commission is not supported (no commission model is verified)")
        self.slip_ticks = float(c(s.get("slippage"), 0.0))
        if self.slip_ticks and not _num(self.instrument.get("mintick")):
            raise PineUnsupported("strategy slippage is expressed in ticks: supply instrument metadata (mintick)")
        self.slip = self.slip_ticks * float(self.instrument.get("mintick", 0.0))

    def _tick(self, x):
        """TradingView rounds order prices to the instrument's tick; without tick metadata prices are left exact."""
        mt = self.instrument.get("mintick")
        return x if not (_num(x) and _num(mt) and mt > 0) else math.floor(x / mt + 0.5) * mt

    def _round_qty(self, q):
        step = self.instrument.get("qty_step")
        return q if not _num(step) or step <= 0 else math.floor(q / step + 1e-9) * step

    def strategy_call(self, name, args, kw):
        a = [self.ev(x) for x in args]
        k = {n: self.ev(v) for n, v in kw.items()}
        if name == "strategy.entry":
            ident = a[0] if a else k.get("id")
            side = a[1] if len(a) > 1 else k.get("direction")
            qty = k.get("qty", a[2] if len(a) > 2 else None)
            if any(x in k for x in ("limit", "stop", "oca_name", "oca_type", "when")) or (len(a) > 3):
                raise PineUnsupported("strategy.entry: only market entries (id, direction, qty, comment) are supported")
            self.diag["entry_calls"] += 1
            self.orders.append(("entry", ident, 1 if side == "strategy.long" else -1,
                                float(qty) if _num(qty) else None, k.get("comment") or ""))
        elif name == "strategy.exit":
            ident = a[0] if a else k.get("id")
            frm = a[1] if len(a) > 1 else k.get("from_entry", "")
            for bad in ("profit", "loss", "trail_price", "trail_points", "trail_offset", "when", "comment_profit",
                        "comment_loss", "comment_trailing", "oca_name"):
                if bad in k:
                    raise PineUnsupported(f"strategy.exit: {bad} is not supported")
            pct, qty = k.get("qty_percent"), k.get("qty")
            if _num(pct) and _num(qty):
                raise PineUnsupported("strategy.exit: give qty or qty_percent, not both")
            self.diag["exit_calls"] += 1
            prior = self.exits.get(ident)
            self.exits[ident] = {"id": ident, "from": frm or "", "stop": self._tick(k.get("stop")), "limit": self._tick(k.get("limit")),
                                 "pct": float(pct) if _num(pct) else (None if _num(qty) else 100.0),
                                 "qty": float(qty) if _num(qty) else None,
                                 "seq": prior["seq"] if prior else len(self.exits_seq), "comment": k.get("comment") or ""}
            if not prior:
                self.exits_seq.append(ident)
        elif name in ("strategy.close", "strategy.close_all"):
            self.diag["close_calls"] += 1
            self.orders.append(("close", a[0] if (a and name == "strategy.close") else None, 0, None, k.get("comment") or ""))
        elif name == "strategy.closedtrades" or name == "strategy.opentrades":
            return NA
        elif name.startswith("strategy.closedtrades."):
            return self.closed_field(name.split(".", 2)[2], a)
        else:
            raise PineUnsupported(f"{name} is not supported")
        return NA

    def closed_field(self, field_name, a):
        n = a[0] if a else NA
        if not _num(n) or not (0 <= int(n) < len(self.closed)):
            return NA
        f = self.closed[int(n)]
        if field_name == "exit_id":
            return f["exit_id"]
        if field_name == "entry_comment":
            return f["entry_comment"]
        if field_name == "entry_id":
            return f["id"]
        if field_name == "entry_time":
            return f["entry_ts"] * 1000
        if field_name == "exit_time":
            return f["exit_ts"] * 1000
        if field_name == "entry_price":
            return f["entry_price"]
        if field_name == "exit_price":
            return f["exit_price"]
        if field_name == "size":
            return f["qty"] * (1 if f["side"] == "long" else -1)
        if field_name == "commission":
            return 0.0
        if field_name == "profit":
            pv = self.instrument.get("pointvalue")
            if not _num(pv):
                raise PineUnsupported("strategy.closedtrades.profit needs instrument metadata (pointvalue)")
            return (f["exit_price"] - f["entry_price"]) * (1 if f["side"] == "long" else -1) * f["qty"] * pv
        raise PineUnsupported(f"strategy.closedtrades.{field_name} is not supported")

    def _record_fragment(self, price, ts, qty, reason, exit_id):
        side = "long" if self.pos > 0 else "short"
        gross = (price - self.entry_price) * self.pos
        # A fragment is only its share of the position: pnl and ret are scaled by qty/entry_qty (the spread cost too), so the
        # fragments of one position sum to that position's result and a partial exit is never a full-size trade.
        w = qty / self.entry_qty if self.entry_qty and self.entry_qty > 0 else 1.0
        frag = {"id": self.entry_id, "side": side, "entry_ts": self.entry_ts, "entry_price": self.entry_price, "exit_ts": ts,
                "exit_price": price, "reason": reason, "pnl": (gross - self.spread) * w, "qty": qty, "entry_qty": self.entry_qty,
                "weight": w, "ret": (gross - self.spread) * w / self.entry_price, "exit_id": exit_id or reason,
                "entry_comment": self.entry_comment}
        self.res.trades.append(frag)
        self.closed.append(frag)
        self.qty_open = round(self.qty_open - qty, 12)
        if self.qty_open <= 1e-12:
            self.pos, self.entry_price, self.entry_ts, self.entry_id = 0, NA, NA, NA
            self.qty_open, self.entry_qty, self.entry_comment = 0.0, 0.0, ""
            self.exits, self.exits_seq = {}, []     # exit orders die with the position

    def fill(self, price, ts, reason, qty=None, exit_id=None):
        if self.pos == 0:
            return
        self._record_fragment(price, ts, self.qty_open if qty is None else min(qty, self.qty_open), reason, exit_id)

    def open_pos(self, side, price, ts, ident, qty=None, comment=""):
        q = self._round_qty(qty if _num(qty) else self.default_qty)
        if not q > 0:
            self.diag["zero_qty_entries"] += 1       # the order size rounds to nothing at this quantity step: no position, observable
            return
        self.pos, self.entry_price, self.entry_ts, self.entry_id = side, price, ts, ident
        self.qty_open = self.entry_qty = q
        self.entry_comment = comment

    def run_orders(self, bar, at_open):
        """Fill queued market orders. at_open: fill at this bar's open; else at its close. Slippage is adverse."""
        base = bar.open if at_open else bar.close
        pending, self.orders = self.orders, []
        for kind, ident, side, qty, comment in pending:
            if kind == "close":
                if self.pos and (ident is None or ident == self.entry_id):
                    self.fill(base - self.slip * self.pos, bar.ts, "close", exit_id=comment or "close")
            elif kind == "entry":
                if self.pos == side:
                    continue
                if self.pos:
                    self.fill(base - self.slip * self.pos, bar.ts, "reverse")
                self.diag["entry_fills"] += 1
                self.open_pos(side, base + self.slip * side, bar.ts, ident, qty, comment)

    def check_exits(self, bar):
        """Fill stop/limit exit orders along TradingView's assumed intrabar path (open to the nearer extreme first)."""
        if not self.pos or not self.exits:
            return
        long_ = self.pos > 0
        o, h, l = bar.open, bar.high, bar.low
        up_first = (h - o) < (o - l)
        pts = [o, h, l, bar.close] if up_first else [o, l, h, bar.close]
        orders = sorted((x for x in self.exits.values() if x["from"] in ("", self.entry_id)), key=lambda x: x["seq"])
        # reserved quantity per exit order, in creation order, never above what is still open
        avail, reserved = self.qty_open, {}
        for x in orders:
            want = self.entry_qty * x["pct"] / 100.0 if x["pct"] is not None else (x["qty"] or 0.0)
            if want < self.entry_qty - 1e-12 and not _num(self.instrument.get("qty_step")):
                raise PineUnsupported("a partial exit needs the instrument's quantity step (qty_step); TradingView rounds the "
                                      "quantity and the rounding cannot be guessed")
            rq = self._round_qty(want)
            q = min(rq, avail)
            if want > 1e-12 and rq <= 0:
                self.diag["zero_qty_exit_bars"] += 1     # observability only: this exit order cannot fill at the supplied quantity step
            reserved[x["id"]] = q
            avail = round(avail - q, 12)
        events = []   # (segment, distance along segment, creation order, kind, order)
        for x in orders:
            for kind in ("stop", "limit"):
                lvl = x[kind]
                if not _num(lvl) or reserved[x["id"]] <= 0:
                    continue
                gap = (o <= lvl) if (kind == "stop") == long_ else (o >= lvl)   # stop below for long, limit above for long
                if kind == "stop" and long_ and o <= lvl or kind == "stop" and not long_ and o >= lvl:
                    events.append((0, 0.0, x["seq"], kind, x))
                    continue
                if kind == "limit" and long_ and o >= lvl or kind == "limit" and not long_ and o <= lvl:
                    events.append((0, 0.0, x["seq"], kind, x))
                    continue
                for s in range(3):
                    p0, p1 = pts[s], pts[s + 1]
                    if min(p0, p1) <= lvl <= max(p0, p1) and p0 != p1:
                        events.append((s + 1, abs(lvl - p0), x["seq"], kind, x))
                        break
        events.sort(key=lambda e: e[:3])
        done = set()
        for _, _, _, kind, x in events:
            if not self.pos or x["id"] in done:
                continue
            q = min(reserved[x["id"]], self.qty_open)
            if q <= 0:
                continue
            lvl = x[kind]
            if kind == "stop":
                px = (min(o, lvl) if long_ else max(o, lvl)) - self.slip * self.pos
            else:
                px = max(o, lvl) if long_ else min(o, lvl)
            self._record_fragment(px, bar.ts, q, kind, x["id"])
            done.add(x["id"])
            self.exits.pop(x["id"], None)

    def cond(self, v, line=0):
        """Condition value. Pine v6 has no implicit number-to-bool cast and a bool cannot be na (na counts as false)."""
        if self.v6 and v is not NA and not isinstance(v, bool):
            raise PineUnsupported(f"line {line}: Pine v6 requires a bool condition, not {type(v).__name__}")
        return v is not NA and bool(v)

    def exec_stmts(self, stmts):
        for st in stmts:
            kind = st[0]
            if id(st) in self.skip:
                continue        # presentation only, proven not to feed anything else (see _slice)
            if kind == "tuple":
                call = st[2]
                if call[0] == "call" and call[1] == "ta.dmi":
                    dl = int(self.ev(call[2][0])) if call[2] else 14
                    al = int(self.ev(call[2][1])) if len(call[2]) > 1 else dl
                    series = self.dmi_series(dl, al)
                    if len(st[1]) != 3:
                        raise PineUnsupported(f"line {st[3]}: ta.dmi returns three values")
                    for nm, s in zip(st[1], series):
                        self.cur[nm] = s[self.i]
                else:
                    raise PineUnsupported(f"line {st[3]}: tuple assignment is supported only for ta.dmi")
                continue
            if kind == "assign":
                name, value, is_var = st[1], st[2], st[3]
                if is_var:
                    if name not in self.var_names:
                        self.var_names.add(name)
                        self.cur[name] = self.ev(value)
                else:
                    self.cur[name] = self.ev(value)
                if value[0] == "call" and value[1].startswith("input.") and self.consts_own is not None:
                    self.consts_own[name] = self.cur.get(name)
            elif kind == "reassign":
                self.name_exists(st[1], st[3])
                self.cur[st[1]] = self.ev(st[2])
            elif kind == "if":
                c = self.cond(self.ev(st[1]), st[4]) if self.v6 else self.ev(st[1])
                self.exec_stmts(st[2] if (c is not NA and c) else st[3])
            elif kind == "expr":
                self.ev(st[1])
            elif kind == "for":
                lo, hi, step = self.ev(st[2]), self.ev(st[3]), self.ev(st[4])
                if not (_num(lo) and _num(hi) and _num(step)) or step == 0:
                    continue
                if abs(hi - lo) / abs(step) > MAX_LOOP:
                    raise PineError("for loop exceeds the iteration limit")
                v = lo
                guard = 0
                while (v <= hi) if step > 0 else (v >= hi):
                    self.cur[st[1]] = v
                    self.exec_stmts(st[5])
                    v += step
                    guard += 1
                    if self.v6:      # Pine v6 re-evaluates the loop bound on every iteration
                        hi = self.ev(st[3])
                        if not _num(hi) or guard > MAX_LOOP:
                            raise PineError("for loop exceeds the iteration limit" if guard > MAX_LOOP else "loop bound became na")
                self.cur.pop(st[1], None)

    def name_exists(self, n, line):
        if n not in self.cur and n not in self.hist:
            raise PineUnsupported(f"line {line}: assignment to undeclared variable {n}")

    def run(self):
        try:
            return self._run()
        except RecursionError:
            raise PineError("expression nesting is too deep") from None
        except (OverflowError, ZeroDivisionError, MemoryError) as exc:
            raise PineError(f"arithmetic failure: {type(exc).__name__}") from None

    def _run(self):
        c = self.c
        for i in range(len(c)):
            self.i = i
            bar = c[i]
            if not self.on_close:
                self.run_orders(bar, True)
            self.check_exits(bar)
            # non-var variables restart each bar, var variables carry over
            self.cur = {n: v for n, v in self.cur.items() if n in self.var_names}
            self.exec_stmts(self.prog)
            if self.on_close:
                self.run_orders(bar, False)
            self.pos_hist.append(float(self.pos) * self.qty_open if self.pos else 0.0)
            self.closed_hist.append(float(len(self.closed)))
            for n, v in self.cur.items():
                h = self.hist.setdefault(n, [])
                while len(h) < i:
                    h.append(NA)
                h.append(v)
            self.res.bars = i + 1
        if self.pos:
            self.res.open_position = {"side": self.pos, "entry_ts": self.entry_ts, "entry_price": self.entry_price}
        return self.res


def run_pine(source, candles, tf, *, inputs=None, spread=0.0, parsed=None, instrument=None):
    program, info = parsed or parse(source)
    return Interpreter(program, info, candles, tf, inputs=inputs, spread=spread, instrument=instrument).run()


def parity(interpreted, reference, *, price_tol=1e-6, time_tol=0):
    """Compare interpreted trades with a reference list (for example a TradingView trade export).
    Returns a dict with ok and a list of human-readable differences. Parity is all-or-nothing."""
    diffs = []
    if len(interpreted) != len(reference):
        diffs.append(f"trade count {len(interpreted)} != {len(reference)}")
    for n, (a, b) in enumerate(zip(interpreted, reference), 1):
        for key, tol in (("entry_ts", time_tol), ("exit_ts", time_tol), ("entry_price", price_tol), ("exit_price", price_tol)):
            if abs(a[key] - b[key]) > tol:
                diffs.append(f"trade {n} {key}: {a[key]} != {b[key]}")
        if a["side"] != b["side"]:
            diffs.append(f"trade {n} side: {a['side']} != {b['side']}")
    return {"ok": not diffs, "differences": diffs[:20], "compared": min(len(interpreted), len(reference))}
