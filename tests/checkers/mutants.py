"""Tiny registry so each test module can declare its mutants once and the
README mutation table is generated from the same data the tests run."""
from dataclasses import dataclass
from typing import Callable


@dataclass
class Mutant:
    protocol: str
    name: str
    description: str
    run: Callable          # () -> Result
    expect: str            # check name that must fire


def assert_caught(m: Mutant):
    r = m.run()
    assert m.expect in r.checks_failed(), (
        f"{m.protocol}/{m.name}: expected {m.expect!r}, got {sorted(r.checks_failed())}\n"
        + r.summary())
    return r
