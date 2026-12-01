import importlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pypdf import PdfReader, PdfWriter
from test_plugin import ROOT, make_pdf

ai_vision = importlib.import_module("ai_vision")
ai_vision_pdf = importlib.import_module("ai_vision_pdf")


class AiVisionTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.source = self.root / "source.pdf"
        self.base = self.root / "source-deskewed-2.pdf"
        make_pdf(self.source, width=100, pages=3)
        make_pdf(self.base, width=350, pages=3)
        self.manifest = {
            "manifest_type": "ocrdeskew_ai_image_analysis",
            "version": 2,
            "output_policy": "sidecar",
            "candidates": [
                {
                    "source_path": str(self.source),
                    "base_pdf": str(self.base),
                    "page_count": 3,
                    "review_pages": [
                        {
                            "page": 2,
                            "reasons": ["low_ocr_confidence", "possible_handwriting"],
                            "quality_score": 22,
                        },
                        {"page": 3, "reasons": ["possible_handwriting"], "quality_score": 96},
                    ],
                }
            ],
        }

    def write_json(self, name, payload):
        path = self.root / name
        path.write_text(json.dumps(payload), encoding="utf-8")
        return path

    def plan(self):
        return ai_vision.make_plan(self.write_json("input.json", self.manifest), self.root)

    def test_copied_gui_prompt_starts_standalone_and_keeps_exact_repaired_pdf(self):
        prompt = self.root / "prompt.txt"
        prompt.write_text(
            "Prepare an OCRDeskew image review.\n\nOCRDeskew AI image-analysis manifest:\n"
            f"```json\n{json.dumps(self.manifest)}\n```\n",
            encoding="utf-8",
        )
        script = ROOT / "claude-plugin/skills/ocrdeskew/scripts/ai_vision.py"
        completed = subprocess.run(
            [sys.executable, str(script), "plan", str(prompt), "--work-dir", str(self.root / "run")],
            check=True,
            capture_output=True,
            text=True,
        )
        output = json.loads(completed.stdout)
        document = output["documents"][0]
        self.assertEqual(document["base_pdf"], str(self.base))
        self.assertIsNone(document["issue"])
        self.assertEqual([page["page"] for page in document["pages"]], [2, 3])
        self.assertEqual([p.name for p in (self.root / "run").iterdir()], ["plan.json"])

    def test_missing_base_is_locally_repaired_only_when_requested(self):
        self.manifest["candidates"][0]["base_pdf"] = None
        self.assertTrue(self.plan()["documents"][0]["issue"])
        with patch.object(ai_vision, "prepare_base", return_value=self.base) as repair:
            payload = ai_vision.make_plan(self.root / "input.json", self.root, prepare_missing=True)
        repair.assert_called_once()
        self.assertEqual(payload["documents"][0]["base_pdf"], str(self.base))

    def test_empty_explicit_scope_stays_unavailable(self):
        self.manifest["candidates"][0]["review_pages"] = []
        plan = self.plan()
        self.assertIn("No exact review pages", plan["documents"][0]["issue"])
        with self.assertRaisesRegex(ValueError, "outside the review plan"):
            ai_vision.render_approved(plan, ["D001-P0001"], self.root / "images")

    def test_audit_offer_maps_cli_scores_and_handwriting_to_the_exact_pages(self):
        report = self.write_json(
            "audit.json",
            {
                "schema_version": "ocrdeskew.cli.v1",
                "score_threshold": 60,
                "results": [
                    {
                        "ok": True,
                        "input_path": str(self.source),
                        "output_path": str(self.base),
                        "result": {
                            "audit_status": "Needs OCR",
                            "per_page": [
                                {"page_index": 0, "quality_score": 60},
                                {"page_index": 1, "quality_score": 22},
                                {"page_index": 2, "quality_score": 96},
                            ],
                        },
                        "handwriting": {"status": "complete", "pages": [2, 3], "page_count": 3},
                    }
                ],
            },
        )
        plan = ai_vision.make_plan(report, self.root, audit_report=True)
        document = plan["documents"][0]
        self.assertEqual(document["base_pdf"], str(self.base))
        self.assertEqual(
            document["pages"],
            [
                {
                    "id": "D001-P0002",
                    "page": 2,
                    "quality_score": 22,
                    "reasons": ["low_ocr_confidence", "possible_handwriting"],
                },
                {"id": "D001-P0003", "page": 3, "quality_score": 96, "reasons": ["possible_handwriting"]},
            ],
        )

    def test_changed_base_requires_new_preview(self):
        plan = self.plan()
        make_pdf(self.base, width=600, pages=3)
        with patch.object(ai_vision, "render_pdf_page") as render:
            with self.assertRaisesRegex(ValueError, "changed"):
                ai_vision.render_approved(plan, ["D001-P0002"], self.root / "images")
        render.assert_not_called()

    @unittest.skipUnless(shutil.which("pdftoppm"), "needs Poppler")
    def test_render_only_approved_page_and_write_verified_pdf_after_second_approval(self):
        writer = PdfWriter(clone_from=self.base)
        writer.pages[1].rotate(270)
        writer.write(self.base)
        original = self.base.read_bytes()
        plan = self.plan()
        images = ai_vision.render_approved(plan, ["D001-P0002"], self.root / "images")
        self.assertEqual(len(images), 1)
        self.assertEqual([p.name for p in (self.root / "images").iterdir()], ["D001-P0002.png"])
        selected = ai_vision.selected_pages(plan, ["D001-P0002"])
        transcript = self.write_json(
            "notes.json",
            {
                "pages": {
                    "D001-P0002": [
                        {"kind": "handwriting", "text": "Call 202 tomorrow", "bbox": [0.3, 0.4, 0.8, 0.5]},
                    ]
                }
            },
        )
        with self.assertRaisesRegex(ValueError, "separate approval"):
            ai_vision_pdf.read_transcripts(transcript, selected, False)
        notes = ai_vision_pdf.read_transcripts(transcript, selected, True)
        result = ai_vision_pdf.publish_reviews(selected, notes, self.root / "copies", ai_vision.digest)[0]
        pages = PdfReader(result["output_pdf"]).pages
        self.assertEqual(len(pages), 3)
        self.assertIn("Call 202 tomorrow", pages[1].extract_text())
        self.assertEqual(pages[1].rotation, 270)
        self.assertEqual(pages[0].extract_text(), "")
        self.assertEqual(pages[2].extract_text(), "")
        self.assertEqual(self.base.read_bytes(), original)

    def test_transcription_cannot_add_unapproved_pages(self):
        selected = ai_vision.selected_pages(self.plan(), ["D001-P0002"])
        transcript = self.write_json("notes.json", {"pages": {"D001-P0003": []}})
        with self.assertRaisesRegex(ValueError, "Unexpected transcription page"):
            ai_vision_pdf.read_transcripts(transcript, selected, True)


if __name__ == "__main__":
    unittest.main()
