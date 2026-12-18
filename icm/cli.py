"""Command line: ``icm generate``, ``icm audit``, ``icm coverage``, ``icm primer``, ``icm gallery`` and
``icm export-hub`` and ``icm release``."""

from __future__ import annotations

import argparse
import json
import sys

from .audit.contract import audit
from .config import GenConfig, load_config
from .export.mailroom import write_dataset


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="icm", description="Generate and audit synthetic insurance claim datasets.")
    sub = parser.add_subparsers(dest="command", required=True)
    gen = sub.add_parser("generate", help="generate a dataset from a config")
    gen.add_argument("--config", help="YAML config; defaults apply when omitted")
    gen.add_argument("--out", required=True, help="output directory")
    gen.add_argument("--n-claims", type=int, help="override the config's n_claims")
    gen.add_argument("--seed", type=int, help="override the config's seed")
    gen.add_argument("--renditions", help="override the config's renditions, e.g. text,pdf,png")
    gen.add_argument("--text-grade", help="override the config's text_grade: T0 (clean) to T4 (heavy)")
    gen.add_argument("--content-noise-rate", type=float, help="override the config's content_noise_rate (0 to 1)")
    gen.add_argument("--fill-noise-rate", type=float, help="override the config's fill_noise_rate (0 to 1; needs pdf)")
    gen.add_argument("--file-defect-rate", type=float,
                     help="override the config's file_defect_rate (0 to 1): conflicting, stray or duplicate attachments")
    gen.add_argument("--image-grade", help="override the config's image_grade: Q1 (born-digital) to Q5 (phone photo)")
    gal = sub.add_parser("gallery", help="build a browsable gallery of a rendered dataset")
    gal.add_argument("dataset", help="dataset directory generated with renditions text,pdf,png")
    gal.add_argument("--out", required=True, help="gallery directory")
    gal.add_argument("--pdfs", action="store_true", help="copy the PDFs and write contact_sheet.pdf")
    hub = sub.add_parser("export-hub", help="write a dataset in the Hub layout mailroom-dojo imports")
    hub.add_argument("dataset", help="dataset directory that passes icm audit")
    hub.add_argument("--out", required=True, help="Hub layout directory (manifest.txt + parquet/)")
    hub.add_argument("--bundles", action="store_true", help="export the claim packages instead of single documents")
    aud = sub.add_parser("audit", help="check a generated dataset against the mailroom contract")
    aud.add_argument("dataset", help="dataset directory")
    cov = sub.add_parser("coverage", help="what a dataset adds per class, subclass and set, and its field evidence")
    cov.add_argument("dataset", help="dataset directory")
    cov.add_argument("--baseline", help="a dojo split's assignments.jsonl, e.g. splits/runbook-v2/assignments.jsonl")
    cov.add_argument("--floor", action="append", default=[],
                     help="least documents per class/subclass cell in each set: N for every cell, or "
                          "CLASS[/SET]=N, repeated (e.g. correspondence/dev=30 --floor other=3)")
    cov.add_argument("--max-dominant", action="append", default=[],
                     help="most share one value of a label field may hold: X for every class, or CLASS=X, repeated")
    pri = sub.add_parser("primer", help="write the other-bin and attachment templates catalog and primer")
    pri.add_argument("dataset", help="dataset directory (examples come from its dev set)")
    pri.add_argument("--out", required=True, help="directory for other-templates.json, attachment-templates.json and the primer")
    gen.add_argument("--other-mail", type=int, help="override other_mail.n_matters: documents for the other bin")
    gen.add_argument("--correspondence", type=int,
                     help="override correspondence_mail.n_matters: correspondence threads, all nine subclasses")
    rel = sub.add_parser("release", help="capture a dataset release, or verify one by regenerating it")
    rel_sub = rel.add_subparsers(dest="release_command", required=True)
    rb = rel_sub.add_parser("build", help="generate, audit and hash a release from a committed generator")
    rb.add_argument("config", help="the release's YAML config")
    rb.add_argument("--out", required=True, help="empty directory for the dataset, release.json and the card")
    rb.add_argument("--name", help="release name; defaults to the config's dataset_name")
    rb.add_argument("--record", help="also write release.json, config.yaml and the card here, e.g. releases/NAME")
    rb.add_argument("--dojo", help="mailroom-dojo checkout to validate against (needs pyarrow)")
    rb.add_argument("--allow-dirty", action="store_true",
                    help="build from uncommitted generator changes (recorded; the release is then not reproducible)")
    rb.add_argument("--licence", help="SPDX identifier of the data's licence, e.g. CC-BY-4.0 (default: none granted)")
    rv = rel_sub.add_parser("verify", help="regenerate a release (or check a copy) and compare every hash")
    rv.add_argument("release", help="release.json")
    rv.add_argument("--data", help="check this copy of the dataset instead of regenerating it")
    rv.add_argument("--renders", action="store_true", help="also regenerate and compare the PDFs (same Chromium)")
    rv.add_argument("--work", help="empty directory to regenerate into (default: a temporary one, removed)")
    rp = rel_sub.add_parser("pack", help="write a built release as reproducible data and renders archives")
    rp.add_argument("release_dir", help="the directory build wrote (the dataset with its release.json)")
    rp.add_argument("--dest", required=True, help="directory for the two .tar.gz archives and SHA256SUMS")
    rp.add_argument("--data-only", action="store_true", help="write (and check) the data archive only")
    hs = rel_sub.add_parser("hub-stage", help="write the Hugging Face Hub folder for a whole, verified release")
    hs.add_argument("release_dir", help="the whole release (data and renders), as build wrote it or its archives unpack")
    hs.add_argument("--out", required=True, help="empty directory for the Hub folder")
    hs.add_argument("--repo", required=True, help="the Hub dataset repository it is for, owner/name")
    hs.add_argument("--record", help="the committed release.json the set must carry, e.g. releases/NAME/release.json")
    hs.add_argument("--source-url", help="the generator repository's URL, for the card")
    hp = rel_sub.add_parser("hub-push", help="upload a staged Hub folder, tag it and check every file back")
    hp.add_argument("stage", help="the folder hub-stage wrote")
    hp.add_argument("--repo", required=True, help="the Hub dataset repository, owner/name")
    hp.add_argument("--public", action="store_true",
                    help="create the repository public (default: private; an existing one keeps its visibility)")
    args = parser.parse_args(argv)

    if args.command == "release":
        from . import release

        try:
            if args.release_command == "build":
                built = release.build(args.config, args.out, name=args.name, allow_dirty=args.allow_dirty,
                                      dojo=args.dojo, record=args.record, licence=args.licence)
                print(json.dumps({k: built[k] for k in ("name", "licence", "data_digest", "render_digest", "bytes",
                                                         "counts", "validated_against")}, indent=2))
                return 0
            if args.release_command == "pack":
                print(json.dumps(release.pack(args.release_dir, args.dest, renders=not args.data_only), indent=2))
                return 0
            if args.release_command == "hub-stage":
                from . import release_hub

                print(json.dumps(release_hub.stage(args.release_dir, args.out, repo_id=args.repo, record=args.record,
                                                   source_url=args.source_url), indent=2))
                return 0
            if args.release_command == "hub-push":
                from . import release_hub

                report = release_hub.push(args.stage, args.repo, public=args.public)
            else:
                report = release.verify(args.release, data=args.data, renders=args.renders, work=args.work)
        except release.ReleaseError as e:
            print(f"icm release: {e}", file=sys.stderr)
            return 1
        print(json.dumps(report, indent=2))
        return 0 if report["ok"] else 1

    if args.command == "generate":
        cfg = load_config(args.config) if args.config else GenConfig()
        renditions = args.renditions.split(",") if args.renditions else None
        overrides = {k: v for k, v in (("n_claims", args.n_claims), ("seed", args.seed),
                                         ("renditions", renditions), ("text_grade", args.text_grade),
                                         ("image_grade", args.image_grade),
                                         ("content_noise_rate", args.content_noise_rate),
                                         ("fill_noise_rate", args.fill_noise_rate),
                                         ("file_defect_rate", args.file_defect_rate))
                     if v is not None}
        if args.other_mail is not None:
            overrides["other_mail"] = {**(cfg.other_mail.model_dump() if cfg.other_mail else {}), "n_matters": args.other_mail}
        if args.correspondence is not None:
            overrides["correspondence_mail"] = {
                **(cfg.correspondence_mail.model_dump() if cfg.correspondence_mail else {}),
                "n_matters": args.correspondence}
        cfg = GenConfig.model_validate({**cfg.model_dump(), **overrides})
        manifest = write_dataset(cfg, args.out)
        print(json.dumps({"out": args.out, "files": {k: v["rows"] for k, v in manifest["files"].items()},
                          "splits": manifest["splits"]}, indent=2))
        return 0

    if args.command == "gallery":
        from .gallery.build import build_gallery

        print(json.dumps(build_gallery(args.dataset, args.out, include_pdfs=args.pdfs), indent=2))
        return 0

    if args.command == "export-hub":
        from .export.hub import export_hub

        print(json.dumps(export_hub(args.dataset, args.out, bundles=args.bundles), indent=2))
        return 0

    if args.command == "primer":
        from .primer import build_primer

        print(json.dumps(build_primer(args.dataset, args.out), indent=2))
        return 0

    if args.command == "coverage":
        from .audit.balance import coverage, parse_floors

        try:
            floor = parse_floors(args.floor) if args.floor else 0
            ceiling = parse_floors(args.max_dominant, float) if args.max_dominant else None
        except ValueError as e:
            parser.error(f"coverage: {e}")
        report = coverage(args.dataset, args.baseline, floor=floor, max_dominant=ceiling)
        print(json.dumps(report, indent=2))
        return 1 if report["failures"] else 0

    findings = audit(args.dataset)
    for finding in findings[:50]:
        print(finding)
    print(f"{len(findings)} finding(s)")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
