#!/usr/bin/env python3
"""Prepare a local OCRDeskew vision review and render its explicitly selected pages."""

import argparse
import hashlib
import json
import math
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from shotgunlib import pdfops

REASONS = {"possible_handwriting", "low_ocr_confidence"}
PAGE_ID = re.compile(r"D[0-9]+-P[0-9]+")


def read_manifest(path):
    text = path.read_text(encoding="utf-8-sig")
    try:
        manifest = json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"OCRDeskew AI image-analysis manifest:\s*```json\s*\n(.*?)\n```", text, re.S)
        if not match:
            raise ValueError("Save the complete copied OCRDeskew AI prompt or its JSON manifest.")
        manifest = json.loads(match[1])
    if not isinstance(manifest, dict) or (
        manifest.get("manifest_type") != "ocrdeskew_ai_image_analysis" or manifest.get("version") != 2
    ):
        raise ValueError("Expected an OCRDeskew desktop AI manifest v2 with exact review_pages.")
    if not isinstance(manifest.get("candidates"), list):
        raise ValueError("Manifest candidates must be a list.")
    return manifest


def from_audit(path):
    """Map a direct OCRDeskew CLI audit report to the desktop review contract."""
    report = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(report, dict) or report.get("schema_version") != "ocrdeskew.cli.v1":
        raise ValueError("Expected a direct OCRDeskew CLI JSON report from OCR Audit.")
    threshold = report.get("score_threshold", 60)
    if type(threshold) not in (int, float) or not 0 <= threshold <= 100:
        raise ValueError("Invalid audit score threshold.")
    candidates = []
    for entry in report["results"]:
        if not entry.get("ok") or not entry.get("output_path"):
            continue
        result = entry.get("result") or {}
        scan = entry.get("handwriting") or {}
        handwriting = set(scan.get("pages") or [])
        scores = {row["page_index"] + 1: row.get("quality_score") for row in result.get("per_page", [])}
        low = {
            page
            for page, score in scores.items()
            if result.get("audit_status") in ("Needs OCR", "Questionable")
            and type(score) in (int, float)
            and score < threshold
        }
        pages = []
        for page in sorted(low | handwriting):
            reasons = [
                reason
                for reason, selected in (
                    ("low_ocr_confidence", page in low),
                    ("possible_handwriting", page in handwriting),
                )
                if selected
            ]
            pages.append({"page": page, "reasons": reasons, "quality_score": scores.get(page)})
        if pages:
            source = absolute_path(entry["input_path"], "input_path")
            base = absolute_path(entry["output_path"], "output_path")
            candidates.append(
                {
                    "source_path": str(source),
                    "base_pdf": str(base),
                    "review_pages": pages,
                    "page_count": scan.get("page_count"),
                    "quality": report.get("quality"),
                    "lang": report.get("lang"),
                }
            )
    return {
        "manifest_type": "ocrdeskew_ai_image_analysis",
        "version": 2,
        "output_policy": "sidecar",
        "candidates": candidates,
    }


def absolute_path(value, field):
    if not isinstance(value, str) or not Path(value).is_absolute():
        raise ValueError(f"{field} must be an absolute local path.")
    return Path(value).resolve()


def requested_pages(candidate):
    pages = candidate.get("review_pages")
    if not isinstance(pages, list):
        raise ValueError("review_pages must be a list.")
    seen = set()
    for page in pages:
        if not isinstance(page, dict):
            raise ValueError("Invalid review page.")
        number = page.get("page")
        reasons = page.get("reasons")
        if type(number) is not int or number < 1 or number in seen:
            raise ValueError("Review page numbers must be unique positive integers.")
        if (
            not isinstance(reasons, list)
            or not reasons
            or any(not isinstance(reason, str) or reason not in REASONS for reason in reasons)
        ):
            raise ValueError(f"Missing or invalid review reason for page {number}.")
        score = page.get("quality_score")
        if score is not None and (
            type(score) not in (int, float) or not math.isfinite(score) or not 0 <= score <= 100
        ):
            raise ValueError(f"Invalid OCR score for page {number}.")
        seen.add(number)
    return sorted(pages, key=lambda page: page["page"])


def digest(path):
    result = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(block)
    return result.hexdigest()


def prepare_base(source, dest, candidate):
    if not source.is_file():
        raise ValueError("Source unavailable for local OCR.")
    quality = candidate.get("quality") or "fast"
    lang = candidate.get("lang") or "eng"
    if quality not in ("fast", "balanced", "thorough"):
        raise ValueError("Unsupported local OCR quality.")
    if not isinstance(lang, str) or not re.fullmatch(r"[a-zA-Z0-9_+/-]+", lang) or lang.startswith("-"):
        raise ValueError("Invalid OCR language.")
    proc = subprocess.run(
        ["ocrdeskew", "--quality", quality, "--lang", lang, "--out", str(dest), "--json", "--", str(source)],
        capture_output=True,
        check=False,
        timeout=1800,
    )
    if proc.returncode != 0 or not dest.is_file():
        raise ValueError("Local OCR assessment failed. Run OCRDeskew locally and copy a new prompt.")
    return dest


def make_plan(manifest_path, work_dir, prepare_missing=False, audit_report=False):
    manifest = from_audit(manifest_path) if audit_report else read_manifest(manifest_path)
    candidates = []
    for index, candidate in enumerate(manifest["candidates"], 1):
        if not isinstance(candidate, dict):
            raise ValueError("Invalid manifest candidate.")
        doc_id = f"D{index:03d}"
        source = absolute_path(candidate.get("source_path"), "source_path")
        base = candidate.get("base_pdf")
        base = absolute_path(base, "base_pdf") if base is not None else None
        pages = requested_pages(candidate)
        count = candidate.get("page_count")
        if count is not None and (type(count) is not int or count < 1):
            raise ValueError("page_count must be a positive integer or null.")
        if count is not None and any(page["page"] > count for page in pages):
            raise ValueError(f"Review page out of range for {source.name}.")
        issue = None
        fingerprint = None
        try:
            if not pages:
                raise ValueError("No exact review pages were supplied. Run local OCR and copy a new prompt.")
            if base is None or not base.is_file():
                if not prepare_missing:
                    raise ValueError(
                        "No available base PDF. Use local OCR preparation before requesting consent."
                    )
                base = prepare_base(source, work_dir / f"{doc_id}-local-ocr.pdf", candidate)
            if base.suffix.lower() != ".pdf":
                raise ValueError("The base must be a PDF.")
            actual_count = pdfops.page_count(base)
            if not actual_count or (count is not None and actual_count != count):
                raise ValueError("Base PDF page count does not match the desktop handoff.")
            if any(page["page"] > actual_count for page in pages):
                raise ValueError("A requested page is outside the base PDF.")
            count = actual_count
            fingerprint = digest(base)
        except (OSError, ValueError, pdfops.PdfError, subprocess.TimeoutExpired) as exc:
            issue = str(exc)
        candidates.append(
            {
                "id": doc_id,
                "source_path": str(source),
                "base_pdf": str(base) if base else None,
                "base_sha256": fingerprint,
                "page_count": count,
                "issue": issue,
                "needs_page_assessment": candidate.get("needs_page_assessment") is True,
                "pages": [dict(page, id=f"{doc_id}-P{page['page']:04d}") for page in pages],
            }
        )
    return {"version": 1, "output_policy": manifest.get("output_policy"), "documents": candidates}


def selected_pages(plan, identifiers):
    available = {
        page["id"]: (doc, page) for doc in plan["documents"] if not doc["issue"] for page in doc["pages"]
    }
    if len(set(identifiers)) != len(identifiers):
        raise ValueError("Specify each approved page ID once.")
    for key in identifiers:
        if not PAGE_ID.fullmatch(key) or key not in available:
            raise ValueError(f"Page ID is outside the review plan or unavailable: {key}")
    return [available[key] for key in identifiers]


def render_pdf_page(pdf, number, prefix, dpi=160):
    subprocess.run(
        [
            "pdftoppm",
            "-f",
            str(number),
            "-l",
            str(number),
            "-r",
            str(dpi),
            "-cropbox",
            "-singlefile",
            "-png",
            str(pdf),
            str(prefix),
        ],
        capture_output=True,
        check=True,
        timeout=120,
    )
    return prefix.with_suffix(".png")


def render_approved(plan, identifiers, output_dir):
    selected = selected_pages(plan, identifiers)
    bases = {doc["base_pdf"]: doc["base_sha256"] for doc, _ in selected}
    output_dir.mkdir(mode=0o700, parents=False, exist_ok=False)
    with tempfile.TemporaryDirectory(dir=output_dir) as temp:
        temp = Path(temp)
        snapshots = {}
        for index, (path, fingerprint) in enumerate(bases.items(), 1):
            snapshot = temp / f"base-{index}.pdf"
            with Path(path).open("rb") as source, snapshot.open("wb") as target:
                shutil.copyfileobj(source, target)
            if digest(snapshot) != fingerprint:
                raise ValueError("A base PDF changed after the preview. Prepare a new preview and ask again.")
            snapshots[path] = snapshot
        rendered = []
        for doc, page in selected:
            image = render_pdf_page(snapshots[doc["base_pdf"]], page["page"], temp / page["id"])
            rendered.append({"id": page["id"], "image": str(output_dir / image.name)})
        for entry in rendered:
            final = Path(entry["image"])
            (temp / final.name).replace(final)
    return rendered


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    plan_cmd = sub.add_parser(
        "plan", help="Validate a copied prompt or saved manifest without rendering images."
    )
    plan_cmd.add_argument("input", type=Path)
    plan_cmd.add_argument("--work-dir", type=Path, required=True, help="New local directory for the run.")
    plan_cmd.add_argument(
        "--audit-report", action="store_true", help="Use a direct OCR Audit CLI JSON report."
    )
    plan_cmd.add_argument(
        "--prepare-missing", action="store_true", help="Run local OCR for missing base PDFs."
    )
    render_cmd = sub.add_parser("render", help="Render exactly the approved page IDs from a saved plan.")
    render_cmd.add_argument("plan", type=Path)
    render_cmd.add_argument(
        "--page", required=True, action="append", help="One user-approved page ID. Repeat as needed."
    )
    render_cmd.add_argument("--out", type=Path, required=True, help="New local image directory.")
    write_cmd = sub.add_parser("write", help="Verify and write invisible text to new PDF copies.")
    write_cmd.add_argument("plan", type=Path)
    write_cmd.add_argument("transcriptions", type=Path)
    write_cmd.add_argument("--page", required=True, action="append")
    write_cmd.add_argument("--out", type=Path, required=True)
    write_cmd.add_argument("--handwriting-approved", action="store_true")
    args = parser.parse_args()
    try:
        if args.command == "plan":
            work_dir = args.work_dir.resolve()
            work_dir.mkdir(mode=0o700, parents=False, exist_ok=False)
            plan = make_plan(args.input, work_dir, args.prepare_missing, args.audit_report)
            path = work_dir / "plan.json"
            path.write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")
            result = {"plan_path": str(path), **plan}
        else:
            plan = json.loads(args.plan.read_text(encoding="utf-8"))
            if args.command == "render":
                result = render_approved(plan, args.page, args.out.resolve())
            else:
                from ai_vision_pdf import publish_reviews, read_transcripts

                selected = selected_pages(plan, args.page)
                transcripts = read_transcripts(args.transcriptions, selected, args.handwriting_approved)
                result = publish_reviews(selected, transcripts, args.out.resolve(), digest)
        print(json.dumps(result, indent=2))
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"AI vision: {exc}\n")


if __name__ == "__main__":
    main()
