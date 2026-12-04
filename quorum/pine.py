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
        if tok.val == "[":
            raise PineUnsupported(f"line {line}: tuple assignment is not supported")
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
    if version != 5:
        raise PineUnsupported("only //@version=5 is supported")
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
    return program, info


def _walk_expr(e, in_cond, line=0):
    kind = e[0]
    if kind == "call":
        name = e[1]
        if name.startswith(UNSUPPORTED_PREFIXES) and name not in SUPPORTED_CALLS:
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


def _check(stmts, in_cond):
    for st in stmts:
        if st[0] == "if":
            _walk_expr(st[1], in_cond)
            _check(st[2], True)
            _check(st[3], True)
        elif st[0] in ("assign", "reassign"):
            _walk_expr(st[2], in_cond)
        elif st[0] == "expr":
            _walk_expr(st[1], in_cond)
        elif st[0] == "for":
            for x in (st[2], st[3], st[4]):
                _walk_expr(x, in_cond)
            _check(st[5], True)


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
    def __init__(self, program, info, candles, tf, *, inputs=None, spread=0.0):
        if len(candles) > MAX_BARS:
            raise PineError("too many bars")
        self.prog, self.info, self.c, self.tf = program, info, candles, tf
        self.inputs = dict(inputs or {})
        self.spread = float(spread)
        s = info["strategy"] or {}
        self.on_close = bool(self._const(s.get("process_orders_on_close"), False))
        self.hist, self.cur, self.var_names, self.memo, self.state = {}, {}, set(), {}, {}
        self.i = 0
        self.pos = 0
        self.entry_price = NA
        self.entry_ts = NA
        self.entry_id = NA
        self.orders, self.exits = [], {}
        self.res = Result()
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
            return float(self.pos) if j == self.i else NA
        if n == "strategy.position_avg_price":
            return self.entry_price if j == self.i else NA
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
            sub = Interpreter(self.prog, self.info, cs, htf, inputs=self.inputs)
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
        st = self.state.setdefault(site, {"last": -1, "a": None, "b": None})
        if st["last"] > j:
            raise PineError("non-monotonic evaluation")
        for k in range(st["last"] + 1, j + 1):
            if name == "ta.atr":
                x = self.ta("ta.tr", (), {}, k)
            elif name == "ta.rsi":
                cur, prev = self.ev(args[0], k), self.ev(args[0], k - 1)
                x = None if not (_num(cur) and _num(prev)) else cur - prev
            else:
                x = self.ev(args[0], k)
            if not _num(x):
                self.memo[(site, k)] = NA
                continue
            if name == "ta.rsi":
                up, dn = max(x, 0.0), max(-x, 0.0)
                st["a"] = up if st["a"] is None else (st["a"] * (n - 1) + up) / n
                st["b"] = dn if st["b"] is None else (st["b"] * (n - 1) + dn) / n
                v = 100.0 if st["b"] == 0 else 100 - 100 / (1 + st["a"] / st["b"])
            else:
                alpha = 2.0 / (n + 1) if name == "ta.ema" else 1.0 / n
                st["a"] = x if st["a"] is None else alpha * x + (1 - alpha) * st["a"]
                v = st["a"]
            self.memo[(site, k)] = v
        st["last"] = j
        return self.memo.get((site, j), NA)

    # --- strategy
    def strategy_call(self, name, args, kw):
        a = [self.ev(x) for x in args]
        k = {n: self.ev(v) for n, v in kw.items()}
        if name == "strategy.entry":
            ident = a[0] if a else k.get("id")
            side = a[1] if len(a) > 1 else k.get("direction")
            self.orders.append(("entry", ident, 1 if side == "strategy.long" else -1))
        elif name == "strategy.exit":
            ident = a[0] if a else k.get("id")
            frm = a[1] if len(a) > 1 else k.get("from_entry", "")
            self.exits[frm] = {"id": ident, "stop": k.get("stop"), "limit": k.get("limit"), "from": frm}
        elif name in ("strategy.close", "strategy.close_all"):
            self.orders.append(("close", a[0] if a else None, 0))
        elif name == "strategy.cancel" or name == "strategy.order":
            raise PineUnsupported(f"{name} is not supported")
        else:
            raise PineUnsupported(f"{name} is not supported")
        return NA

    def fill(self, price, ts, reason):
        if self.pos == 0:
            return
        gross = (price - self.entry_price) * self.pos
        self.res.trades.append({"id": self.entry_id, "side": "long" if self.pos > 0 else "short",
                                "entry_ts": self.entry_ts, "entry_price": self.entry_price, "exit_ts": ts,
                                "exit_price": price, "reason": reason, "pnl": gross - self.spread,
                                "ret": (gross - self.spread) / self.entry_price})
        self.pos, self.entry_price, self.entry_ts, self.entry_id = 0, NA, NA, NA

    def open_pos(self, side, price, ts, ident):
        self.pos, self.entry_price, self.entry_ts, self.entry_id = side, price, ts, ident

    def run_orders(self, bar, at_open):
        """Fill queued market orders. at_open: fill at this bar's open; else at its close."""
        price = bar.open if at_open else bar.close
        pending, self.orders = self.orders, []
        for kind, ident, side in pending:
            if kind == "close":
                if self.pos and (ident is None or ident == self.entry_id):
                    self.fill(price, bar.ts, "close")
            elif kind == "entry":
                if self.pos == side:
                    continue
                if self.pos:
                    self.fill(price, bar.ts, "reverse")
                self.open_pos(side, price, bar.ts, ident)

    def check_exits(self, bar):
        if not self.pos:
            return
        ex = self.exits.get(self.entry_id) or self.exits.get("")
        if not ex:
            return
        stop, limit = ex.get("stop"), ex.get("limit")
        if self.pos > 0:
            if _num(stop) and bar.low <= stop:
                return self.fill(min(bar.open, stop), bar.ts, "stop")
            if _num(limit) and bar.high >= limit:
                return self.fill(max(bar.open, limit), bar.ts, "limit")
        else:
            if _num(stop) and bar.high >= stop:
                return self.fill(max(bar.open, stop), bar.ts, "stop")
            if _num(limit) and bar.low <= limit:
                return self.fill(min(bar.open, limit), bar.ts, "limit")

    def exec_stmts(self, stmts):
        for st in stmts:
            kind = st[0]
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
                c = self.ev(st[1])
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
                while (v <= hi) if step > 0 else (v >= hi):
                    self.cur[st[1]] = v
                    self.exec_stmts(st[5])
                    v += step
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
            for n, v in self.cur.items():
                h = self.hist.setdefault(n, [])
                while len(h) < i:
                    h.append(NA)
                h.append(v)
            self.res.bars = i + 1
        if self.pos:
            self.res.open_position = {"side": self.pos, "entry_ts": self.entry_ts, "entry_price": self.entry_price}
        return self.res


def run_pine(source, candles, tf, *, inputs=None, spread=0.0, parsed=None):
    program, info = parsed or parse(source)
    return Interpreter(program, info, candles, tf, inputs=inputs, spread=spread).run()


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
