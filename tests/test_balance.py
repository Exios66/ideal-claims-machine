"""The balance set (stack 15): ``configs/mailroom-balance.yaml`` fills the corpus's correspondence
gaps at 30 / 40 / 40 documents per subclass (dev / calibration / held-out), gives the other bin
and its hard positives every set, and keeps every correspondence label field under a 0.9
dominant share; ``icm coverage`` checks floors and ceilings per class and set."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import pytest

from icm.audit.balance import coverage, floor_of, parse_floors
from icm.audit.contract import audit
from icm.classes.registry import CORRESPONDENCE_SUBCLASSES
from icm.config import load_config
from icm.export.mailroom import write_dataset

CONFIG = Path(__file__).parent.parent / "configs" / "mailroom-balance.yaml"
FLOORS = {"correspondence/dev": 30, "correspondence/calibration": 40, "correspondence/heldout": 40, "other": 1}


@pytest.fixture(scope="module")
def balance(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("balance")
    write_dataset(load_config(CONFIG), out)
    return out


def test_the_balance_set_audits_clean(balance):
    assert audit(balance) == []


def test_every_correspondence_subclass_meets_its_floor_in_every_set(balance):
    report = coverage(balance, floor=FLOORS, max_dominant={"correspondence": 0.9})
    assert report["failures"] == []
    cells = Counter()
    for c in report["cells"]:
        cells[(c["doc_class"], c["subclass"], c["set"])] = c["generated"]
    for sub in CORRESPONDENCE_SUBCLASSES:
        assert [cells[("correspondence", sub, s)] >= f for s, f in
                (("dev", 30), ("calibration", 40), ("heldout", 40))] == [True] * 3, sub
    # the corpus's gaps: urgency no longer one value's, demand amounts valued
    fields = report["evidence"]["correspondence"]
    assert fields["urgency"]["dominant"] < 0.6 and fields["demand_amount"]["valued"] > 0.15


def test_the_other_bin_and_its_hard_positives_are_in_every_set(balance):
    import json

    groups = Counter()
    ext = [json.loads(line) for line in (balance / "extended.jsonl").read_text().splitlines()]
    for row in ext:
        if row.get("stream") == "other":
            groups[(row["expectations"].get("calibration_group"), row["set"])] += 1
    for s in ("dev", "calibration", "heldout"):
        assert groups[("must_be_other", s)] >= 90 and groups[("must_not_be_other", s)] >= 30, (s, groups)
        assert groups[("boundary_pair", s)] >= 15
    # the DFE's foreign documents and the panning seeds, in every set
    others = Counter((json.loads(line)["calibration_group"], json.loads(line)["set"])
                     for line in (balance / "other_bin.jsonl").read_text().splitlines())
    for s in ("dev", "calibration", "heldout"):
        assert others[("foreign_document", s)] >= 10 and others[("panning_seed", s)] >= 30, (s, others)


def test_floors_and_ceilings_per_class_and_set():
    assert parse_floors(["30"]) == 30
    floors = parse_floors(["correspondence/dev=30", "correspondence=40", "*/heldout=5"])
    assert floor_of(floors, "correspondence", "dev") == 30
    assert floor_of(floors, "correspondence", "heldout") == 40
    assert floor_of(floors, "other", "heldout") == 5
    assert floor_of(floors, "other", "dev") == 0
    assert floor_of(7, "other", "dev") == 7
    assert parse_floors(["correspondence=0.9"], float) == {"correspondence": 0.9}
    with pytest.raises(ValueError):
        parse_floors(["=3"])


def test_a_ceiling_binds_only_the_classes_it_names(balance):
    # other.reclaim_class is "none" on every true other document, by design
    assert any(f.startswith("other.reclaim_class") for f in coverage(balance, max_dominant=0.9)["failures"])
    assert coverage(balance, max_dominant={"correspondence": 0.9})["failures"] == []


@pytest.mark.parametrize("spec, kind", [(["nan"], float), (["1.5"], float), (["-0.1"], float),
                                        (["correspondence=nan"], float), (["inf"], float),
                                        (["-3"], int), (["other=-1"], int), (["2.5"], int)])
def test_impossible_floors_and_ceilings_are_refused(spec, kind):
    with pytest.raises(ValueError):
        parse_floors(spec, kind)


@pytest.mark.parametrize("limits", [{"max_dominant": float("nan")}, {"max_dominant": 1.5},
                                    {"max_dominant": {"correspondence": -0.1}}, {"floor": -3},
                                    {"floor": {"other": -1}}])
def test_coverage_refuses_impossible_limits(balance, limits):
    with pytest.raises(ValueError):
        coverage(balance, **limits)


def test_the_cli_refuses_a_nan_ceiling(balance, capsys):
    from icm.cli import main

    with pytest.raises(SystemExit) as exit_:
        main(["coverage", str(balance), "--max-dominant", "nan"])
    assert exit_.value.code == 2 and "ceiling" in capsys.readouterr().err
