"""Write verified, invisible vision transcriptions into new PDF copies."""

import hashlib
import json
import math
import re
import shutil
import subprocess
import tempfile
from pathlib import Path


def read_transcripts(path, selected, handwriting_approved):
    payload = json.loads(path.read_text(encoding="utf-8"))
    allowed = {page["id"]: page for _, page in selected}
    if not isinstance(payload, dict) or not isinstance(payload.get("pages"), dict):
        raise ValueError("Expected a transcription object with a pages map.")
    notes_by_page = payload["pages"]
    for key, notes in notes_by_page.items():
        if key not in allowed or not isinstance(notes, list):
            raise ValueError(f"Unexpected transcription page: {key}")
        for note in notes:
            if not isinstance(note, dict):
                raise ValueError(f"Invalid transcription on {key}.")
            kind = note.get("kind")
            if kind == "handwriting":
                if not handwriting_approved:
                    raise ValueError("Handwriting transcription requires separate approval.")
            elif kind != "printed" or "low_ocr_confidence" not in allowed[key]["reasons"]:
                raise ValueError(f"Printed transcription is outside scope on {key}.")
            box = note.get("bbox")
            if (
                not isinstance(box, list)
                or len(box) != 4
                or not all(
                    type(value) in (float, int) and math.isfinite(value) and 0 <= value <= 1 for value in box
                )
                or not (box[0] < box[2] and box[1] < box[3])
            ):
                raise ValueError(f"Invalid transcription box on {key}.")
            text = note.get("text")
            if not isinstance(text, str) or not text.strip() or len(text) > 2000:
                raise ValueError(f"Invalid transcription text on {key}.")
    return notes_by_page


def write_overlay(page, notes):
    from pypdf.generic import (
        DecodedStreamObject,
        DictionaryObject,
        NameObject,
        RectangleObject,
    )

    rotation = int(page.rotation) % 360
    box = page.cropbox
    width, height = float(box.width), float(box.height)
    left, bottom = float(box.left), float(box.bottom)
    display_width, display_height = (height, width) if rotation in (90, 270) else (width, height)
    matrix = {
        0: (1, 0, 0, 1, left, bottom),
        90: (0, 1, -1, 0, left + width, bottom),
        180: (-1, 0, 0, -1, left + width, bottom + height),
        270: (0, -1, 1, 0, left, bottom + height),
    }.get(rotation)
    if matrix is None:
        raise ValueError(f"Unsupported PDF rotation: {rotation}")
    contents = page.get_contents()
    original = contents.get_data() if contents is not None else b""
    resources = DictionaryObject()
    resources.update(page.get("/Resources", DictionaryObject()).get_object())
    fonts = DictionaryObject()
    fonts.update(resources.get("/Font", DictionaryObject()).get_object())
    name = "/OCRDeskewVision"
    while name in fonts:
        name += "X"
    fonts[NameObject(name)] = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
            NameObject("/Encoding"): NameObject("/WinAnsiEncoding"),
        }
    )
    resources[NameObject("/Font")] = fonts
    page[NameObject("/Resources")] = resources
    # Preserve the effective crop and keep the existing page geometry and graphics intact.
    page.cropbox = RectangleObject(box)
    ops = ["q", " ".join(f"{value:.6f}" for value in matrix) + " cm"]
    expected = []
    existing = normalize(page.extract_text() or "")
    index_only = []
    for note in notes:
        x0, y0, x1, y1 = note["bbox"]
        normalized = normalize(note["text"])
        if normalized and f" {normalized} " in f" {existing} ":
            continue
        try:
            lines = [
                (line.strip(), line.strip().encode("cp1252"))
                for line in note["text"].splitlines()
                if line.strip()
            ]
        except UnicodeEncodeError:
            index_only.append(note["text"])
            continue
        line_height = (y1 - y0) * display_height / len(lines)
        font_size = min(18, line_height * 0.72)
        box_width = (x1 - x0) * display_width
        ops.extend(["BT", "3 Tr", f"{name} {font_size:.6f} Tf"])
        for index, (text, encoded) in enumerate(lines, 1):
            scale = min(100, 100 * box_width / (font_size * len(encoded)))
            x = x0 * display_width
            y = (1 - y0) * display_height - line_height * (index - 0.2)
            ops.extend([f"{scale:.6f} Tz", f"1 0 0 1 {x:.6f} {y:.6f} Tm", f"<{encoded.hex()}> Tj"])
            expected.append(text)
        ops.append("ET")
    ops.append("Q")
    if expected:
        combined = DecodedStreamObject()
        combined.set_data(b"q\n" + original + b"\nQ\n" + ("\n".join(ops) + "\n").encode("ascii"))
        page.replace_contents(combined)
    return expected, index_only


def normalize(text):
    return " ".join(re.findall(r"\w+", text.casefold()))


def rendered_hash(pdf, number, prefix):
    subprocess.run(
        [
            "pdftoppm",
            "-f",
            str(number),
            "-l",
            str(number),
            "-r",
            "100",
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
    return hashlib.sha256(prefix.with_suffix(".png").read_bytes()).digest()


def publish_reviews(selected, notes_by_page, output_dir, digest):
    from pypdf import PdfReader, PdfWriter

    by_document = {}
    for doc, page in selected:
        if notes_by_page.get(page["id"]):
            by_document.setdefault(doc["id"], (doc, []))[1].append(page)
    output_dir.mkdir(mode=0o700, exist_ok=False)
    results = []
    for doc, pages in by_document.values():
        base = Path(doc["base_pdf"])
        with tempfile.TemporaryDirectory(dir=output_dir) as work:
            work = Path(work)
            snapshot = work / "base.pdf"
            shutil.copyfile(base, snapshot)
            if digest(snapshot) != doc["base_sha256"]:
                raise ValueError(f"The PDF changed after review: {base.name}.")
            reader = PdfReader(snapshot)
            writer = PdfWriter(clone_from=reader)
            expected = {}
            index_only = []
            for page in pages:
                number = page["page"]
                text, skipped = write_overlay(writer.pages[number - 1], notes_by_page[page["id"]])
                if text:
                    expected[number] = text
                if skipped:
                    index_only.append(page["id"])
            result = {"document": doc["id"], "output_pdf": None, "index_only_pages": index_only}
            if expected:
                staged = work / "reviewed.pdf"
                writer.write(staged)
                check = PdfReader(staged)
                if len(check.pages) != len(reader.pages):
                    raise ValueError(f"Verification changed the page count for {base.name}.")
                for number, texts in expected.items():
                    searchable = f" {normalize(check.pages[number - 1].extract_text() or '')} "
                    if any(f" {normalize(text)} " not in searchable for text in texts if normalize(text)):
                        raise ValueError(
                            f"Transcription could not be verified on page {number} of {base.name}."
                        )
                    if rendered_hash(snapshot, number, work / "before") != rendered_hash(
                        staged, number, work / "after"
                    ):
                        raise ValueError(f"Visible rendering changed on page {number} of {base.name}.")
                final = output_dir / f"{doc['id']}-{base.stem}-ai-reviewed.pdf"
                staged.replace(final)
                result["output_pdf"] = str(final)
            results.append(result)
    return results
