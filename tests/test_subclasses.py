"""Stack 21, task 1: every subclass is a line, and the medical reference makes unusable identifiers."""

from __future__ import annotations

import hashlib
import random
import re
import tempfile
from pathlib import Path

import pytest
import yaml
from icm.config import GenConfig
from icm.export.mailroom import write_dataset
from icm.schema import contract
from icm.world import medical
from icm.world import reference as ref

ROOT = Path(__file__).resolve().parents[1]


def test_every_line_has_a_subclass():
    assert set(contract.SUBCLASS_BY_LINE) == set(ref.LINES)
    assert {contract.subclass_for(k) for k in ref.LINES} == set(contract.KNOWN_SUBCLASSES) | set(contract.NEW_SUBCLASSES)


def test_cms_lines_map_to_their_source_table():
    for key, line in ref.LINES.items():
        assert (contract.subclass_for(key) in contract.CMS_SOURCE_TABLES) == bool(line.cms_table)
        if line.cms_table:
            assert contract.subclass_for(key) == line.cms_table and line.claim_type == "health"
            assert key != line.cms_table and not line.base_documents and not line.excluded
    assert set(ref.CLAIM_FILE_LINES) == {k for k, line in ref.LINES.items() if not line.cms_table}
    assert len(ref.LINES) == 12 and len(ref.CLAIM_FILE_LINES) == 8


def test_existing_lines_keep_their_order():
    assert list(ref.LINES)[:6] == ["auto", "property", "liability", "workers_comp", "life", "travel"]


def test_health_lines_are_claim_files_with_medical_items():
    for key in ("health_professional", "health_institutional"):
        line = ref.LINES[key]
        assert line.claim_type == "health" and line.base_documents == ("claim_form", "medical_bill")
        assert line.cms_table == "" and len(line.covered) == 2 and len(line.excluded) == 2
        assert all(len(p.descriptions) == 2 for p in (*line.covered, *line.excluded))
        assert {i for p in (*line.covered, *line.excluded) for i, _, _ in p.items} <= ref.MEDICAL_ITEMS
        assert ref.OPTIONAL_DOCUMENTS[key] == (("physician_report", 0.3, None),)


def test_claim_level_roles_include_the_medicare_record():
    assert "claim_record" in contract.CLAIM_LEVEL_ROLES


def test_code_sets():
    assert len(medical.ICD9) >= 30 and {"42830", "3882", "E9323", "V5869"} <= set(medical.ICD9)
    assert all("." not in c for c in medical.ICD9)
    assert len(medical.ICD10) >= 20 and {"E11.9", "I10"} <= set(medical.ICD10)
    assert len(medical.HCPCS) >= 25 and {"99213", "99214", "85025", "93005", "J2405"} <= {c for c, _ in medical.HCPCS}
    assert len(medical.MS_DRG) >= 15 and {"261", "291", "871"} <= set(medical.MS_DRG)
    assert medical.DRUGS


@pytest.mark.parametrize("seed", range(200))
def test_npis_can_never_be_real(seed):
    n = medical.npi(random.Random(seed))
    assert re.fullmatch(r"\d{10}", n) and not medical.npi_is_valid(n)


def test_npi_luhn_check_knows_a_valid_number():
    assert medical.npi_is_valid("1234567893")  # CMS's published example
    assert not medical.npi_is_valid("1234567894")


def test_identifier_shapes():
    r = random.Random(1)
    for _ in range(50):
        assert re.fullmatch(r"00000\d{6}", medical.ndc(r))
        assert re.fullmatch(r"\d{4}[A-Z]{2}", medical.facility_id(r))
        assert re.fullmatch(r"[0-9A-F]{16}", medical.beneficiary_id(r))


def test_existing_configs_are_unchanged():
    """Adding lines never moves a draw: 40 claims of samples.yaml and phase3.yaml, text rendition,
    hash to the values recorded on the stack's base commit (every file but manifest.json)."""
    recorded = dict(line.split("  ", 1)[::-1] for line in (ROOT / "tests/data/samples40.sha256").read_text().splitlines())
    seen: dict[str, str] = {}
    for name in ("samples", "phase3"):
        raw = yaml.safe_load((ROOT / "configs" / f"{name}.yaml").read_text())
        raw.update(n_claims=40, renditions=["text"])
        raw.pop("require_coverage", None)
        with tempfile.TemporaryDirectory() as d:
            write_dataset(GenConfig.model_validate(raw), d)
            for p in sorted(Path(d).rglob("*")):
                if p.is_file() and p.name != "manifest.json":
                    seen[f"{name}/{p.relative_to(d)}"] = hashlib.sha256(p.read_bytes()).hexdigest()
    assert seen == recorded


def test_phase3_120_is_unchanged():
    """The same, 120 claims of phase3.yaml: byte-identical to the stack's base commit (also a check.sh step)."""
    recorded = dict(line.split("  ", 1)[::-1] for line in (ROOT / "tests/data/phase3-120.sha256").read_text().splitlines())
    raw = yaml.safe_load((ROOT / "configs/phase3.yaml").read_text())
    raw.update(n_claims=120, renditions=["text"])
    raw.pop("require_coverage", None)
    seen: dict[str, str] = {}
    with tempfile.TemporaryDirectory() as d:
        write_dataset(GenConfig.model_validate(raw), d)
        for p in sorted(Path(d).rglob("*")):
            if p.is_file() and p.name != "manifest.json":
                seen[f"phase3/{p.relative_to(d)}"] = hashlib.sha256(p.read_bytes()).hexdigest()
    assert seen == recorded
