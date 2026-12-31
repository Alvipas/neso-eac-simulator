"""Published validation sets are frozen, and every offer in them is a valid one."""
import hashlib
import json
import sys
from datetime import date
from pathlib import Path

import pytest

from eac.engine.schema import Basket

EXPERIMENTS = Path(__file__).parent.parent / "experiments"
sys.path.insert(0, str(EXPERIMENTS))
from offers import baskets  # noqa: E402

FROZEN = {"v1": "23ceaae71de6bac3053cad8d9e3226bdd25e450f6400db192791c2f43b2e49ec",
          "v2": "5effa553013399950b5203f183ba9d18f73f57391c8521dbbdd02f6d839bb6ef"}


@pytest.mark.parametrize("version", FROZEN)
def test_the_set_has_not_changed(version):
    text = (EXPERIMENTS / "sets" / f"{version}.json").read_text(encoding="utf-8")
    assert hashlib.sha256(text.encode()).hexdigest() == FROZEN[version], "write a new version instead"


@pytest.mark.parametrize("version", FROZEN)
def test_every_case_is_valid_and_has_a_reference(version):
    data = json.loads((EXPERIMENTS / "sets" / f"{version}.json").read_text(encoding="utf-8"))
    ref = json.loads((EXPERIMENTS / "sets" / f"{version}-reference.json").read_text(encoding="utf-8"))
    for offer in data["offers"]:
        made = [Basket.model_validate(b) for b in baskets(offer, date.fromisoformat(offer["day"]))]
        assert sum((b.end - b.start).total_seconds() for b in made) == 3600 * offer["hours"] * len({b.service for b in made})
    assert set(ref["offers"]) == {o["id"] for o in data["offers"]}
    assert set(ref["units"]) == {u["id"] for u in data["units"]}


@pytest.mark.parametrize("version", FROZEN)
def test_no_day_is_in_both_halves(version):
    data = json.loads((EXPERIMENTS / "sets" / f"{version}.json").read_text(encoding="utf-8"))
    half = {}
    for c in data["offers"] + data["units"]:
        assert half.setdefault((c["market"], c["day"]), c["half"]) == c["half"]
    assert sorted(half.values()) == {"v1": ["test"] * 5 + ["tune"] * 5, "v2": ["test"] * 8}[version]
