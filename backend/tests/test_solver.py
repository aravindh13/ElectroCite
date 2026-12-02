"""Deterministic solver: every case in eval/numerical.json, plus edge cases. No models."""

import json
import math
from pathlib import Path

import pytest

from app.solver import classify, parse_quantities, solve

CASES = json.loads((Path(__file__).parents[1] / "eval" / "numerical.json").read_text("utf-8"))


@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
def test_numerical_eval_case(case):
    assert classify(case["question"]) == case["route"]
    if "status" not in case:
        return
    s = solve(case["question"])
    assert s.status == case["status"], s.message
    if s.status == "success":
        assert s.problem_type == case["category"]
        assert math.isclose(s.calculation.result, case["answer"], rel_tol=1e-6)
        assert s.calculation.unit == case["unit"]
        assert s.verified and s.steps and s.equations
    else:
        assert s.message and s.calculation is None  # never a number without a valid solve


def test_units_are_parsed_and_converted():
    qs, problems = parse_quantities("4.7 kΩ, 10-ohm, 20V, 3 mA, 50 µA, 2 uA, -1.5e-3 W, 2 Amps")
    assert not problems
    assert [(q.kind, float(q.si)) for q in qs] == [
        ("resistance", 4700), ("resistance", 10), ("voltage", 20), ("current", 0.003),
        ("current", 5e-5), ("current", 2e-6), ("power", -0.0015), ("current", 2),
    ]


def test_part_numbers_and_section_numbers_are_not_quantities():
    assert parse_quantities("the 2N3904 in section 3.5 with R1 and 10 resistors") == ([], [])


def test_missing_unit_only_when_unambiguous():
    assert solve("Find the current through a 4.7k resistor with 9.4 V").calculation.result == 0.002
    assert solve("Find the current through a 4.7 K with 9.4 V").status == "invalid_units"


def test_student_text_is_never_evaluated():
    s = solve("__import__('os').system('echo hacked') find the current through 10 Ω with 5 V")
    assert s.status == "success" and s.calculation.result == 0.5


def test_steps_show_conversion_substitution_and_result():
    s = solve("A 12 V source drives 100 Ω and 2.2 kΩ in series. Calculate the current.")
    text = "\n".join(s.steps)
    assert r"2.2\,\mathrm{k\Omega} = 2200" in text  # conversion
    assert r"\frac{12}{100 + 2200}" in text  # substitution
    assert "R_{T} = 100 + 2200" in text  # intermediate result
    assert s.calculation.display == "5.217 mA"


def test_inconsistent_values_are_reported():
    s = solve("A 10 Ω resistor carries 2 A with 5 V across it. Find the power.")
    assert s.status == "inconsistent"


def test_validation_flags_are_independent():
    s = solve("Find the current through a 10 ohm resistor connected to a 20V supply.")
    assert (s.validation.mathematical, s.validation.units, s.validation.electrical) == (
        True, True, True,
    )


# Phase 4.1: unit spellings, resistance wording and specific failure statuses


@pytest.mark.parametrize("written", [
    "4.7 kΩ", "4.7 kohm", "4.7 k ohm", "4.7 kilo ohm", "4.7 kilo-ohm", "4.7 kilohm",
    "4700 ohm", "4.7 kOhms",
])
def test_kilo_ohm_spellings(written):
    qs, problems = parse_quantities(f"a {written} load")
    assert not problems and [(q.kind, float(q.si)) for q in qs] == [("resistance", 4700)]


@pytest.mark.parametrize(("written", "ohms"), [
    ("4.7 mΩ", 0.0047), ("4.7 m ohm", 0.0047), ("4.7 milliohm", 0.0047), ("4.7 MΩ", 4.7e6),
    ("4.7 M ohm", 4.7e6), ("4.7 megohm", 4.7e6), ("4.7 mega ohms", 4.7e6), ("4.7 Ω", 4.7),
])
def test_milli_and_mega_are_not_confused(written, ohms):
    qs, problems = parse_quantities(f"a {written} load")
    assert not problems and float(qs[0].si) == pytest.approx(ohms)


def test_a_spaced_prefix_needs_a_spelled_out_unit():
    qs, problems = parse_quantities("a 5 m wire")
    assert not qs and "not a supported electrical unit" in problems[0]


@pytest.mark.parametrize("asked", [
    "What is the total resistance?", "What is the overall resistance?",
    "What is the equivalent resistance?", "Find the combined resistance.",
    "What is the single equivalent resistance?", "What is the total circuit resistance?",
    "What single resistance is equivalent to this network?",
])
def test_wordings_of_total_resistance(asked):
    s = solve(f"220 Ω and 330 Ω are in series. {asked}")
    assert s.status == "success", s.message
    assert s.calculation.result == 550 and s.problem_type == "series"


@pytest.mark.parametrize(("question", "status"), [
    ("What is the resistance of 10 Ω and 20 Ω in series?", "needs_clarification"),
    ("What is the combined resistance of 10 Ω and 20 Ω?", "needs_clarification"),
    ("R1 = 10 Ω and R2 = 20 Ω are in series. Find the current.", "underdetermined"),
    ("Find the current through a 10 Ω resistor.", "underdetermined"),
    ("Find the current through a 10 Ω resistor with 5 kg across it.", "invalid_units"),
    ("Find the time constant of 10 Ω and 5 µF.", "unsupported"),
    ("Find the total resistance of -10 Ω and 20 Ω in series.", "invalid_input"),
    ("A 10 Ω resistor carries 2 A with 5 V across it. Find the power.", "inconsistent"),
])
def test_failures_have_specific_statuses(question, status):
    s = solve(question)
    assert s.status == status, s.message
    assert s.message and s.calculation is None


# Phase 5 finding: these used to return a "verified" wrong number


@pytest.mark.parametrize(("question", "status"), [
    ("50 Ω and 30 Ω are in series, in parallel with 240 Ω. Find the equivalent resistance.",
     "unsupported"),
    ("A 12 V source feeds 10 Ω in series with 20 Ω and 30 Ω in parallel. Find the current.",
     "unsupported"),
    ("10 Ω and 20 Ω are in parallel across 30 V. Find the current through the 20 Ω resistor.",
     "needs_clarification"),
    ("10 Ω and 20 Ω are in series across 30 V. Find the power dissipated by the 10 Ω resistor.",
     "needs_clarification"),
    ("10 Ω and 20 Ω are in series with 2 A. What is the voltage across the 20 Ω resistor?",
     "needs_clarification"),
    ("R1 = 10 Ω and R2 = 20 Ω are in series across 30 V. Find the power in R2.",
     "needs_clarification"),
    ("10 Ω and 20 Ω are in series across 30 V. Find the voltage across the second resistor.",
     "needs_clarification"),
])
def test_questions_the_equations_do_not_describe_are_refused(question, status):
    s = solve(question)
    assert s.status == status and s.calculation is None, s.message


@pytest.mark.parametrize(("question", "result"), [
    ("Find the voltage across 10 Ω and 20 Ω in series with 2 A.", 60),
    ("100 Ω and 100 Ω are in parallel. Find the equivalent resistance.", 50),
    ("R1 = 10 Ω and R2 = 20 Ω are in series across 30 V. Find the current through R2.", 1),
    ("R1 = 10 Ω and R2 = 20 Ω are in parallel across 30 V. Find the current through R2.", 1.5),
])
def test_whole_group_and_labelled_questions_still_solve(question, result):
    s = solve(question)
    assert s.status == "success" and s.calculation.result == pytest.approx(result), s.message
