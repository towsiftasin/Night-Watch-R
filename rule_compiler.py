"""Phase 4 - deterministic English -> compiled-rule compiler (no AI, no API).

Pipeline for ONE rule text (Rule Language PDF 1.7):
  1. protect_strings   "double quoted" values become one private character
  2. extract_outcome   decision / reason / freeze / stop words are cut out
  3. prepare           spoken filler and noun pairs ("transfers or MFS
                       cash-outs") are normalised
  4. lex               tokens: connectives, group words, punctuation, words
  5. Parser            recursive descent over the grouping words
                       (both/either/all of these/any one of these/N things/
                       it is not the case that) -> condition tree
  6. parse_leaf        one clause -> {"fact","op","value"} using lexicon.py
                       (enum words, yes/no phrases) and subject_resolver.py
                       (what is measured -> keyword)

Nothing is guessed: a clause without a recognisable comparator, a mixed
"A and B or C", a missing outcome or a missing stop sentence raises
CompileError (the caller answers 422 COMPILATION_FAILED). A clause whose
SUBJECT is not in the keyword table compiles to a fact the table does not
define, which the engine reads as missing (PDF 1.4 and 1.6 item 5).
"""

from __future__ import annotations

import re
from typing import Any, Optional

import lexicon as L
import subject_resolver
from lexicon import CompileError

PLACEHOLDER_BASE = 0xE000          # "double quoted" strings live in here
OUTCOME_MARK = "\x03"


# ------------------------------------------------------------ 1. strings
def protect_strings(text: str) -> tuple[str, list[str]]:
    """Replace every "quoted string" by one private character; keep the
    quoted text exactly (case, spacing, Bangla)."""
    strings: list[str] = []
    out: list[str] = []
    i = 0
    while i < len(text):
        ch = text[i]
        if ch in '"\u201c':
            closers = '"\u201d' if ch == "\u201c" else '"'
            j = i + 1
            while j < len(text) and text[j] not in closers:
                j += 1
            if j >= len(text):
                raise CompileError("unterminated double quote")
            strings.append(text[i + 1:j])
            out.append(chr(PLACEHOLDER_BASE + len(strings) - 1))
            i = j + 1
        else:
            out.append(ch)
            i += 1
    rest = "".join(out).replace("\u2019", "'").replace("\u2018", "'")
    return re.sub(r"\s+", " ", rest).strip(), strings


def _is_placeholder(tok: str) -> bool:
    return len(tok) == 1 and PLACEHOLDER_BASE <= ord(tok) < PLACEHOLDER_BASE + 0x1000


def literal(tok: str, strings: list[str]) -> tuple[bool, Any]:
    """(is_literal, value) for a placeholder, integer, true, false or null."""
    if _is_placeholder(tok):
        return True, strings[ord(tok) - PLACEHOLDER_BASE]
    if re.fullmatch(r"-?\d+", tok):
        return True, int(tok)
    low = tok.lower()
    if low in ("true", "false"):
        return True, low == "true"
    if low == "null":
        return True, None
    return False, None


# ------------------------------------------------------------ 2. outcome
def _unique(matches: list, what: str):
    if len(matches) != 1:
        raise CompileError(f"expected exactly one {what}, found {len(matches)}")
    return matches[0]


def extract_outcome(text: str) -> tuple[dict, str]:
    """Cut the outcome words out of the text. Returns (outcome, rest) where
    rest still holds the condition, with the cut places marked."""
    decisions = [(m.start(), m.end(), v) for rx, v in L.DECISIONS
                 for m in rx.finditer(text)]
    reasons = [(m.start(), m.end(), v) for rx, v in L.REASONS
               for m in rx.finditer(text)]
    freezes = [(m.start(), m.end(), True) for m in L.FREEZE.finditer(text)]
    stops = [(m.start(), m.end(), v) for rx, v in L.STOPS for m in rx.finditer(text)]

    decision = _unique(decisions, "decision (approve it / hold it / decline it)")
    reason = _unique(reasons, "reason (as an account takeover ... with no fraud reason)")
    stop = _unique(stops, "stop sentence (don't check any further rules / keep checking the rest)")
    if len(freezes) > 1:
        raise CompileError("'freeze the account' said more than once")

    spans = sorted([decision, reason, stop] + freezes)
    for (a, b) in zip(spans, spans[1:]):
        if a[1] > b[0]:
            raise CompileError("outcome phrases overlap")
    rest = text
    for start, end, _ in reversed(spans):
        rest = rest[:start] + OUTCOME_MARK + rest[end:]
    outcome = {"decision": decision[2], "reason": reason[2],
               "freeze": bool(freezes), "stop": stop[2]}
    return outcome, rest


_GLUE_LEAD = re.compile(r"^(?:[\s,;.:]+|(?:and|then|when|whenever|if)\b)+", re.I)
_GLUE_TAIL = re.compile(r"(?:[\s,;.:]+|\b(?:and|then|when|if)\b)+$", re.I)


def strip_glue(chunk: str) -> str:
    prev = None
    while prev != chunk:
        prev = chunk
        chunk = _GLUE_LEAD.sub("", chunk)
        chunk = _GLUE_TAIL.sub("", chunk)
    return chunk


def condition_text(rest: str) -> str:
    chunks = [strip_glue(c) for c in rest.split(OUTCOME_MARK)]
    chunks = [c for c in chunks if c]
    if len(chunks) != 1:
        raise CompileError(f"expected one condition, found {len(chunks)} pieces")
    return chunks[0]


# ------------------------------------------------------------ 3. prepare
_COMMA_BEFORE_FLAG = re.compile(
    r",\s*(?=(?:including|counting|excluding|not counting|without counting) this\b)",
    re.I)


def prepare(text: str) -> str:
    text = L.FILLERS.sub(" ", text)
    text = _COMMA_BEFORE_FLAG.sub(" ", text)
    text = L.NOUN_PAIRS.sub(lambda m: re.sub(r"\s+", L.GLUE_CHAR, m.group(0)), text)
    text = re.sub(r"\bmissing or null\b",
                  lambda m: re.sub(r"\s+", L.GLUE_CHAR, m.group(0)), text, flags=re.I)
    return re.sub(r"\s+", " ", text).strip()


# ---------------------------------------------------------------- 4. lexer
_TOKEN = re.compile(
    r"(?P<LISTEMPTY>(?:is|are) (?:one|none) of an empty list of values,? which is"
    r" (?:never|always) true|contains any of an empty list of values,? which is"
    r" never true)"
    r"|(?P<LISTINTRO>(?:is|are) (?:one|none) of(?: these)?:?"
    r"|contains any of these, ignoring case:?)"
    r"|(?P<EMPTYGROUP>(?:all|any)(?: one)? of an empty list of conditions"
    r"(?: are met)?,? which is (?:always|never) true)"
    r"|(?P<NOTCASE>it(?: is|'s) not the case that)"
    r"|(?P<NTHINGS>(?:two|three|four|five|six|seven|eight|nine|ten|\d+) things"
    r"(?: come together)?)"
    r"|(?P<ALLOF>all of these:?)"
    r"|(?P<ANYONE>any one of these:?)"
    r"|(?P<BOTH>both)\b|(?P<EITHER>either)\b"
    r"|(?P<ORLESS>or (?:more|less)\b)"
    r"|(?P<PAREN>\([^()]*\))"
    r"|(?P<COLON>:)|(?P<COMMA>,)|(?P<SEMI>;)"
    r"|(?P<AND>and)\b|(?P<OR>or)\b"
    r"|(?P<WORD>[^\s,;:()]+)",
    re.I)

Token = tuple[str, str]


def lex(text: str) -> list[Token]:
    tokens: list[Token] = []
    pos = 0
    while pos < len(text):
        if text[pos].isspace():
            pos += 1
            continue
        m = _TOKEN.match(text, pos)
        if not m:
            raise CompileError(f"cannot read the text at: {text[pos:pos + 30]!r}")
        tokens.append((m.lastgroup, m.group(0)))
        pos = m.end()
    return tokens


# ---------------------------------------------------------------- 5. parser
_LEAF_KINDS = ("WORD", "PAREN", "ORLESS", "LISTINTRO", "LISTEMPTY")
_UNIT_STARTS = _LEAF_KINDS[:3] + ("NOTCASE", "EMPTYGROUP", "NTHINGS", "ALLOF",
                                  "ANYONE", "BOTH", "EITHER")


class Parser:
    def __init__(self, tokens: list[Token], strings: list[str]):
        self.t = tokens
        self.i = 0
        self.strings = strings

    def kind(self) -> Optional[str]:
        return self.t[self.i][0] if self.i < len(self.t) else None

    def take(self, *kinds: str) -> Token:
        if self.kind() not in kinds:
            got = self.t[self.i][1] if self.i < len(self.t) else "the end of the text"
            raise CompileError(f"expected {' or '.join(kinds)} but found {got!r}")
        self.i += 1
        return self.t[self.i - 1]

    def parse(self) -> dict:
        node = self.sequence(None)
        if self.i != len(self.t):
            raise CompileError(f"unexpected {self.t[self.i][1]!r}")
        return node

    # sequence of units joined by commas / and / or
    def items(self, default: Optional[str]) -> tuple[list[dict], Optional[str]]:
        nodes = [self.unit()]
        kinds: set[str] = set()
        while True:
            save = self.i
            sep = self.separator()
            if sep is None or self.kind() not in _UNIT_STARTS:
                self.i = save
                break
            kinds.add(sep)
            nodes.append(self.unit())
        explicit = kinds - {"plain"}
        if len(explicit) > 1:
            raise CompileError("ambiguous: 'and' and 'or' mixed without grouping words")
        if len(nodes) == 1:
            return nodes, None
        if explicit:
            kind = explicit.pop()
            if default and kind != default:
                raise CompileError(f"'{kind}' inside a group that means '{default}'")
            return nodes, kind
        if default:
            return nodes, default
        raise CompileError("a list without 'and' or 'or' has no meaning here")

    def sequence(self, default: Optional[str]) -> dict:
        nodes, kind = self.items(default)
        if len(nodes) == 1:
            return nodes[0]
        return {"all": nodes} if kind == "and" else {"any": nodes}

    def separator(self) -> Optional[str]:
        plain = False
        while self.kind() in ("COMMA", "SEMI"):
            self.i += 1
            plain = True
        if self.kind() == "AND":
            self.i += 1
            return "and"
        if self.kind() == "OR":
            self.i += 1
            return "or"
        return "plain" if plain else None

    def unit(self) -> dict:
        kind = self.kind()
        if kind == "NOTCASE":
            self.i += 1
            return {"not": self.unit()}
        if kind == "EMPTYGROUP":
            text = self.take("EMPTYGROUP")[1].lower()
            return {"all": []} if text.startswith("all") else {"any": []}
        if kind in ("BOTH", "EITHER"):
            self.i += 1
            first = self.unit()
            while self.kind() == "COMMA":
                self.i += 1
            self.take("AND" if kind == "BOTH" else "OR")
            second = self.unit()
            return {"all" if kind == "BOTH" else "any": [first, second]}
        if kind in ("ALLOF", "ANYONE"):
            self.i += 1
            if self.kind() == "COLON":
                self.i += 1
            default = "and" if kind == "ALLOF" else "or"
            nodes, _ = self.items(default)
            return {"all" if kind == "ALLOF" else "any": nodes}
        if kind == "NTHINGS":
            word = self.take("NTHINGS")[1].lower().split()[0]
            count = L.NUMBER_WORDS.get(word) or int(word)
            if self.kind() == "COLON":
                self.i += 1
            nodes = [self.unit()]
            for _ in range(count - 1):
                if self.separator() is None:
                    raise CompileError(f"'{count} things' but fewer items follow")
                nodes.append(self.unit())
            return {"all": nodes}
        if kind in _LEAF_KINDS[:3]:
            return self.leaf()
        got = self.t[self.i][1] if self.i < len(self.t) else "the end of the text"
        raise CompileError(f"a condition was expected but found {got!r}")

    def leaf(self) -> dict:
        words: list[str] = []
        items: Optional[list] = None
        while self.kind() in _LEAF_KINDS:
            kind, text = self.t[self.i]
            self.i += 1
            words.append(text)
            if kind == "LISTEMPTY":
                items = []
                break
            if kind == "LISTINTRO":
                items = self.list_items()
                break
        return parse_leaf(" ".join(words), items, self.strings)

    def list_items(self) -> list:
        found: list = []
        if self.kind() == "COLON":
            self.i += 1
        while True:
            save = self.i
            while self.kind() in ("COMMA", "AND", "OR"):
                self.i += 1
            if self.kind() == "WORD":
                ok, value = literal(self.t[self.i][1], self.strings)
                if ok:
                    found.append(value)
                    self.i += 1
                    continue
            self.i = save
            break
        if not found:
            raise CompileError("'is one of' / 'contains any of' needs at least one value")
        return found


# ---------------------------------------------------------------- 6. leaf
_WINDOW = re.compile(
    r"\b(?:in|during|over) the (?:last |previous )?(\d+) minutes?"
    r"(?: (?:before|prior to))?(?: this| the current)?"
    r"(?: (?:one|event|transfer|payment|cash-out|transaction))?\b", re.I)
_EXCL = re.compile(r"\b(?:not counting|excluding|without counting) this "
                   r"(?:one|event|transfer|payment|cash-out|transaction)\b", re.I)
_INCL = re.compile(r"\b(?:including|counting) this "
                   r"(?:one|event|transfer|payment|cash-out|transaction)\b", re.I)
_BIG = re.compile(r"\bof (?:at least 10000(?: taka)?|10000(?: taka)? or more)\b", re.I)
_SMALL = re.compile(r"\bof (?:100(?: taka)? or less|no more than 100(?: taka)?|"
                    r"at most 100(?: taka)?)\b", re.I)
_PAREN = re.compile(r"\([^()]*\)")
_NUMERIC = re.compile(
    r"(?P<pre>at least|no more than|more than|less than)\s+(?P<n1>-?\d+)"
    r"(?:\s*(?P<u1>taka|minutes?|days?|times?|percent|per\s+cent|%)"
    r"(?:\s+(?P<t1>ago|old))?)?"
    r"|(?P<n2>-?\d+)(?:\s*(?P<u2>taka|minutes?|days?|times?|percent|per\s+cent|%)"
    r"(?:\s+(?P<t2>ago|old))?)?\s+or\s+(?P<post>more|less)\b", re.I)
_VALUE = r"(?P<v>the number -?\d+|the string \S+|\S+)"
_MISSING = re.compile(r"\b(?:is|are) missing or null\b", re.I)
_LIST_END = re.compile(r"\b(?:is|are) (?P<w>one|none) of(?: these)?:?$|"
                       r"\bcontains any of these, ignoring case:?$", re.I)
_LIST_EMPTY = re.compile(r"\b(?:(?:is|are) (?P<w>one|none) of an empty list of values"
                         r"|contains any of an empty list of values),? which is "
                         r"(?:never|always) true", re.I)
_NEQ = re.compile(r"\bis (?:not equal to|something other than)\s+" + _VALUE + r"\s*$", re.I)
_EQ = [re.compile(r"\bequals\s+" + _VALUE + r"\s*$", re.I),
       re.compile(r"\bis equal to\s+" + _VALUE + r"\s*$", re.I),
       re.compile(r"\bis exactly\s+" + _VALUE + r"\s*$", re.I),
       re.compile(r"\b(?:is|are)\s+" + _VALUE + r"\s*$", re.I)]
_HAS_COMPARATOR = re.compile(
    r"\bor (?:more|less)\b|\b(?:at least|no more than|more than|less than)\b|"
    r"\bis (?:not equal to|something other than)\b|\bequals\b|\bis equal to\b|"
    r"\bis (?:one|none) of\b|\bcontains any of\b|\bmissing or null\b|"
    r"\bin the \d+ minutes\b", re.I)


def parse_value(text: str, strings: list[str]) -> Any:
    t = text.strip().rstrip(".")
    m = re.fullmatch(r"the number (-?\d+)", t, re.I)
    if m:
        return int(m.group(1))
    m = re.fullmatch(r"the string (\S+)", t, re.I)
    if m and _is_placeholder(m.group(1)):
        return strings[ord(m.group(1)) - PLACEHOLDER_BASE]
    ok, value = literal(t, strings)
    if not ok:
        raise CompileError(f"cannot read the value {t!r}")
    return value


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def parse_leaf(text: str, items: Optional[list], strings: list[str]) -> dict:
    text = text.replace(L.GLUE_CHAR, " ")
    low = _clean(text.lower())

    enum = L.match_enum(low)
    if enum:
        return {"fact": enum[0], "op": "eq", "value": enum[1]}
    if items is None and not _HAS_COMPARATOR.search(low):
        hit = L.match_state(low) or L.match_event_type(low)
        if hit:
            return {"fact": hit[0], "op": "eq", "value": hit[1]}

    # pieces that are not the comparator: window, "including this one", filters
    window = None
    m = _WINDOW.search(low)
    if m:
        window = int(m.group(1))
        low = low[:m.start()] + " " + low[m.end():]
    excl = bool(_EXCL.search(low))
    low = _EXCL.sub(" ", low)
    incl = bool(_INCL.search(low))
    low = _INCL.sub(" ", low)
    big = bool(_BIG.search(low))
    low = _BIG.sub(" ", low)
    small = bool(_SMALL.search(low))
    low = _SMALL.sub(" ", low)
    low = _clean(_PAREN.sub(" ", low))
    low = re.sub(r"^whether\s+", "", low)

    op, value, subject, unit, tail = split_comparator(low, items, strings)
    ago = tail == "ago"
    keyword = subject_resolver.resolve(subject, window, ago, incl, excl, big,
                                       small, unit)
    if keyword is None:
        keyword = subject_resolver.resolve_event_field(subject, unit)
    if keyword is None:                        # not in the table -> missing fact
        slug = re.sub(r"[^a-z0-9]+", "_", subject).strip("_")[:40]
        if not slug:
            raise CompileError(f"no subject in the clause {text!r}")
        keyword = f"unknown.{slug}"
    return {"fact": keyword, "op": op, "value": value}


def split_comparator(low: str, items, strings):
    """Returns (op, value, subject_text, unit, tail)."""
    m = _LIST_EMPTY.search(low)
    if m:
        op = "contains_any" if "contains" in m.group(0).lower() else (
            "in" if m.group("w") == "one" else "not_in")
        return op, [], _clean(low[:m.start()]), "", ""
    m = _LIST_END.search(low)
    if m:
        if not items:
            raise CompileError("a list comparator without values")
        if m.group(0).lower().startswith("contains"):
            if not all(isinstance(v, str) for v in items):
                raise CompileError("contains_any needs quoted strings")
            return "contains_any", items, _clean(low[:m.start()]), "", ""
        return ("in" if m.group("w").lower() == "one" else "not_in"), items, \
            _clean(low[:m.start()]), "", ""
    if items is not None:
        raise CompileError("list values without a list comparator")
    m = _MISSING.search(low)
    if m:
        return "is_missing", None, _clean(low[:m.start()] + " " + low[m.end():]), "", ""
    m = _NEQ.search(low)
    if m:
        return "neq", parse_value(m.group("v"), strings), _clean(low[:m.start()]), "", ""
    found = list(_NUMERIC.finditer(low))
    if len(found) > 1:
        raise CompileError("more than one number in the clause: " + low)
    if found:
        m = found[0]
        n = int(m.group("n1") or m.group("n2"))
        word = (m.group("pre") or m.group("post")).lower()
        op = {"at least": "gte", "no more than": "lte", "more than": "gt",
              "less than": "lt", "more": "gte", "less": "lte"}[word]
        unit = (m.group("u1") or m.group("u2") or "").lower()
        tail = (m.group("t1") or m.group("t2") or "").lower()
        return op, n, _clean(low[:m.start()] + " " + low[m.end():]), unit, tail
    for rx in _EQ:
        m = rx.search(low)
        if m:
            return "eq", parse_value(m.group("v"), strings), _clean(low[:m.start()]), "", ""
    raise CompileError(f"no comparator recognised in: {low!r}")


# ------------------------------------------------------- one rule / ruleset
def compile_text(text: str) -> dict:
    """English text of ONE rule -> {"when", "then", "stop"}."""
    if not isinstance(text, str) or not text.strip():
        raise CompileError("the rule has no text")
    protected, strings = protect_strings(text)
    outcome, rest = extract_outcome(protected)
    when = Parser(lex(prepare(condition_text(rest))), strings).parse()
    return {"when": when,
            "then": {"decision": outcome["decision"], "reason": outcome["reason"],
                     "freeze": outcome["freeze"]},
            "stop": outcome["stop"]}


_DISABLED_PLACEHOLDER = {"when": {"any": []},
                         "then": {"decision": "APPROVE", "reason": "NONE",
                                  "freeze": False},
                         "stop": False}


def compile_ruleset(ruleset: Any) -> dict:
    """Whole ruleset -> {"version", "default", "rules": [compiled rules]}.

    Each compiled rule is {"id","priority","enabled","when","then","stop"}.
    The PDF's compiled form has no priority/enabled; they come from the ruleset
    JSON and ride along because the engine orders and skips by them.
    The input is never modified.
    """
    if not isinstance(ruleset, dict):
        raise CompileError("the ruleset is not an object")
    rules = ruleset.get("rules", [])
    default = ruleset.get("default", {"decision": "APPROVE", "reason": "NONE"})
    if not isinstance(rules, list) or not isinstance(default, dict):
        raise CompileError("'rules' must be a list and 'default' an object")
    compiled = []
    for raw in rules:
        if not isinstance(raw, dict):
            raise CompileError("a rule is not an object")
        rid, priority = raw.get("id"), raw.get("priority")
        enabled = raw.get("enabled", True)
        if (not isinstance(rid, str) or not isinstance(enabled, bool)
                or not isinstance(priority, int) or isinstance(priority, bool)):
            raise CompileError("a rule needs a string id, integer priority, boolean enabled")
        try:
            body = compile_text(raw.get("text"))
        except CompileError:
            if enabled:
                raise
            # ASSUMPTION: a disabled rule is "skipped completely" (PDF 1.2), so
            # one we cannot read must not fail the whole ruleset.
            body = {k: (dict(v) if isinstance(v, dict) else v)
                    for k, v in _DISABLED_PLACEHOLDER.items()}
        compiled.append({"id": rid, "priority": priority, "enabled": enabled, **body})
    return {"version": ruleset.get("version"), "default": dict(default),
            "rules": compiled}