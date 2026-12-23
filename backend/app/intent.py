"""Reads a plain-English goal into a QuerySpec, using rules plus the real schema and data.

It never invents names. Words that look important but match nothing are reported, so the
app can ask instead of guessing.
"""
import re
from dataclasses import dataclass, field

from .english import human, join_words, plural, singular
from .models import AggregateSpec, ColumnRef, FilterSpec, HavingSpec, OrderSpec, QuerySpec
from .models import JoinSpec
from .schema_meta import Schema, closest

# Everyday words for sample-schema names. Ignored if the schema lacks the name.
TABLE_WORDS = {
    "employees": ["people", "person", "persons", "staff", "workers", "worker", "colleagues",
                  "folks", "members", "everyone", "everybody", "staff members", "team members"],
    "departments": ["dept", "depts", "team", "teams", "division", "divisions"],
    "job_roles": ["role", "roles", "job", "jobs", "job title", "job titles", "title", "titles",
                  "position", "positions", "designation", "designations"],
}
COLUMN_WORDS = {
    "salary": ["pay", "wage", "wages", "income", "incomes", "earnings", "compensation", "pay packet"],
}
STOP = set("""
a an the and or of in on at to for from by with who whom whose which what where when that this these those there
their they them it its is are was were be been being do does did have has had having i me my we us our you your
show list display give get find fetch return retrieve tell see view want need would like please can could should
select query sql result results output table tables data database record records row rows entry entries value values
information info detail details all any every each per only just also along together including include included
work works working worked belong belongs belonging earn earns earning earned paid make makes making draw draws
name names named called field fields column columns same as more than less over under above below between least most
how many much number count total sum average avg mean maximum minimum max min highest lowest top bottom first last
high low higher lower greater smaller largest smallest biggest best worst order ordered sort sorted sorting arrange arranged rank ranked
ascending descending asc desc alphabetical alphabetically alphabetic then next up down not no without except excluding
outside other others if even one two three four five six seven eight nine ten department employee employees
unique distinct different duplicate duplicates group grouped wise within inside across whole entire company organisation
organization office so but are aren isn don doesn t s let know am looking look now currently current who's respective
corresponding associated assigned linked matching match equal equals exactly either both limit starts start starting begins
begin beginning ends end ending contains contain containing letter word everything lists giving showing people is
amount figure figures range their each's hi hello thanks thank kindly some using use based them those exceed exceeds exceeding
rs inr usd rupees dollars k thousand lakh lakhs reverse
""".split())
NUMBER_WORDS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten".split())}
ORDINALS = {"second": 2, "2nd": 2, "third": 3, "3rd": 3, "fourth": 4, "4th": 4, "fifth": 5, "5th": 5}

NUM = r"(?:rs\.?\s*|inr\s*|[₹$€£]\s*)?(\d[\d,]*(?:\.\d+)?)\s*(k\b|thousand\b|lakhs?\b)?"
_NUMW = r"(\d+|one|two|three|four|five|six|seven|eight|nine|ten)"
HIGH, LOW = r"(?:highest|largest|biggest|maximum|max|top|greatest|best|most)", r"(?:lowest|smallest|minimum|min|least|worst)"
COMPARISONS = [
    (r"(?:is |are )?(?:not more than|no more than|at most|up to|maximum(?: of)?|<=)", "<="),
    (r"(?:is |are )?(?:not less than|no less than|at least|minimum(?: of)?|>=)", ">="),
    (r"(?:is |are )?(?:more than|greater than|higher than|bigger than|above|over|exceed(?:s|ing)?|>)", ">"),
    (r"(?:is |are )?(?:less than|lower than|smaller than|fewer than|below|under|<)", "<"),
    (r"(?:is |are )?(?:equal to|equals?|exactly|=)", "="),
]


@dataclass
class Mention:
    start: int
    end: int
    kind: str  # "column", "table" or "value"
    table: str
    column: str | None = None
    value: str | None = None


@dataclass
class Intent:
    spec: QuerySpec = field(default_factory=QuerySpec)
    assumptions: list[str] = field(default_factory=list)
    unresolved: list[str] = field(default_factory=list)
    question: str | None = None
    implied_columns: list[ColumnRef] = field(default_factory=list)  # added for readability, not asked for

    @property
    def empty(self) -> bool:
        s = self.spec
        return not (s.columns or s.aggregates or s.filters or s.group_by)


def _num(m: re.Match, group: int = 1) -> int | float:
    n = float(m.group(group).replace(",", ""))
    unit = m.group(group + 1) or ""
    n *= 1000 if unit.startswith(("k", "th")) else 100_000 if unit.startswith("la") else 1
    return int(n) if n == int(n) else n


class Reader:
    def __init__(self, goal: str, schema: Schema):
        self.schema, self.out = schema, Intent()
        self.original = re.sub(r"\s+", " ", goal.replace("’", "'").replace("“", '"').replace("”", '"')).strip()
        self.phrases = self._phrases()
        self._fix_typos()
        self.text = self.original.lower()
        self.used = bytearray(len(self.text))
        self.mentions = self._find_mentions()

    # ---- vocabulary
    def _phrases(self) -> list[tuple[str, Mention]]:
        s, out = self.schema, {}
        for t, info in s.tables.items():
            for w in {human(t), singular(human(t)), t, *TABLE_WORDS.get(t, [])}:
                out[w] = Mention(0, 0, "table", t)
        for t, info in s.tables.items():
            label = s.label_column(t)
            for c in info.columns:
                words = {c.name, human(c.name), plural(human(c.name)), *COLUMN_WORDS.get(c.name, [])}
                if c.name == label:
                    for noun in {singular(human(t)), *TABLE_WORDS.get(t, [])}:
                        words |= {f"{noun} name", f"{noun} names", f"{noun}'s name", f"{noun}'s names"}
                    whole = {human(t), singular(human(t)), *TABLE_WORDS.get(t, [])}
                    for noun in whole:
                        words |= {f"name of {noun}", f"names of {noun}", f"name of the {noun}", f"names of the {noun}",
                                  f"names of all {noun}", f"names of all the {noun}"}
                if c.primary_key or not c.references and not c.name.endswith("_id"):
                    for w in words:
                        out[w] = Mention(0, 0, "column", t, c.name)
                else:  # a foreign key is owned by the table it points to
                    for w in words:
                        out.setdefault(w, Mention(0, 0, "column", t, c.name))
        return sorted(out.items(), key=lambda kv: -len(kv[0]))

    def _fix_typos(self):
        known = {w for p, _ in self.phrases for w in p.split() if len(w) > 3}
        known |= {w for w in STOP if len(w) > 4}
        values = {v.lower() for vs in self.schema.values.values() for x in vs for v in [x, *x.split()]}

        def fix(m):
            w = m.group(0)
            low = w.lower()
            if len(low) < 5 or low in known or low in STOP or low in values or low.rstrip("s") in values:
                return w
            near = closest(low, known, 0.84)
            if near:
                self.out.assumptions.append(f"Read “{w}” as “{near}”.")
                return near
            return w
        # leave quoted text alone
        parts = re.split(r"('[^']*'|\"[^\"]*\")", self.original)
        self.original = "".join(p if i % 2 else re.sub(r"[A-Za-z]+", fix, p) for i, p in enumerate(parts))

    def _find_mentions(self) -> list[Mention]:
        taken, found = bytearray(len(self.text)), []

        def claim(m: re.Match, make: Mention):
            a, b = m.span()
            if not any(taken[a:b]):
                taken[a:b] = b"\1" * (b - a)
                make.start, make.end = a, b
                found.append(make)

        values = sorted(((v, t, c) for (t, c), vs in self.schema.values.items() for v in vs),
                        key=lambda x: -len(x[0]))
        for v, t, c in values:
            for m in re.finditer(rf"(?<![\w'])['\"]?{re.escape(v.lower())}(?:s\b)?['\"]?(?!\w)", self.text):
                if v.lower() in STOP | {"it"} and not self._really_value(m, v):
                    continue
                claim(m, Mention(0, 0, "value", t, c, v))
        for phrase, proto in self.phrases:
            for m in re.finditer(rf"(?<!\w){re.escape(phrase)}(?!\w)", self.text):
                claim(m, Mention(0, 0, proto.kind, proto.table, proto.column))
        # "name" on its own belongs to whatever table was mentioned first
        first = min((x for x in found if x.kind == "table"), key=lambda x: x.start, default=None)
        table = first.table if first else "employees"
        for m in re.finditer(r"\bnames?\b", self.text):
            claim(m, Mention(0, 0, "column", table, self.schema.label_column(table)))
        return sorted(found, key=lambda x: x.start)

    def _really_value(self, m: re.Match, value: str) -> bool:
        """Is this 'IT' the department, or the word 'it'?"""
        raw = self.original[m.start():m.end()].strip("'\"")
        if raw == value and not self.original.isupper():
            return True
        after = self.text[m.end():]
        before = self.text[:m.start()]
        return bool(re.match(r"\s+(department|dept|team|employees?|staff|people|workers?)\b", after)
                    or re.search(r"\b(only|from|in|the)\s+$", before) and not re.search(r"\b(sort|order)\b[^,]*$", before))

    # ---- small helpers
    def take(self, a: int, b: int):
        self.used[a:b] = b"\1" * (b - a)

    def free(self, m: Mention) -> bool:
        return not any(self.used[m.start:m.end])

    def search(self, pattern: str, consume: bool = True) -> re.Match | None:
        for m in re.finditer(pattern, self.text):
            if not all(self.used[m.start():m.end()]):
                if consume:
                    self.take(*m.span())
                return m
        return None

    def mention_at(self, pos: int, kinds=("column", "table", "value")) -> Mention | None:
        """The mention starting at pos, allowing for 'the', 'all', 'of' in between."""
        gap = re.match(r"(?:\s|the\b|all\b|of\b|different\b|unique\b|distinct\b|their\b|total\b|each\b|every\b)*", self.text[pos:]).end()
        return next((m for m in self.mentions if m.kind in kinds and pos <= m.start <= pos + gap), None)

    def as_column(self, m: Mention) -> ColumnRef:
        return ColumnRef(table=m.table, column=m.column or self.schema.label_column(m.table))

    def is_number(self, m: Mention | None) -> bool:
        return bool(m and m.kind == "column" and self.schema.column(m.table, m.column).kind == "number"
                    and m.column in self.schema.measures(m.table))

    @property
    def measure(self) -> ColumnRef | None:
        """The numeric column people mean by 'earning' or 'highest paid'."""
        named = next((m for m in self.mentions if self.is_number(m)), None)
        if named:
            return self.as_column(named)
        for t in self.schema.tables:
            if self.schema.measures(t):
                return ColumnRef(table=t, column=self.schema.measures(t)[0])
        return None

    # ---- the reading, step by step
    def read(self) -> Intent:
        spec = self.out.spec
        self._explicit_everything(spec)
        self._outer_join(spec)
        self._missing(spec)
        aggs = self._aggregates(spec)
        self._ranking(spec, aggs)
        self._comparisons(spec, aggs)
        self._patterns(spec)
        self._groups(spec, aggs)
        self._values(spec, aggs)
        self._ordering(spec, aggs)
        if self.search(r"\b(distinct|unique|different|(?:without|no|remove) duplicates?)\b") and not aggs:
            spec.distinct = True
        self._outputs(spec, aggs)
        spec.aggregates = aggs
        self._choose_table(spec)
        self._leftovers()
        return self.out

    def _explicit_everything(self, spec):
        self.everything = bool(self.search(
            r"\b(all (?:the )?(?:details|columns|information|info|fields|data)|everything|full details|complete details|every (?:detail|column))\b"))

    def _outer_join(self, spec):
        self.outer = bool(self.search(
            r"\b(?:including|even|and also|also|along with)\b[^.]{0,30}?\b(?:with no|without|have no|has no|don't have|no)\b(?:\s+(?:any|a|an))?(?:\s+\w+)?|\beven if\b.*$|\bwhether or not\b.*$"))

    def _missing(self, spec):
        """'employees without a department', 'departments with no employees'."""
        m = self.search(r"\b(?:without|with no|have no|has no|having no|who have no|don't have|do not have|doesn't have|does not have|not assigned(?: to)?|not in|missing|lacking)\s+(?:any |a |an |assigned )*(?=\w)", False)
        if not m:
            return
        target = next((x for x in self.mentions if x.start == m.end() and x.kind != "value"), None)
        if not target:
            return
        tail = re.match(r"\s+assigned\b", self.text[target.end:])
        self.take(m.start(), target.end + (tail.end() if tail else 0))
        owner = next((x.table for x in self.mentions if x.kind != "value" and self.free(x) and x.table != target.table), None)
        if target.kind == "column" and (owner is None or owner == target.table):
            spec.filters.append(FilterSpec(table=target.table, column=target.column, operator="IS NULL"))
            return
        owner = owner or "employees"
        link = next(((a, b) for other, a, b in self.schema.links(owner) if other == target.table), None)
        if not link:
            return
        info = self.schema.column(owner, link[0])
        if info.references:
            spec.filters.append(FilterSpec(table=owner, column=link[0], operator="IS NULL"))
            self.out.assumptions.append(
                f"“No {singular(human(target.table))}” means {link[0]} is empty (NULL) in {owner}.")
        else:
            spec.from_table = owner
            spec.joins.append(JoinSpec(table=target.table, type="LEFT"))
            spec.filters.append(FilterSpec(table=target.table, column=self.schema.primary_key(target.table),
                                           operator="IS NULL"))
            self.out.assumptions.append(
                f"LEFT JOIN keeps every row of {owner}. Where {target.table} is NULL, there was no match.")

    def _aggregates(self, spec) -> list[AggregateSpec]:
        aggs: list[AggregateSpec] = []
        self.agg_spans: list[tuple[int, int, AggregateSpec]] = []

        def add(a, start, end):
            self.take(start, end)
            self.agg_spans.append((start, end, a))
            if a not in aggs:
                aggs.append(a)

        for m in re.finditer(r"\b(?:how many|(?:total )?number of|(?:total )?count(?: of| the)?|headcount(?: of)?)\b", self.text):
            target = self.mention_at(m.end())
            distinct = bool(re.match(r"\s*(?:the\s+)?(?:different|unique|distinct)", self.text[m.end():]))
            end = m.end()
            table = "employees"
            column = None
            if target and target.kind == "table":
                table, end = target.table, target.end
                if distinct:
                    column = self.schema.label_column(table)
            elif target and target.kind == "column":
                table, end = target.table, target.end
                column = target.column if distinct else None
            elif not target and aggs and "count" in m.group(0):
                continue
            elif not target or target.kind != "value":
                near = next((x for x in self.mentions if x.kind == "table" and x.start > m.end()), None)
                table = near.table if near and m.group(0).startswith("how many") else "employees"
            add(AggregateSpec(function="COUNT", table=table, column=column, distinct=bool(column)), m.start(), end)

        words = [(r"average|avg|mean", "AVG"), (r"total|sum(?: of)?|combined", "SUM"),
                 (r"maximum|max", "MAX"), (r"minimum|min", "MIN")]
        for pattern, fn in words:
            for m in re.finditer(rf"\b(?:{pattern})\b(?!\s+of\s+\d)", self.text):
                if self.used[m.start()]:
                    continue
                target = self.mention_at(m.end())
                if self.is_number(target):
                    add(AggregateSpec(function=fn, table=target.table, column=target.column), m.start(), target.end)
                elif fn == "SUM" and target and target.kind == "table":
                    add(AggregateSpec(function="COUNT", table=target.table), m.start(), target.end)
                elif fn == "AVG" or fn in ("MAX", "MIN") and not target:
                    same = next((a for a in aggs if a.function == fn), None)
                    ref = self.measure
                    if same:
                        add(same, m.start(), m.end())
                    elif ref:
                        add(AggregateSpec(function=fn, table=ref.table, column=ref.column), m.start(), m.end())

        grouped = re.search(r"\b(?:per|(?:for|in|of|by) (?:each|every)|each|every|by|across)\s+(?:the\s+)?(?:department|dept|team|role|job|title|position|designation)|[- ]wise\b", self.text)
        for word, fn in ((r"highest|largest|top|biggest|best", "MAX"), (r"lowest|smallest|least", "MIN")):
            for m in re.finditer(rf"\b(?:{word})\b", self.text):
                target = self.mention_at(m.end())
                if self.used[m.start()] or not self.is_number(target):
                    continue
                after = self.text[target.end:]
                if re.match(r"\s+(?:first|to|at the top)\b", after):
                    continue
                before = self.text[:m.start()]
                about_row = re.search(r"\b(who|whose|employees?|people|person|staff|with|has|have|earns?|by|second|third|fourth|fifth|2nd|3rd|4th|5th|\d+)\b(?:\s+\w+){0,3}\s*$", before)
                if grouped or not about_row or re.search(r"\b(?:and|the)\s+(?:the\s+)?$", before) and aggs:
                    add(AggregateSpec(function=fn, table=target.table, column=target.column), m.start(), target.end)
        return aggs

    def _ranking(self, spec, aggs):
        """top 3, bottom 2, highest paid, second highest salary."""
        ref = self.measure
        paid = r"(?:[- ]?(?:paid|earning|earners?|salaried))?"
        m = self.search(rf"\b(second|third|fourth|fifth|2nd|3rd|4th|5th)\s*[- ]?({HIGH}|{LOW}){paid}\b")
        if m and ref:
            down = not re.fullmatch(LOW, m.group(2))
            spec.order_by.append(OrderSpec(column=ref, direction="DESC" if down else "ASC"))
            spec.limit, spec.offset = 1, ORDINALS[m.group(1)] - 1
            self.out.assumptions.append("If two rows tie, each one still takes its own place in the ranking.")
            self.show_measure = True
            return
        self.show_measure = False
        m = self.search(rf"\b(top|bottom|first|last|highest|lowest)\s+{_NUMW}\b") or \
            self.search(rf"\b(?<!than )(?<!least )(?<!most ){_NUMW}\s+({HIGH}|{LOW}){paid}\b") or \
            self.search(rf"\b(?:limit(?: to)?|only|just)\s+{_NUMW}\s+(?:rows?|results?|records?|employees|people|names)\b(?!\s*$^)", True)
        n = None
        word = ""
        if m:
            groups = [g for g in m.groups() if g]
            digits = next(g for g in groups if re.fullmatch(_NUMW, g))
            word = next((g for g in groups if g != digits), "")
            n = int(digits) if digits.isdigit() else NUMBER_WORDS[digits]
        first_only = word in ("", "first")
        low = bool(word) and (word in ("bottom", "last") or re.fullmatch(LOW, word) is not None)
        superlative = None
        if not n:
            superlative = self.search(rf"\b({HIGH}|{LOW})[- ](?:paid|earning|earners?|salaried)\b(?!\s+(?:first|to)\b)") or \
                self.search(rf"\bearns?\s+(?:the\s+)?({HIGH}|{LOW})\b") or \
                self.search(rf"\b(?:with|has|have|having|gets?|draws?)\s+(?:the\s+)?({HIGH}|{LOW})\b(?=\s+(?:salary|pay|average|avg|total|number|employees|people|staff|income|headcount)\b)(?!\s+\w+\s+first)")
            if superlative:
                n, low = 1, re.fullmatch(LOW, superlative.group(1)) is not None
                first_only = False
        if not n:
            return
        spec.limit = n
        if first_only:
            return
        if superlative and not aggs and not re.search(r"paid|earn|salaried", superlative.group(0)):
            # "department with the most employees"
            target = self.mention_at(superlative.end(), ("table",))
            if target and target.table == "employees" and re.match(r"\s", self.text[superlative.end():]):
                self.take(target.start, target.end)
                aggs.append(AggregateSpec(function="COUNT", table=target.table))
                self.agg_spans.append((superlative.start(), target.end, aggs[-1]))
        direction = "ASC" if low else "DESC"
        if aggs:
            spec.order_by.append(OrderSpec(aggregate=aggs[-1], direction=direction))
        elif ref:
            spec.order_by.append(OrderSpec(column=ref, direction=direction))
            self.show_measure = True
            near = next((x for x in self.mentions if self.is_number(x) and self.free(x)), None)
            if near:
                self.take(near.start, near.end)
            if superlative:
                self.out.assumptions.append("If several rows tie for this place, only one is shown.")

    def _comparisons(self, spec, aggs):
        found = []
        for m in re.finditer(rf"\bbetween\s+{NUM}\s+(?:and|to)\s+{NUM}", self.text):
            found.append((m, "BETWEEN", [_num(m, 1), _num(m, 3)]))
        for pattern, op in COMPARISONS:
            for m in re.finditer(rf"(?<!\w){pattern}\s*{NUM}", self.text):
                if not any(self.used[m.start():m.end()]) and not any(f[0].start() <= m.start() < f[0].end() for f in found):
                    found.append((m, op, _num(m, 1)))
        for m in re.finditer(rf"\b{NUM}\s+(?:or|and)\s+(more|above|over|higher|less|below|under|lower)\b", self.text):
            op = ">=" if m.group(3) in ("more", "above", "over", "higher") else "<="
            if not any(self.used[m.start():m.end()]):
                found.append((m, op, _num(m, 1)))
        for m in re.finditer(rf"\b(?:salary|salaries|pay|earning|earns?|paid|id)\s+(?:is|of|are|=)?\s*{NUM}", self.text):
            if not any(f[0].start() < m.end() and m.start() < f[0].end() for f in found):
                found.append((m, "=", _num(m, 1)))
        found.sort(key=lambda f: f[0].start())
        for m, op, value in found:
            left = self.text[:m.start()]
            agg = max((a for a in self.agg_spans if a[1] <= m.start() + 1), key=lambda a: a[1], default=None)
            cols = [x for x in self.mentions if x.kind == "column" and x.end <= m.start() + len(m.group(0))
                    and self.schema.column(x.table, x.column).kind == "number"]
            col = cols[-1] if cols else None
            verb = [v.end() for v in re.finditer(r"\b(earn\w*|paid|mak(?:es?|ing)|salar(?:y|ies)|gets?|draws?)\b", left)]
            after = self.mention_at(m.end(), ("table",))
            row_anchor = max([col.end if col else -1, verb[-1] if verb else -1])
            self.take(*m.span())
            counted = after and self.text[m.end():after.start].strip() == "" and row_anchor < 0
            if counted:
                a = AggregateSpec(function="COUNT", table=after.table)
                self.take(after.start, after.end)
                self.agg_spans.append((m.start(), after.end, a))
                if a not in aggs:
                    aggs.append(a)
                self._having(spec, a, op, value)
                continue
            if agg and agg[1] >= row_anchor and self._has_group_word():
                self._having(spec, agg[2], op, value)
                continue
            ref = self.as_column(col) if col and (not verb or col.end >= verb[-1] or not self.is_number(col)) else self.measure
            if col:
                self.take(col.start, col.end)
            if op == "BETWEEN":
                spec.filters.append(FilterSpec(**ref.model_dump(), operator=op, values=sorted(value)))
            else:
                spec.filters.append(FilterSpec(**ref.model_dump(), operator=op, value=value))

    def _has_group_word(self) -> bool:
        # an average can only be compared per group, so any other table named here is the group
        return any(m.kind != "value" and m.table != "employees" for m in self.mentions) or \
            bool(re.search(r"\b(per|each|every|wise)\b", self.text))

    def _having(self, spec, a, op, value):
        if op == "BETWEEN":
            spec.having += [HavingSpec(aggregate=a, operator=">=", value=min(value)),
                            HavingSpec(aggregate=a, operator="<=", value=max(value))]
        else:
            spec.having.append(HavingSpec(aggregate=a, operator=op, value=value))

    def _patterns(self, spec):
        kinds = [(r"(?:starts?|starting|begins?|beginning)\s+(?:with|in)", "{}%"),
                 (r"(?:ends?|ending)\s+(?:with|in)", "%{}"),
                 (r"(?:contains?|containing|includes|that include|has the letter|with the letter)", "%{}%")]
        for pattern, shape in kinds:
            m = self.search(rf"\b(?:that\s+)?{pattern}\s+(?:the\s+)?(?:letters?\s+|word\s+)?['\"]?(\w+)['\"]?")
            if not m:
                continue
            raw = self.original[m.start(1):m.end(1)]
            quoted = m.end(1) < len(self.original) and self.original[m.end(1)] in "'\""
            if shape == "{}%" and not quoted:
                raw = raw[0].upper() + raw[1:]
            elif not quoted and len(raw) == 1:
                raw = raw.lower()
            before = [x for x in self.mentions if x.end <= m.start() and x.kind != "value"]
            text = [x for x in before if x.kind == "table" or self.schema.column(x.table, x.column).kind == "text"]
            ref = self.as_column(text[-1]) if text else ColumnRef(table="employees", column=self.schema.label_column("employees"))
            for x in self.mentions:  # a letter or word inside the pattern is not a data value
                if x.start < m.end() and m.start() < x.end:
                    self.take(x.start, x.end)
            spec.filters.append(FilterSpec(**ref.model_dump(), operator="LIKE", value=shape.format(raw)))
            self.out.assumptions.append(f"Matching {shape.format(raw)} exactly as typed. Capital letters matter in LIKE.")

    def _groups(self, spec, aggs):
        dims = [m for m in self.mentions if m.kind != "value" and self.free(m) and not self.is_number(m)]
        for m in dims:
            before = self.text[:m.start]
            by = re.search(r"(?:\bper|\b(?:for|in|of|by|from|within) (?:each|every)|\beach|\bevery|\bacross|\bgroup(?:ed)? by|\bbased on)(?: the| of the)?(?: all)?\s+$", before)
            plain_by = re.search(r"\bby\s+$", before) and not re.search(r"\b(?:sort|order|arrang|rank)\w*(?:\s+\w+)?\s+by\s+$", before)
            wise = re.match(r"[- ]?wise\b", self.text[m.end:])
            if aggs and (by or plain_by or wise):
                start = by.start() if by else m.start
                self.take(start, m.end + (wise.end() if wise else 0))
                ref = self.as_column(m)
                if ref not in spec.group_by:
                    spec.group_by.append(ref)
        if aggs and not spec.group_by:
            # "departments whose average salary is above 40k"
            counted = {a.table for a in aggs if a.function == "COUNT"}
            for m in dims:
                followed = m.kind == "table" and re.match(r"\s+(?:of|in)\s", self.text[m.end:])
                before_value = any(v.kind == "value" and 0 <= m.start - v.end <= 1 for v in self.mentions)
                if not self.free(m) or before_value or followed or m.table in counted:
                    continue
                if m.table != "employees" or m.kind == "column":
                    self.take(m.start, m.end)
                    spec.group_by.append(self.as_column(m))
                    break

    def _values(self, spec, aggs):
        by_column: dict[tuple[str, str, bool], list[str]] = {}
        last_neg_end, last_neg = -99, False
        for m in self.mentions:
            if m.kind != "value" or not self.free(m):
                continue
            before = self.text[max(0, m.start - 32):m.start]
            neg = bool(re.search(r"\b(?:not|except|excluding|outside|other than|isn't|aren't|don't|doesn't|apart from|but not|without)\b(?:\s+(?:work|works|working|belong|from|in|the|for|of|to|a|an|is|are|be))*\s+$", before))
            if not neg and last_neg and re.fullmatch(r"\s*(?:,|or|and|nor)?\s*(?:or|and)?\s*(?:the\s+)?", self.text[last_neg_end:m.start]):
                neg = True
            last_neg_end, last_neg = m.end, neg
            self.take(m.start, m.end)
            if neg:
                n = re.search(r"\b(?:not|except|excluding|outside|other than|apart from)\b[^.]*$", before)
                if n:
                    self.take(m.start - len(before) + n.start(), m.start)
            # swallow the noun after it: "IT department", "HR team"
            tail = next((x for x in self.mentions if x.kind == "table" and x.table == m.table
                         and 0 < x.start - m.end <= 1), None)
            head = next((x for x in self.mentions if x.kind == "table" and x.table == m.table and x.end <= m.start
                         and re.fullmatch(r"\s*(?:is|=|named|called|of|:)?\s*", self.text[x.end:m.start])), None)
            for x in (tail, head):
                if x and self.free(x):
                    self.take(x.start, x.end)
            col_head = next((x for x in self.mentions if x.kind == "column" and x.table == m.table and x.column == m.column
                             and x.end <= m.start and re.fullmatch(r"\s*(?:is|=|named|called|:)\s*", self.text[x.end:m.start])), None)
            if col_head:
                self.take(col_head.start, col_head.end)
            found = by_column.setdefault((m.table, m.column, neg), [])
            if m.value not in found:
                found.append(m.value)
        # "departments IT and HR": a table noun after the last value of a list
        for m in self.mentions:
            if m.kind == "table" and self.free(m) and any(k[0] == m.table for k in by_column) \
                    and re.search(r"\b(?:which|what)\s+$", self.text[:m.start]) is None:
                if any(v.kind == "value" and v.table == m.table and abs(m.start - v.end) <= 1 for v in self.mentions):
                    self.take(m.start, m.end)
        for (t, c, neg), values in by_column.items():
            if len(values) == 1:
                spec.filters.append(FilterSpec(table=t, column=c, operator="!=" if neg else "=", value=values[0]))
            else:
                spec.filters.append(FilterSpec(table=t, column=c, operator="NOT IN" if neg else "IN", values=values))

    def _ordering(self, spec, aggs):
        desc = r"(?:descending|desc|decreasing|z to a|z-a|reverse|(?:from )?(?:highest|high|largest|biggest|most) (?:to|first)(?: (?:lowest|low|smallest|least))?)"
        asc = r"(?:ascending|asc|increasing|a to z|a-z|(?:from )?(?:lowest|low|smallest|least) (?:to|first)(?: (?:highest|high|largest|most))?)"
        orders: list[OrderSpec] = []
        m = re.search(r"\b(?:sort|order|arrang|rank)\w*\s+(?:(?:them|it|these|those|the results?|results?|the list|employees|people)\s+)?(?:by|on|according to)\s+", self.text)
        if m:
            pos = m.end()
            self.take(*m.span())
            while True:
                agg = next((a for a in self.agg_spans if pos <= a[0] <= pos + 4), None)
                x = None if agg else self.mention_at(pos, ("column", "table"))
                if not agg and not x:
                    break
                end = agg[1] if agg else x.end
                d = re.match(rf"\s*,?\s*(?:in\s+)?(?:({desc})|({asc}))(?:\s+order)?\b", self.text[end:])
                direction = "DESC" if d and d.group(1) else "ASC"
                if x:
                    self.take(x.start, x.end)
                if d:
                    self.take(end, end + d.end())
                    end += d.end()
                if agg or aggs and self.is_number(x):
                    target = agg[2] if agg else aggs[-1]
                    orders.append(OrderSpec(aggregate=target, direction=direction))
                else:
                    orders.append(OrderSpec(column=self.as_column(x), direction=direction))
                more = re.match(r"\s*(?:,|and|then|and then|, then)\s*(?:by\s+)?", self.text[end:])
                if not more:
                    break
                pos = end + more.end()
        if not orders:
            word = rf"({HIGH}|{LOW})"
            m = self.search(rf"\b{word}\s+(?:(\w+(?: \w+)?)\s+)?(?:first|at the top)\b")
            if m:
                direction = "ASC" if re.fullmatch(LOW, m.group(1)) else "DESC"
                orders.append(self._sort_subject(aggs, direction, m))
            elif m := self.search(rf"\b(?:in\s+|from\s+)?{desc}(?:\s+order)?\b"):
                orders.append(self._sort_subject(aggs, "DESC", m))
            elif m := self.search(r"\b(?:in\s+)?alphabetic(?:al|ally)?(?:\s+order)?\b"):
                label = next((x for x in self.mentions if x.kind != "value" and not self.is_number(x)), None)
                ref = spec.group_by[0] if spec.group_by else self.as_column(label) if label else \
                    ColumnRef(table="employees", column="employee_name")
                orders.append(OrderSpec(column=ref, direction="ASC"))
            elif m := self.search(rf"\b(?:in\s+|from\s+)?{asc}(?:\s+order)?\b"):
                orders.append(self._sort_subject(aggs, "ASC", m))
        if orders:
            # an explicit sort wins, unless a ranking such as "top 3" already set one
            spec.order_by = spec.order_by if spec.order_by and spec.limit else orders

    def _sort_subject(self, aggs, direction, m) -> OrderSpec:
        for x in self.mentions:
            if x.start >= m.start() and x.end <= m.end():
                self.take(x.start, x.end)
        if aggs:
            return OrderSpec(aggregate=aggs[-1], direction=direction)
        return OrderSpec(column=self.measure, direction=direction)

    def _outputs(self, spec, aggs):
        if aggs:
            for m in self.mentions:  # any leftover dimension next to an aggregate is explained by it
                if self.free(m):
                    self.take(m.start, m.end)
            return
        cols: list[ColumnRef] = []
        free = [m for m in self.mentions if self.free(m) and m.kind != "value"]
        explicit = {m.table for m in free if m.kind == "column"}
        for m in free:
            self.take(m.start, m.end)
            if m.kind == "table" and m.table in explicit and any(
                x.kind == "column" and x.table == m.table and not self.is_number(x) for x in free):
                continue
            ref = ColumnRef(table=m.table, column="*") if self.everything and m.kind == "table" else self.as_column(m)
            if ref not in cols:
                cols.append(ref)
        # a figure on its own is hard to read, so put the name in front of it
        if self.everything and not cols:
            cols = [ColumnRef(table="employees", column="*")]
        people = ColumnRef(table="employees", column=self.schema.label_column("employees"))
        used_numbers = [ColumnRef(table=f.table, column=f.column) for f in spec.filters
                        if f.column in self.schema.measures(f.table)]
        used_numbers += [o.column for o in spec.order_by if o.column and o.column.column in self.schema.measures(o.column.table)]
        only_entity = not any(m.kind == "column" for m in free)
        if not cols and (spec.filters or spec.order_by):
            cols = [people]
        elif cols and not self.everything and all(c.column in self.schema.measures(c.table) for c in cols) \
                and (spec.filters or spec.limit or spec.order_by or any(m.kind == "table" for m in free)):
            cols.insert(0, people)
        if only_entity and not self.everything:
            for r in used_numbers:
                if r not in cols:
                    cols.append(r)
                    self.out.implied_columns.append(r)
        # names first, employees before the rest; otherwise keep the order they were asked for
        cols.sort(key=lambda c: (c.column != self.schema.label_column(c.table), c.table != "employees"))
        spec.columns = cols

    def _choose_table(self, spec):
        if spec.having and not spec.order_by:
            h = spec.having[0].aggregate
            spec.order_by = [OrderSpec(aggregate=h, direction="DESC")]
            self.out.assumptions.append("Sorted from highest to lowest, so the result is easier to read.")
        if spec.from_table:
            return
        if spec.aggregates:
            spec.from_table = spec.aggregates[0].table
        elif spec.columns:
            tables = [c.table for c in spec.columns]
            spec.from_table = "employees" if "employees" in tables else tables[0]
        elif spec.filters:
            spec.from_table = spec.filters[0].table
        # employees already holds department_id, so filtering on it needs no join
        used = {c.table for c in [*spec.columns, *spec.group_by, *spec.aggregates]}
        for f in spec.filters:
            here = next((c for c in self.schema.tables[spec.from_table].columns if c.references
                         and (c.references.table, c.references.column) == (f.table, f.column)), None) \
                if spec.from_table else None
            if here and f.table not in used:
                f.table, f.column = spec.from_table, here.name
        if self.outer and not spec.joins:
            others = {c.table for c in [*spec.columns, *spec.group_by]}
            first = next((m.table for m in self.mentions if m.kind != "value"), spec.from_table)
            if spec.group_by:
                first = spec.group_by[0].table
            others.add(spec.from_table)
            others.discard(first)
            if others:
                spec.from_table = first
                spec.joins = [JoinSpec(table=t, type="LEFT") for t in sorted(others)]

    def _leftovers(self):
        text = "".join(" " if self.used[i] else ch for i, ch in enumerate(self.original))
        words = [w for w in re.findall(r"[A-Za-z][A-Za-z_]*|\d[\d,]*", text)
                 if len(w) > 1 and w.lower() not in STOP]
        out = self.out
        out.unresolved = list(dict.fromkeys(words))
        if not out.unresolved:
            return
        named = re.search(r"\b(\w+)\s+(?:department|dept|team|division)\b|\b(?:department|dept|team)\s+(?:is\s+|called\s+|named\s+)?(\w+)", self.text)
        lost = {w.lower() for w in out.unresolved}
        if named and {g for g in named.groups() if g} & lost:
            word = next(g for g in named.groups() if g and g in lost)
            options = self.schema.values.get(("departments", "department_name"), [])
            out.question = (f"There is no department called “{word}” in the sample data. "
                            f"Which one did you mean: {join_words(options, 'or')}?")
            return
        shown = join_words([f"“{w}”" for w in out.unresolved[:4]])
        columns = [human(c.name) for t in self.schema.tables.values() for c in t.columns
                   if not c.name.endswith("_id")]
        out.question = (f"I could not match {shown} to anything in the sample tables. "
                        f"The data has {join_words(columns)}. Which of these do you mean?")


def read_goal(goal: str, schema: Schema) -> Intent:
    intent = Reader(goal, schema).read()
    if intent.empty and not intent.question:
        intent.question = ("I could not tell what to look up. Try naming what you want to see, "
                           "for example “employee names in the IT department”.")
    return intent
