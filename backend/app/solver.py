"""Deterministic numerical solver. Pure: no I/O, no models, no LLM.

    question -> quantities (regex + Pint) -> route + category (keyword rules)
             -> SymPy equations -> solve symbolically -> substitute exact values
             -> verify (finite, residuals, Pint dimensions, electrical sanity) -> Solution

Student text is never passed to eval/sympify: numbers become sympy.Rational from the matched
digits, and equations are built from fixed templates.
"""

import math
import re
from collections import Counter
from dataclasses import dataclass

import pint
import sympy as sp

from app.schemas import Calculation, Quantity, Solution, Validation

ureg = pint.UnitRegistry()

UNIT_OF = {  # kind -> Pint SI unit
    "voltage": "volt", "current": "ampere", "resistance": "ohm", "power": "watt",
    "capacitance": "farad", "inductance": "henry", "frequency": "hertz", "time": "second",
    "charge": "coulomb",
}
SUPPORTED = {"voltage", "current", "resistance", "power"}  # the 8 initial categories use these
BASES = {
    "ohms": "ohm", "ohm": "ohm", "Ω": "ohm", "Ω": "ohm", "volts": "volt", "volt": "volt",
    "V": "volt", "amperes": "ampere", "ampere": "ampere", "amps": "ampere", "amp": "ampere",
    "A": "ampere", "watts": "watt", "watt": "watt", "W": "watt", "farads": "farad",
    "farad": "farad", "F": "farad", "henries": "henry", "henrys": "henry", "henry": "henry",
    "H": "henry", "hertz": "hertz", "Hz": "hertz", "seconds": "second", "second": "second",
    "s": "second", "coulombs": "coulomb", "coulomb": "coulomb", "C": "coulomb",
}
PREFIXES = {
    "pico": "pico", "nano": "nano", "micro": "micro", "milli": "milli", "kilo": "kilo",
    "mega": "mega", "p": "pico", "n": "nano", "u": "micro", "µ": "micro", "μ": "micro",
    "m": "milli", "k": "kilo", "K": "kilo", "M": "mega", "": "",
    # ponytail: "kilohm"/"megohm" read as kil+ohm / meg+ohm; a units lexicon if more appear
    "kil": "kilo", "meg": "mega",
}
_words = "|".join(sorted((b for b in BASES if len(b) > 2), key=len, reverse=True))
_symbols = "|".join(sorted((re.escape(b) for b in BASES if len(b) <= 2), key=len, reverse=True))
_alt = rf"(?i:{_words})|{_symbols}"  # "Amps" ok, but m/M and s/S stay case-sensitive
_pre = "|".join(sorted(map(re.escape, filter(None, PREFIXES)), key=len, reverse=True))
NUMBER = re.compile(r"(?<![\w.])[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
# "4.7 k ohm": one space may separate a prefix from a spelled-out unit, never from a symbol
UNIT = re.compile(
    rf"\s*-?\s*(?P<prefix>{_pre})?(?:(?<=[^\W\d_])[\s-](?=(?i:{_words})\b))?(?P<base>{_alt})(?![\w])"
)
BARE_RESISTOR = re.compile(rf"\s*-?\s*(?P<prefix>{_pre})?\s*-?\s*(?=resistor\b)")
OTHER_UNIT = re.compile(r"\s*(?P<unit>kg|g|J|N|K|k|M|cm|mm|km|m|lb|°C|degC|mph)(?![\w])")
LABEL = re.compile(r"\b([RVIPE](?:_?[A-Za-z0-9]{1,3})?)\s*(?:=|:|is|of)\s*$")

TARGET = re.compile(
    r"\b(?:calculate|find|determine|compute|solve|work out|evaluate|how much|how many|"
    r"what(?:'s|\s+is|\s+are|\s+will|\s+would)?)\b(?P<rest>[^.?!;]*)",
    re.I,
)
UNKNOWN = re.compile(
    r"(?P<R_T>(?:total(?:\s+circuit)?|equivalent|combined|effective|overall|net|"
    r"single(?:\s+equivalent)?)\s+resistance|resistance\s+(?:is\s+)?equivalent\s+to|"
    r"\bR_?(?:T|eq)\b)"
    r"|(?P<V_out>output\s+voltage|\bV_?out\b)"
    r"|(?P<I>current)|(?P<V>voltage|potential\s+difference|\bemf\b|\bdrop\b)"
    r"|(?P<R>resistance|value\s+of\s+(?:the\s+)?resistor|resistor\s+value)"
    r"|(?P<P>power|dissipat)",
    re.I,
)
TARGET_LABEL = re.compile(r"\b(?:across|through|in|of|for)\s+(?:resistor\s+)?(R_?\d{1,2})\b", re.I)
KIND_OF = {"R_T": "resistance", "V_out": "voltage", "I": "current", "V": "voltage",
           "R": "resistance", "P": "power"}
NAMES = {"voltage": "V", "current": "I", "resistance": "R", "power": "P"}

FORMULAS = {  # general form shown to the student
    "ohms_law": r"V = I R",
    "power": r"P = V I = I^{2} R = \frac{V^{2}}{R}",
    "series": r"R_T = R_1 + R_2 + \dots + R_n",
    "parallel": r"\frac{1}{R_T} = \frac{1}{R_1} + \frac{1}{R_2} + \dots + \frac{1}{R_n}",
    "voltage_divider": r"V_x = V_s \frac{R_x}{R_T}",
    "current_divider": r"I_x = I_T \frac{R_T}{R_x}",
    "kcl": r"\sum I_{\text{in}} = \sum I_{\text{out}}",
    "kvl": r"\sum E = \sum V_{\text{drop}}",
}
TITLES = {
    "ohms_law": "Ohm's law", "power": "Electrical power", "series": "Series resistance",
    "parallel": "Parallel resistance", "voltage_divider": "Voltage divider",
    "current_divider": "Current divider", "kcl": "Kirchhoff's current law",
    "kvl": "Kirchhoff's voltage law",
}


@dataclass
class Qty:
    kind: str
    number: str  # digits as written
    unit: str  # unit as written
    q: pint.Quantity
    si: sp.Rational
    label: str | None
    start: int
    end: int


class Rejected(Exception):
    def __init__(self, status: str, message: str):
        super().__init__(message)
        self.status, self.message = status, message


# --- parsing ---------------------------------------------------------------------------------


def _kind(q: pint.Quantity) -> str | None:
    return next((k for k, u in UNIT_OF.items() if q.dimensionality == ureg(u).dimensionality), None)


def parse_quantities(text: str) -> tuple[list[Qty], list[str]]:
    """Numbers with units. Returns (quantities, unit problems)."""
    text = text.replace("−", "-")
    found, problems = [], []
    for m in NUMBER.finditer(text):
        rest = text[m.end():]
        unit = UNIT.match(rest)
        if unit:
            prefix, base = unit["prefix"] or "", unit["base"]
        elif bare := BARE_RESISTOR.match(rest):  # "a 10 resistor", "a 4.7k resistor"
            prefix, base, unit = bare["prefix"] or "", "ohm", bare
        else:
            if other := OTHER_UNIT.match(rest):
                problems.append(f"'{m[0]} {other['unit']}' is not a supported electrical unit")
            continue
        base = base if base in BASES else base.lower()
        unit_name = PREFIXES[prefix] + BASES[base]
        q = ureg.Quantity(float(m[0]), unit_name)
        factor = ureg.Quantity(1, unit_name).to(BASES[base]).magnitude
        label = LABEL.search(text[: m.start()])
        found.append(Qty(
            kind=_kind(q), number=m[0], unit=f"{ureg.Unit(unit_name):~P}", q=q,
            si=sp.Rational(m[0]) * sp.Rational(repr(factor)),
            label=label[1].replace("_", "") if label else None,
            start=m.start(), end=m.end() + unit.end(),
        ))
    return found, problems


# --- routing ---------------------------------------------------------------------------------

EXPLAIN = re.compile(r"\b(explain|describe|why|define|state)\b", re.I)


STRONG = re.compile(r"\b(calculate|find|determine|compute|solve|work out|evaluate|how much)\b",
                    re.I)


def classify(question: str) -> str:
    """conceptual | formula | numerical | mixed | unsupported. Rules only, no LLM.

    A value alone ("what does a 10 kΩ resistor do?") is not a calculation: it also needs a
    calculation verb or a quantity to find."""
    qtys, problems = parse_quantities(question)
    strong, key = STRONG.search(question), _target(question)[0]
    if problems and (strong or key):
        return "numerical"  # answered with a clear unit error, never calculated
    if any(q.kind not in SUPPORTED for q in qtys):
        return "unsupported" if strong else "conceptual"
    if qtys and key:
        return "mixed" if EXPLAIN.search(question) else "numerical"
    return "formula" if re.search(r"\b(formula|equation)\b", question, re.I) else "conceptual"


# --- equation building -----------------------------------------------------------------------


def _target(question: str) -> tuple[str | None, str | None, str]:
    """(unknown key such as 'I' or 'R_T', label such as 'R2', the target phrase)."""
    matches = list(TARGET.finditer(question))
    for m in reversed(matches):  # the question part is usually last
        if u := UNKNOWN.search(m["rest"]):
            label = TARGET_LABEL.search(m["rest"])
            return u.lastgroup, label[1].replace("_", "").upper() if label else None, m["rest"]
    return None, None, ""


def _sym(name: str) -> sp.Symbol:
    m = re.fullmatch(r"([A-Z])_?(\w+)", name)
    return sp.Symbol(f"{m[1]}_{{{m[2]}}}" if m else name)


def _direction(question: str, q: Qty, words_in: str, words_out: str) -> str | None:
    """Which way a current/voltage points: the nearest cue after it in its sentence, else before."""
    sentence_end = re.search(r"[.;?!]|$", question[q.end:]).start() + q.end
    sentence_start = max(question.rfind(c, 0, q.start) for c in ".;?!") + 1
    after = question[q.end:sentence_end]
    before = question[sentence_start:q.start]
    for text, pick in ((after, 0), (before, -1)):
        cues = re.findall(rf"\b(?:{words_in})|\b(?:{words_out})", text, re.I)
        if cues:
            cue = cues[pick]
            return "in" if re.match(words_in, cue, re.I) else "out"
    return None


ONE_OF_SEVERAL = re.compile(r"\b(first|second|third|each|smaller|larger)\s+(resistor|branch)", re.I)


def _one_network(ql: str, rest: str, qtys: list[Qty], key: str, label: str | None) -> None:
    """The equations below describe a single series or a single parallel group, asked about as a
    whole (or by label). Anything else would give a wrong number that passes every check."""
    series, parallel = re.search(r"\bseries\b", ql), re.search(r"\bparallel\b", ql)
    if (series and parallel) or "ladder" in ql:
        raise Rejected("unsupported", "Combined series-parallel networks are not supported yet. "
                       "Ask about one series or one parallel group at a time.")
    wanted = KIND_OF[key]
    if wanted == "resistance":
        return
    everywhere = Counter(q.si for q in qtys if q.kind == "resistance")
    asked = Counter(q.si for q in parse_quantities(rest)[0] if q.kind == "resistance")
    by_value = any(everywhere[v] > n for v, n in asked.items())  # "across the 20 Ω resistor"
    by_label = label and not (
        "divider" in ql
        or (series and wanted == "current")  # the same in every member
        or (wanted == "voltage")  # same across parallel members; the divider rule in series
        or (wanted == "current" and parallel and {"voltage", "current"} & {q.kind for q in qtys})
    )
    if by_value or by_label or ONE_OF_SEVERAL.search(rest):
        raise Rejected("needs_clarification", "To ask about one resistor, label them (R1 = …, "
                       "R2 = …) and ask, for example, for the voltage across R2 in series or the "
                       "current through R1 in parallel.")


def build(question: str, qtys: list[Qty]):
    """-> (categories, equations, knowns {symbol: Qty}, target symbol, descriptions)."""
    ql = question.lower()
    key, label, rest = _target(question)
    if key is None:
        raise Rejected("needs_clarification",
                       "Which quantity should be calculated? For example: "
                       "'find the current' or 'calculate the total resistance'.")
    kinds = Counter(q.kind for q in qtys)
    by_kind = {k: [q for q in qtys if q.kind == k] for k in kinds}
    desc: dict[sp.Symbol, str] = {}
    knowns: dict[sp.Symbol, Qty] = {}

    def one(kind: str, name: str, text: str) -> sp.Symbol | None:
        items = by_kind.get(kind, [])
        if len(items) > 1:
            raise Rejected("needs_clarification",
                           f"The question gives {len(items)} {kind} values. Say which one belongs "
                           f"where (for example label them R1 = …, R2 = …).")
        s = _sym(name)
        desc[s] = text
        if items:
            knowns[s] = items[0]
        return s

    def resistors() -> list[sp.Symbol]:
        out = []
        for n, q in enumerate(by_kind.get("resistance", []), start=1):
            s = _sym(q.label if q.label and q.label.startswith("R") else f"R{n}")
            if s in knowns:
                raise Rejected("needs_clarification", f"{q.label} is given twice.")
            knowns[s], desc[s] = q, f"resistance {q.label or f'R{n}'}"
            out.append(s)
        return out

    if re.search(r"\bkcl\b|\bnode\b|\bjunction\b|\benter|\bleav", ql):
        if KIND_OF[key] != "current" or set(kinds) - {"current"}:
            raise Rejected("needs_clarification", "For Kirchhoff's current law give only the "
                           "branch currents and ask for the unknown current.")
        total_in, total_out = [], []
        for n, q in enumerate(by_kind.get("current", []), start=1):
            way = _direction(question, q, r"enter|into|flow(?:s|ing)? in", r"leav|exit|out")
            if way is None:
                raise Rejected("needs_clarification",
                               f"Does the {q.number} {q.unit} current enter or leave the node?")
            s = _sym(f"I{n}")
            knowns[s], desc[s] = q, f"current {'entering' if way == 'in' else 'leaving'} the node"
            (total_in if way == "in" else total_out).append(s)
        x = _sym("Ix")
        way = "in" if re.search(r"\b(enter|into)", rest, re.I) else "out"
        desc[x] = f"unknown current, taken as {'entering' if way == 'in' else 'leaving'} the node"
        (total_in if way == "in" else total_out).append(x)
        return ["kcl"], [sp.Eq(sp.Add(*total_in), sp.Add(*total_out))], knowns, x, desc

    if re.search(r"\bkvl\b|\bloop\b|\bdrops?\b", ql) and KIND_OF[key] == "voltage" and not label:
        if set(kinds) - {"voltage"}:
            raise Rejected("needs_clarification", "For Kirchhoff's voltage law give only the "
                           "source voltages and voltage drops around one loop.")
        sources, drops = [], []
        for n, q in enumerate(by_kind.get("voltage", []), start=1):
            way = _direction(question, q, r"source|supply|battery|emf", r"drop|across")
            if way is None:
                raise Rejected("needs_clarification",
                               f"Is {q.number} {q.unit} a source voltage or a voltage drop?")
            s = _sym(f"E{n}" if way == "in" else f"V{n}")
            knowns[s], desc[s] = q, "source voltage" if way == "in" else "voltage drop"
            (sources if way == "in" else drops).append(s)
        x = _sym("Vx")
        desc[x] = "unknown voltage drop"
        return ["kvl"], [sp.Eq(sp.Add(*sources), sp.Add(*drops, x))], knowns, x, desc

    n_res = kinds.get("resistance", 0)
    parallel = "parallel" in ql
    if n_res > 1:
        _one_network(ql, rest, qtys, key, label)
    if "divider" in ql and not label:
        raise Rejected("needs_clarification", "Which resistor is the output taken across? "
                       "Label the resistors (R1 = …, R2 = …) and ask e.g. 'the voltage across R2'.")
    if label and n_res >= 2 and (
        "divider" in ql or (KIND_OF[key] == "voltage" and not parallel)
        or (KIND_OF[key] == "current" and parallel and "current" in kinds)
    ):
        rs = resistors()
        rx = _sym(label)
        if rx not in knowns:
            raise Rejected("needs_clarification", f"{label} is not among the given resistors.")
        rt = _sym("RT")
        desc[rt] = "total resistance"
        if KIND_OF[key] == "voltage" and "current divider" not in ql:
            vs, vx = one("voltage", "Vs", "source voltage"), _sym(f"V{label[1:]}")
            desc[vx] = f"voltage across {label}"
            return (["voltage_divider", "series"],
                    [sp.Eq(rt, sp.Add(*rs)), sp.Eq(vx, vs * rx / rt)], knowns, vx, desc)
        if KIND_OF[key] == "current":
            it, ix = one("current", "IT", "total current"), _sym(f"I{label[1:]}")
            desc[ix] = f"current through {label}"
            eqs = [sp.Eq(1 / rt, sp.Add(*(1 / r for r in rs))), sp.Eq(ix, it * rt / rx)]
            return ["current_divider", "parallel"], eqs, knowns, ix, desc

    if parallel and label and KIND_OF[key] == "current" and "voltage" in kinds and n_res >= 1:
        rs = resistors()
        rx = _sym(label)
        v, ix = one("voltage", "V", "voltage across each branch"), _sym(f"I{label[1:]}")
        desc[ix] = f"current through {label}"
        if rx not in knowns:
            raise Rejected("needs_clarification", f"{label} is not among the given resistors.")
        return ["ohms_law"], [sp.Eq(v, ix * rx)], knowns, ix, desc

    if "series" in ql or parallel:
        if n_res < 2:
            raise Rejected("needs_clarification", "Give at least two resistor values.")
        cat = "parallel" if parallel else "series"
        # a bare "resistance" with only resistors given does not say which one is wanted
        if key == "R" and not label and not kinds.keys() - {"resistance"}:
            raise Rejected("needs_clarification", "Which resistance is wanted? Ask for the "
                           "total (equivalent) resistance, or name a resistor.")
        rs, rt = resistors(), _sym("RT")
        desc[rt] = "total (equivalent) resistance"
        eqs = [sp.Eq(rt, sp.Add(*rs)) if cat == "series"
               else sp.Eq(1 / rt, sp.Add(*(1 / r for r in rs)))]
        cats = [cat]
        if KIND_OF[key] != "resistance" or kinds.keys() - {"resistance"}:
            v = one("voltage", "V", "source voltage")
            i = one("current", "I", "total current")
            eqs.append(sp.Eq(v, i * rt))
            cats.append("ohms_law")
            if KIND_OF[key] == "power" or "power" in kinds:
                eqs.append(sp.Eq(one("power", "P", "total power"), v * i))
                cats.append("power")
        target = rt if key in ("R_T", "R") else _sym(NAMES[KIND_OF[key]])
        return cats, eqs, knowns, target, desc

    if n_res > 1:
        raise Rejected("needs_clarification", "Several resistances are given. Are they in "
                       "series or in parallel? Say so in the question.")
    v = one("voltage", "V", "voltage")
    i = one("current", "I", "current")
    r = one("resistance", "R", "resistance")
    eqs, cats = [sp.Eq(v, i * r)], ["ohms_law"]
    if KIND_OF[key] == "power" or "power" in kinds:
        eqs.insert(0, sp.Eq(one("power", "P", "power"), v * i))
        cats = ["power", "ohms_law"]
    return cats, eqs, knowns, _sym(NAMES[KIND_OF[key]]), desc


# --- solving and verification ----------------------------------------------------------------


def num_tex(x) -> str:
    x = float(x)
    if x == 0 or 1e-3 <= abs(x) < 1e6:
        return f"{x:.6g}"
    mantissa, exp = f"{x:.4e}".split("e")
    return rf"{float(mantissa):g} \times 10^{{{int(exp)}}}"


def unit_tex(unit: str) -> str:
    return r"\mathrm{" + unit.replace("Ω", r"\Omega").replace("μ", r"\mu ") + "}"


def show_tex(value, kind: str) -> str:
    number, unit = show(value, kind).split(" ", 1)
    return rf"{number}\,{unit_tex(unit)}"


def show(value, kind: str) -> str:
    q = ureg.Quantity(float(value), UNIT_OF[kind]).to_compact()
    return f"{q.magnitude:.4g} {q.units:~P}"


def _kind_of_symbol(s: sp.Symbol, knowns: dict) -> str:
    if s in knowns:
        return knowns[s].kind
    return {"R": "resistance", "V": "voltage", "E": "voltage", "I": "current",
            "P": "power"}[s.name[0]]


def solve(question: str) -> Solution:
    try:
        return _solve(question)
    except Rejected as r:
        return Solution(status=r.status, message=r.message)


def _solve(question: str) -> Solution:
    qtys, problems = parse_quantities(question)
    if problems:
        raise Rejected("invalid_units", "; ".join(problems) + ". Use V, A, Ω or W with an "
                       "optional prefix (m, µ, k, M), e.g. 4.7 kΩ.")
    unsupported = sorted({q.kind for q in qtys} - SUPPORTED)
    if unsupported:
        raise Rejected("unsupported", f"Problems involving {', '.join(unsupported)} are not "
                       "supported yet. Supported: Ohm's law, power, series and parallel "
                       "resistance, voltage and current dividers, KCL and KVL.")
    if not qtys:
        raise Rejected("needs_clarification", "No values with units were found in the question.")
    if any(q.kind == "resistance" and q.si <= 0 for q in qtys):
        raise Rejected("invalid_input", "Resistances must be greater than 0 Ω.")

    cats, eqs, knowns, target, desc = build(question, qtys)
    values = {s: q.si for s, q in knowns.items()}
    unknowns = sorted({s for e in eqs for s in e.free_symbols} - set(knowns), key=str)
    if target in knowns:
        raise Rejected("needs_clarification", "That quantity is already given in the question.")

    solutions = sp.solve(eqs, unknowns, dict=True)
    if not solutions:
        raise Rejected("inconsistent", "The given values contradict each other, or a value "
                       "leads to division by zero.")
    candidates, open_values = [], set()
    for sol in solutions:
        expr = sol.get(target, target)
        missing = expr.free_symbols - set(knowns)
        if missing:
            names = ", ".join(desc.get(s, str(s)) for s in sorted(missing, key=str))
            raise Rejected("underdetermined", f"Not enough information: also need {names}.")
        exact = {s: v.subs(values) for s, v in sol.items()}
        if loose := set().union(*(v.free_symbols for v in exact.values())):
            open_values |= loose  # another unknown stays symbolic: a value is missing
        elif all(v.is_real and v.is_finite for v in exact.values()):
            candidates.append((sol, exact))
    if len(candidates) > 1:  # e.g. I = ±sqrt(P/R): keep the physically meaningful root
        candidates = [c for c in candidates if all(v >= 0 for v in c[1].values())]
    if not candidates and open_values:
        names = ", ".join(desc.get(s, str(s)) for s in sorted(open_values, key=str))
        raise Rejected("underdetermined", f"Not enough information: also need {names}.")
    if len(candidates) != 1:
        raise Rejected("invalid_input", "No single finite result exists for these values "
                       "(check for a zero resistance or division by zero).")
    sol, exact = candidates[0]
    expr, result = sol[target], exact[target]
    kind = _kind_of_symbol(target, knowns)

    # Verification, independent of the solve.
    notes = []
    all_values = {**values, **exact}
    residuals = [sp.simplify((e.lhs - e.rhs).subs(all_values)) for e in eqs]
    mathematical = result.is_finite and all(r == 0 for r in residuals)
    if not mathematical:  # e.g. V, I and R all given but V != I R
        raise Rejected("inconsistent", "The given values contradict each other, so no result "
                       "satisfies every equation. Check the values.")
    try:
        args = sorted(expr.free_symbols, key=str)
        fn = sp.lambdify(args, expr, modules=[{"sqrt": lambda x: x**0.5}])
        dims = fn(*(knowns[a].q.to(UNIT_OF[knowns[a].kind]) for a in args))
        units = math.isclose(dims.to(UNIT_OF[kind]).magnitude, float(result), rel_tol=1e-9,
                             abs_tol=1e-15)
    except (pint.DimensionalityError, AttributeError):
        units = False
        notes.append("Dimensional check failed.")
    electrical = all(
        all_values[s] > 0 for s in all_values if _kind_of_symbol(s, knowns) == "resistance"
    )
    if "voltage_divider" in cats:
        vs = next(s for s in knowns if s.name.startswith("V_{s"))
        electrical &= abs(result) <= abs(values[vs])
    if "current_divider" in cats:
        it = next(s for s in knowns if s.name.startswith("I_{T"))
        electrical &= abs(result) <= abs(values[it])
    if not electrical:
        notes.append("The result is mathematically valid but not electrically plausible.")
    if "kcl" in cats and result < 0:
        notes.append("The negative sign means the unknown current flows the other way.")

    # Steps, as Markdown with inline LaTeX.
    steps = [
        f"Convert ${num_tex(q.number)}\\,{unit_tex(q.unit)} = {num_tex(q.si)}\\,"
        f"{unit_tex(f'{ureg.Unit(UNIT_OF[q.kind]):~P}')}$"
        for q in knowns.values()
        if q.si != sp.Rational(q.number)
    ]
    steps += [f"Use ${sp.latex(e)}$" for e in eqs]
    names = {s: num_tex(v) for s, v in values.items()}
    for s in (s for s in exact if s != target):  # intermediate results, e.g. R_T
        steps.append(f"${sp.latex(s)} = {sp.latex(sol[s], symbol_names=names)} = "
                     f"{show_tex(exact[s], _kind_of_symbol(s, knowns))}$")
    substitution = sp.latex(expr, symbol_names=names)
    steps.append(f"${sp.latex(target)} = {sp.latex(expr)} = {substitution}$")
    steps.append(f"${sp.latex(target)} = {show_tex(result, kind)}$")

    given = [
        Quantity(name=sp.latex(s), description=desc.get(s, ""), value=float(q.number),
                 unit=q.unit, si_value=float(q.si), si_unit=f"{ureg.Unit(UNIT_OF[q.kind]):~P}")
        for s, q in knowns.items()
    ]
    return Solution(
        status="success",
        problem_type=cats[0],
        categories=cats,
        message="",
        given_values=given,
        unknown_variable=f"{desc.get(target) or kind} (${sp.latex(target)}$)",
        formula=FORMULAS[cats[0]],
        equations=[sp.latex(e) for e in eqs],
        variables={sp.latex(s): d for s, d in desc.items()},
        steps=steps,
        calculation=Calculation(
            expression=substitution, result=float(result),
            unit=f"{ureg.Unit(UNIT_OF[kind]):~P}", display=show(result, kind),
        ),
        validation=Validation(mathematical=bool(mathematical), units=units,
                              electrical=bool(electrical), notes=notes),
    )
