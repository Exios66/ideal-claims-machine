"""CMS Medicare records: one record per claim, labelled the way the dataset labels its CMS rows."""

import re

import pytest
from icm.config import GenConfig
from icm.generate import generate, generate_claim
from icm.world import cms, medical

CMS = {"medicare_carrier": "carrier", "medicare_inpatient": "inpatient",
       "medicare_outpatient": "outpatient", "medicare_pde": "pde"}
DESCRIPTION = {
    "carrier": r"Physician/supplier professional services \d{4}-\d\d-\d\d to \d{4}-\d\d-\d\d; diagnoses \(ICD-9\): "
               r"[0-9EV]+(, [0-9EV]+)*; \d billed service lines\.",
    "outpatient": r"Outpatient facility services on \d{4}-\d\d-\d\d; diagnoses \(ICD-9\): .+; services \(HCPCS\): .+\.",
    "inpatient": r"Inpatient hospital stay from \S+ to \S+ \(\d+ covered days\), MS-DRG \d{3}\. "
                 r"Principal diagnoses \(ICD-9\): .+\.",
    "pde": r"Pharmacy fill of prescription drug product NDC 00000\d{6} \((30|90)\.0 units, (30|90)-day supply\) on \S+\.",
}
DOC_REF = r"provider NPI \d{10}|NDC 00000\d{6}|facility provider \d{4}[A-Z]{2}|HCPCS detail \(\d+ codes\)"


@pytest.mark.parametrize("lob,table", CMS.items())
def test_cms_record_matches_the_dataset_shape(lob, table):
    for gen in generate(GenConfig(n_claims=30, seed=5, lob_weights={lob: 1})):
        [doc] = gen.documents
        v = {k: f.value for k, f in doc.fields.items()}
        assert (doc.group_role, v["insurer"], v["claim_type"], v["intent"], v["coverage_determination"]) == (
            "claim_record", "CMS Medicare", "health", "claim_data_record", "approved")
        assert re.fullmatch(cms.CLAIM_PREFIX[table] + r"\d{12}", v["claim_number"])
        assert re.fullmatch(r"[0-9A-F]{16}", v["policy_number"])
        assert re.fullmatch(r"[A-Z]+, [A-Z]+", v["insured_party"])
        assert "2008-01-01" <= v["date_of_loss"] <= v["date_filed"] <= "2009-12-31"
        assert v["claimed_amount"] > 0 and (v["claimed_amount"] * 100) % 1000 == 0
        assert re.fullmatch(DESCRIPTION[table], v["damages_description"])
        assert v["supporting_documents"] and all(re.fullmatch(DOC_REF, s) for s in v["supporting_documents"])
        assert all(not medical.npi_is_valid(s.split()[-1]) for s in v["supporting_documents"] if "NPI" in s)
        assert 1 <= len(v["keywords"]) <= 8 and all(k in doc.doc_text for k in v["keywords"])
        for f in ("adjuster", "denial_reasons", "claim_checklist"):
            assert doc.fields[f].presence == "schema_documented_absence"
        for name in ("claim_number", "policy_number", "insured_party", "insurer", "date_of_loss", "date_filed",
                     "damages_description", "claimed_amount"):
            assert doc.fields[name].as_printed, name
            for text in doc.fields[name].as_printed:
                assert text in doc.doc_text
        assert gen.decision.determination == "approved" and gen.defect is None and gen.file_defect is None
        assert "Form CMS" not in doc.doc_text


def test_cms_documents_are_the_tables_documents():
    for lob, table in CMS.items():
        gen = generate_claim(GenConfig(n_claims=3, seed=2, lob_weights={lob: 1}), 1)
        kind = "part_d_statement" if table == "pde" else "medicare_summary_notice"
        assert gen.documents[0].doc_kind == kind
        assert ("Part D" in gen.documents[0].doc_text) == (table == "pde")


def test_cms_claim_numbers_never_collide():
    seen = set()
    for lob in CMS:
        cfg = GenConfig(n_claims=500, seed=1, lob_weights={lob: 1})
        for index in range(500):
            seen.add(generate_claim(cfg, index).claim.claim_number)
    assert len(seen) == 2000


def test_a_cms_line_with_defects_on_does_not_raise_or_shift_other_claims():
    kw = {"n_claims": 40, "seed": 3, "defect_rate": 1.0, "file_defect_rate": 0.5, "foreign_document_rate": 1.0}
    mixed = GenConfig(lob_weights={"auto": 1, "medicare_carrier": 1, "medicare_pde": 1}, **kw)
    only = GenConfig(lob_weights={"auto": 1}, **kw)
    gens = list(generate(mixed))
    assert {g.claim.lob for g in gens} == {"auto", "medicare_carrier", "medicare_pde"}
    assert all(g.defect is None and g.file_defect is None for g in gens if g.claim.lob != "auto")
    assert all(g.defect is not None for g in gens if g.claim.lob == "auto")
    for index, gen in enumerate(gens):
        if gen.claim.lob != "auto":
            continue
        alone = generate_claim(only, index)
        assert gen.claim.model_dump() == alone.claim.model_dump()
        assert [d.doc_text for d in gen.documents] == [d.doc_text for d in alone.documents]
