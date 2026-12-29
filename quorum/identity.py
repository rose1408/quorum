"""Semantic identity of an uploaded Pine strategy, used only to stop the same hypothesis from being registered again under a new artifact identity
(which would give it a fresh holdout lineage and hide its rejection history). Comments, blank lines, spacing, line numbers and user-chosen variable names do
not change the fingerprint. Anything that changes behaviour (numbers, operators, calls, order of statements, market, provider, timeframe) does.
Limits (documented, not hidden): algebraically equivalent rewrites and reordered independent statements are NOT detected. This is a floor, not proof of novelty."""
from __future__ import annotations

import hashlib
import json

from .pine import parse


def _targets(stmts, out):
    for st in stmts:
        if not isinstance(st, tuple) or not st:
            continue
        k = st[0]
        if k in ("assign", "reassign", "for") and isinstance(st[1], str):
            out.setdefault(st[1], None)
        elif k == "tuple":
            for n in st[1]:
                out.setdefault(n, None)
        for part in st:
            if isinstance(part, list):
                _targets(part, out)


def _canon(n, names):
    if isinstance(n, tuple):
        items = list(n)
        if len(items) > 1 and type(items[-1]) is int:          # trailing source line number
            items = items[:-1]
        if items and items[0] in ("assign", "reassign", "for") and len(items) > 1 and items[1] in names:
            items[1] = names[items[1]]
        elif items and items[0] == "tuple" and len(items) > 1:
            items[1] = tuple(names.get(x, x) for x in items[1])
        elif items and items[0] == "name" and len(items) > 1 and items[1] in names:
            items[1] = names[items[1]]
        return tuple(_canon(i, names) for i in items)
    if isinstance(n, list):
        return [_canon(i, names) for i in n]
    return n


FP_VERSION = "sfp-1"
# Series the language itself defines. A user variable that reuses one of these names is NOT renamed, so a builtin use and a user binding can never be merged.
_BUILTIN_SERIES = frozenset("open high low close volume time bar_index hl2 hlc3 ohlc4 hlcc4 na tr".split())


def _jsonable(x):
    return json.loads(json.dumps(x, sort_keys=True, default=repr))


def semantic_fingerprint(source: str, symbol: str, provider: str, timeframe: int, settings: dict | None = None) -> str:
    """sha256 over (normalized program, market, provider, timeframe, settings). `settings` carries execution assumptions, risk settings and parameters
    supplied outside the script; any difference changes the fingerprint. Raises PineError for unsupported constructs (callers fall back to exact identity)."""
    stmts = parse(source)[0]
    order = {}
    _targets(stmts, order)
    names = {n: f"v{i}" for i, n in enumerate(k for k in order if k not in _BUILTIN_SERIES and "." not in k)}
    body = _canon(stmts, names)
    blob = json.dumps({"v": FP_VERSION, "p": body, "m": [symbol, provider, int(timeframe)], "s": _jsonable(settings or {})}, sort_keys=True, default=repr, separators=(",", ":"))
    return hashlib.sha256(blob.encode()).hexdigest()
