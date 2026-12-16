"""A PDF's text layer reads back as its doc_text: a page pdfium misreads is redrawn with another
per-document skin choice (``icm.render.to_pdf.draw_legibly``). Found when the release build of the
balance set, rendered, failed its audit on two of about five thousand pages."""

from __future__ import annotations

from pathlib import Path

import pytest
from icm import splits
from icm.config import load_config
from icm.render.skins import Skin, pick_skin, redraws
from icm.render.to_pdf import draw_legibly

SKIN = Skin(accent="#6b2f1f", tint="#f7ece8", mark="diamond", house_font="serif", letterhead="split",
            form_style="boxed", heading_style="rule", density="compact")
RELEASE = Path(__file__).resolve().parents[1] / "releases" / "ideal-claims-mailroom-v1" / "config.yaml"


def test_redraws_start_with_the_skin_and_keep_the_carriers_identity():
    variants = list(redraws(SKIN))
    assert variants[0] == SKIN and variants[1].density == "regular" and len(set(variants)) == len(variants) == 8
    identity = {(v.accent, v.tint, v.mark, v.house_font, v.letterhead) for v in variants}
    assert identity == {("#6b2f1f", "#f7ece8", "diamond", "serif", "split")}


def test_a_misread_page_is_redrawn_until_it_reads_back():
    drawn = []

    def draw(skin):
        drawn.append(skin)
        return skin.density.encode()

    def read(pdf):  # the compact page reads one character per line; the regular one reads right
        return ["S\r\nu\r\nb"] if pdf == b"compact" else ["Sub ject"]

    pdf, skin = draw_legibly(draw, SKIN, "Sub ject", read=read)
    assert (pdf, skin.density) == (b"regular", "regular") and drawn == list(redraws(SKIN))[:2]
    # A page that reads back is drawn once, with its own skin.
    drawn.clear()
    assert draw_legibly(draw, SKIN, "S u b", read=lambda pdf: ["S u b"]) == (b"compact", SKIN)
    assert drawn == [SKIN]


def test_a_page_no_redraw_can_fix_keeps_its_first_drawing_for_the_audit_to_report():
    pdf, skin = draw_legibly(lambda s: s.density.encode() + s.form_style.encode(), SKIN, "words",
                             read=lambda pdf: ["sdrow"])
    assert (pdf, skin) == (b"compactboxed", SKIN)


def test_the_page_the_release_build_found_now_reads_back():
    sync = pytest.importorskip("playwright.sync_api", reason="no Playwright")
    from icm.mail.correspondence import generate_correspondence
    from icm.mail.other import generate_other
    from icm.render.to_pdf import PdfRenderer, pdf_text

    try:
        with sync.sync_playwright() as pw:
            pw.chromium.launch().close()
    except Exception:  # noqa: BLE001 - any launch failure means no browser
        pytest.skip("no Chromium for Playwright")
    cfg = load_config(RELEASE)
    # The release build also found correspondence matter 432's meeting request; its tone sentence is
    # now the kickoff context's, the page reads back at once, and a scan of the release's 1100
    # correspondence matters finds no other misread, so that page is no longer a regression case.
    wanted = {("other", 145, "blank_or_illegible")}
    found = []
    for matters in (generate_correspondence(cfg), generate_other(cfg)):
        for matter in matters:
            for doc in matter.documents:
                if (matter.stream, matter.index, doc.layout.doc_kind) in wanted:
                    found.append((matter, doc))
    assert len(found) == 1
    with PdfRenderer() as renderer:
        for matter, doc in found:
            heldout = splits.set_of_stream(cfg, matter.stream, matter.index) == splits.HELDOUT
            skin = pick_skin(cfg.seed, doc.layout.issuer or matter.matter_id, f"{matter.stream}-{matter.index}",
                             doc.layout.doc_kind, heldout=heldout)
            words = doc.label.doc_text.split()
            first = renderer.render(doc.layout, skin, doc.fill)
            assert " ".join(pdf_text(first)).split() != words  # the misread the audit found
            pdf, used = draw_legibly(lambda s, d=doc: renderer.render(d.layout, s, d.fill), skin, doc.label.doc_text)
            assert " ".join(pdf_text(pdf)).split() == words and used != skin
