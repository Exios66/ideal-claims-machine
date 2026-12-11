"""Drive ideal-claims-machine end to end, headless, and print a short digest.

Run from the repository root with the project's venv:

    .venv/bin/python .claude/skills/run-ideal-claims-machine/driver.py smoke
    .venv/bin/python .claude/skills/run-ideal-claims-machine/driver.py render --grade Q3
    .venv/bin/python .claude/skills/run-ideal-claims-machine/driver.py gallery --search CR26

smoke    generate the smoke set twice and compare (determinism), audit it, export the Hub layout
         (documents and packages).
render   generate a few claims as text, PDF and page images at a scan grade; print the page paths
         to look at (Q1 is born-digital; Q2 to Q5 need the tesseract binary).
gallery  build the browsable gallery from the rendered set, screenshot it, type into its search
         box and screenshot again; print the claim-file count before and after and any page error.

Everything goes under --out (default out/run-skill, which git ignores). Exit 0 only when every
step worked.
"""

from __future__ import annotations

import argparse
import filecmp
import json
import shutil
import subprocess
import sys
from pathlib import Path

ICM = Path(".venv/bin/icm")


def icm(*args: str) -> dict | str:
    """Run the CLI; fail loudly with its stderr; return its JSON output when it prints JSON."""
    result = subprocess.run([str(ICM), *args], capture_output=True, text=True, check=False)
    if result.returncode != 0:
        sys.exit(f"icm {' '.join(args)} exited {result.returncode}:\n{result.stdout[-2000:]}{result.stderr[-2000:]}")
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError:
        return result.stdout.strip()


def same_tree(a: Path, b: Path) -> list[str]:
    """Paths that differ between two output trees (empty: byte-identical)."""
    diffs: list[str] = []

    def walk(cmp: filecmp.dircmp, prefix: str) -> None:
        diffs.extend(prefix + n for n in cmp.left_only + cmp.right_only + cmp.funny_files)
        _, mismatch, errors = filecmp.cmpfiles(cmp.left, cmp.right, cmp.common_files, shallow=False)
        diffs.extend(prefix + n for n in mismatch + errors)
        for name, sub in cmp.subdirs.items():
            walk(sub, f"{prefix}{name}/")

    walk(filecmp.dircmp(a, b), "")
    return diffs


def smoke(out: Path, n_claims: int | None) -> dict:
    extra = ["--n-claims", str(n_claims)] if n_claims else []
    runs = []
    for side in ("a", "b"):
        target = out / f"smoke-{side}"
        shutil.rmtree(target, ignore_errors=True)
        runs.append(icm("generate", "--config", "configs/smoke.yaml", *extra, "--out", str(target)))
    differing = same_tree(out / "smoke-a", out / "smoke-b")
    audit = icm("audit", str(out / "smoke-a"))
    for name, flags in (("hub", []), ("hub-packages", ["--bundles"])):
        shutil.rmtree(out / name, ignore_errors=True)
        icm("export-hub", str(out / "smoke-a"), *flags, "--out", str(out / name))
    return {
        "files": runs[0]["files"],
        "splits": runs[0]["splits"],
        "deterministic": not differing,
        "differing_paths": differing[:10],
        "audit": audit,
        "hub_shards": sorted(str(p.relative_to(out)) for p in (out / "hub").rglob("*.parquet")),
        "package_shards": sorted(str(p.relative_to(out)) for p in (out / "hub-packages").rglob("*.parquet")),
        "ok": not differing and audit.endswith("0 finding(s)"),
    }


def render(out: Path, grade: str, n_claims: int) -> dict:
    if grade != "Q1" and not shutil.which("tesseract"):
        sys.exit("scan grades Q2-Q5 need the tesseract binary: apt-get install -y tesseract-ocr")
    target = out / f"render-{grade}"
    shutil.rmtree(target, ignore_errors=True)
    icm("generate", "--config", "configs/smoke.yaml", "--n-claims", str(n_claims),
        "--renditions", "text,pdf,png", "--image-grade", grade, "--out", str(target))
    pages = sorted(target.glob(f"pages/*/{grade}/*.png"))
    pdfs = sorted(target.glob("pdf/*.pdf"))
    audit = icm("audit", str(target))
    return {
        "dataset": str(target),
        "pdfs": len(pdfs),
        "page_images": len(pages),
        "look_at": [str(p) for p in pages[:3]],
        "audit": audit,
        "ok": bool(pages) and bool(pdfs) and audit.endswith("0 finding(s)"),
    }


def gallery(out: Path, search: str) -> dict:
    rendered = out / "render-Q1"
    if not (rendered / "renditions.jsonl").exists():
        render(out, "Q1", 2)
    site = out / "gallery"
    shutil.rmtree(site, ignore_errors=True)
    icm("gallery", str(rendered), "--out", str(site), "--pdfs")

    from playwright.sync_api import sync_playwright  # the render extra

    errors: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto((site / "index.html").resolve().as_uri())
        page.wait_for_load_state("networkidle")
        before = page.locator("#count").inner_text()
        page.screenshot(path=str(out / "gallery.png"))
        page.fill("#fQ", search)
        page.wait_for_timeout(300)
        after = page.locator("#count").inner_text()
        page.screenshot(path=str(out / "gallery-search.png"))
        browser.close()
    return {
        "gallery": str(site / "index.html"),
        "count_before": before,
        f"count_after_search_{search!r}": after,
        "screenshots": [str(out / "gallery.png"), str(out / "gallery-search.png")],
        "page_errors": errors,
        "ok": not errors and before != "",
    }


def main() -> int:
    if not ICM.exists():
        sys.exit("run from the repository root after: python3 -m venv .venv && .venv/bin/pip install -e '.[dev,hub,render]'")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", default="out/run-skill", type=Path)
    sub = parser.add_subparsers(dest="command", required=True)
    sm = sub.add_parser("smoke")
    sm.add_argument("--n-claims", type=int)
    rd = sub.add_parser("render")
    rd.add_argument("--grade", default="Q1", choices=["Q1", "Q2", "Q3", "Q4", "Q5"])
    rd.add_argument("--n-claims", type=int, default=2)
    ga = sub.add_parser("gallery")
    ga.add_argument("--search", default="CR26")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    if args.command == "smoke":
        digest = smoke(args.out, args.n_claims)
    elif args.command == "render":
        digest = render(args.out, args.grade, args.n_claims)
    else:
        digest = gallery(args.out, args.search)
    print(json.dumps(digest, indent=2))
    return 0 if digest["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
