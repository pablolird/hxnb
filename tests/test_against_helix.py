"""Check that the engine does the same thing as the real Helix.

Sequences come from the fuzzer, limited to cases which do not depend on Helix's cursor
going past the final newline. Run ``fuzz_against_helix.py`` to look for new differences.
"""

from __future__ import annotations

import random

import pytest
from fuzz_against_helix import EDITS, MOTIONS, PAIRS, SELECTIONS, TEXTS, compare
from helix_driver import HX

pytestmark = pytest.mark.skipif(not HX, reason="Helix is not installed")

# These remove Helix's final newline, or open a prompt when used with the wrong text
FRAGILE = (
    ["m", "r", "(", "["],
    ["J"],
    ["r", "z"],
    ["f", "ret"],
    ["A-."],
    ["X"],
    ["%"],
    ["[", " "],
    ["]", " "],
)
STEPS = [x for x in MOTIONS + SELECTIONS + PAIRS + EDITS if x not in FRAGILE and x[-1] != "x"]


@pytest.mark.parametrize("step", STEPS, ids=" ".join)
def test_same_as_helix(step: list[str]) -> None:
    rng = random.Random(" ".join(step))
    for text in TEXTS[:4]:
        before = [rng.choice(MOTIONS[:26]) for _ in range(rng.randint(1, 3))]
        for _, steps, expected, actual in compare((text, [*before, step])):
            assert actual == expected, (text, steps)
