"""Temporary mutation probe — proves the NUMBER_PATTERN guard is load-bearing.

The JS engine uses ``/^[0-9]+$/.test(text)``, a *full-string* match. A faithful
Python mirror of ``.test`` is ``pattern.fullmatch(text)``, which enforces the end
of string regardless of the ``$`` in the body — so behaviour tests alone cannot
detect a lost anchor in the JS text. The *static literal* guard is what protects
the shipped file, and this probe proves it fires.

The file is mutated and restored inside each test, with a self-check that the
mutation really was applied.

CALC-7 note: ``reduce`` now validates ``currentEntry`` with the *signed*
pattern, because a subtraction can display ``-7`` and that result must be able
to start the next calculation. ``NUMBER_PATTERN`` is still the anchored
literal-and-unsigned gate used by ``appendDigit`` and pinned by the static
guards, and the anchored ``NUMBER_PATTERN`` declaration below is unchanged
(``tests/test_calc6_mutation_probe.py`` keys on that exact text).

CALC-7 review round 2: the ``currentEntry`` guard is now located with a
*regex* over the ``reduce`` body (the same approach as
``test_addition_round2_verification.py``) instead of an exact multi-line
literal. A literal target breaks on the next re-indentation of the engine, which
would make the probe fail on a pristine tree; the regex pins the guard's
*shape* (the signed value pattern and the ``return state`` escape hatch) rather
than one particular layout.
"""

from __future__ import annotations

import importlib
import re

import pytest

import test_addition_round2_verification as guard
import test_addition_operation as shipped

ENGINE_PATH = (
    guard.Path(__file__).resolve().parent.parent
    / "app"
    / "static"
    / "js"
    / "calculator-engine.js"
)

ANCHORED = "var NUMBER_PATTERN = /^[0-9]+$/;"
UNANCHORED = "var NUMBER_PATTERN = /^[0-9]+/;"
# CALC-7: the value guard in `reduce` uses the signed pattern so a signed
# result (-7) is a legal state from which the next calculation can start.
CURRENT_ENTRY_GUARD_PATTERN = re.compile(
    r"""if\s*\(
          \s*typeof\s+state\.currentEntry\s*!==\s*"string"\s*\|\|
          \s*!SIGNED_PATTERN\.test\(\s*state\.currentEntry\s*\)
        \s*\)\s*\{\s*
          return\s+state;\s*
        \}""",
    re.DOTALL | re.VERBOSE,
)


def _current_entry_guard(text: str) -> str:
    """Return the ``currentEntry`` guard block as it appears in ``text``."""
    match = CURRENT_ENTRY_GUARD_PATTERN.search(text)
    assert match is not None, (
        "currentEntry guard not found in calculator-engine.js — the guard shape "
        "changed or the signed value pattern is no longer used"
    )
    return match.group(0)


def _mutated(original: str, old: str, new: str) -> str:
    assert old in original, f"mutation target not found: {old!r}"
    mutant = original.replace(old, new)
    assert mutant != original, "mutation was a no-op"
    return mutant


def _static_guard_hits(text: str) -> bool:
    """The exact assertion used by the shipped suite, applied to ``text``."""
    return bool(
        re.search(
            r"NUMBER_PATTERN\s*=\s*" + re.escape(shipped.EXPECTED_NUMBER_SOURCE),
            text,
        )
    )


def test_unanchored_number_pattern_fails_the_static_guard() -> None:
    """Dropping ``$`` must be caught by the literal-source assertion."""
    original = ENGINE_PATH.read_text(encoding="utf-8")
    mutant = _mutated(original, ANCHORED, UNANCHORED)

    try:
        ENGINE_PATH.write_text(mutant, encoding="utf-8")
        assert ENGINE_PATH.read_text(encoding="utf-8") == mutant, "mutation not applied"

        assert _static_guard_hits(mutant) is False, (
            "static guard did not detect the missing anchor"
        )

        # The executable extractor, reloaded, parses the mutant text as expected.
        importlib.reload(guard)
        assert guard._extract_pattern("NUMBER_PATTERN").pattern == "^[0-9]+"
    finally:
        ENGINE_PATH.write_text(original, encoding="utf-8")
        importlib.reload(guard)

    restored = ENGINE_PATH.read_text(encoding="utf-8")
    assert restored == original, "engine not restored"
    assert _static_guard_hits(restored) is True, "static guard rejects the shipped engine"
    assert guard._extract_pattern("NUMBER_PATTERN").pattern == "^[0-9]+$"


@pytest.mark.parametrize(
    "variant",
    [
        "var NUMBER_PATTERN = /^[0-9]+/;",  # lost trailing anchor
        "var NUMBER_PATTERN = /[0-9]+$/;",  # lost leading anchor
        "var NUMBER_PATTERN = /[0-9]+/;",  # lost both anchors
        "var NUMBER_PATTERN = /^[0-9]*$/;",  # allows empty string
    ],
)
def test_static_guard_rejects_every_weakened_variant(variant: str) -> None:
    """Any weakening of the anchored pattern must fail the literal guard."""
    assert _static_guard_hits(variant) is False, f"guard accepted {variant!r}"


def test_fullmatch_semantics_are_why_the_static_guard_is_required() -> None:
    """Documents the limitation the static guard compensates for.

    ``fullmatch`` (the faithful mirror of the engine's ``.test`` usage) rejects
    ``""`` even without the ``$``, so a lost anchor is invisible to behaviour
    tests. Prefix semantics is where trailing junk would slip through.
    """
    without_end_anchor = re.compile("^[0-9]+")

    assert without_end_anchor.fullmatch("") is None
    assert without_end_anchor.fullmatch("12abc") is None
    assert without_end_anchor.match("12abc") is not None


def test_current_entry_validation_removal_fails_the_static_guard() -> None:
    """Removing the value guard from ``reduce`` must be detected."""
    original = ENGINE_PATH.read_text(encoding="utf-8")
    mutant = _mutated(original, _current_entry_guard(original), "")

    try:
        ENGINE_PATH.write_text(mutant, encoding="utf-8")
        assert ENGINE_PATH.read_text(encoding="utf-8") == mutant, "mutation not applied"
        importlib.reload(guard)

        with pytest.raises(AssertionError):
            guard.test_engine_guards_current_entry_with_the_value_pattern()
    finally:
        ENGINE_PATH.write_text(original, encoding="utf-8")
        importlib.reload(guard)

    assert ENGINE_PATH.read_text(encoding="utf-8") == original, "engine not restored"


def test_engine_is_pristine_after_probes() -> None:
    """Guards the workspace: the probes never leave a mutated engine behind."""
    text = ENGINE_PATH.read_text(encoding="utf-8")

    assert ANCHORED in text
    assert _current_entry_guard(text) in text
