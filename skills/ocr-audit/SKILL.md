---
name: ocr-audit
description: Assess a local folder's searchable PDF text and OCR readiness without changing originals. Use before choosing an OCRDeskew repair batch; assessment may create temporary copies.
---

# OCR Audit

Read `../ocrdeskew/SKILL.md` for helper locations and CLI validation. This audit
does not change source files. It can run fast OCR into temporary scratch copies
to assess text; explain that it is not a zero-processing metadata-only scan.

The assistant starts local OCRDeskew commands. Only the local tools read the
documents during OCR; the assistant receives status metadata such as file
names, page counts, and OCR scores. Save raw CLI reports locally and return
only the needed metadata from the terminal. Keep PDFs, page images, and
extracted text out of the AI conversation. Any AI Vision follow-up requires
separate approval for the exact pages and provider.

## Choose the audit scope

Before running any audit commands, offer **Standard audit** (default) or
**Audit with AI Vision follow-up**. Explain that Standard audit checks the OCR
quality locally. The follow-up option also checks for possible handwriting
locally and can offer AI Vision afterward. Wait for the user’s choice before
starting, unless they already gave an explicit scope choice for this run. A
plain audit request does not opt in. Remember the choice only for this run.

The follow-up opt-in is for local assessment. Ask separately before sharing
any page images with a cloud-based AI model.

## Steps

1. Confirm the input paths and requested folder recursion.
2. Run `unlock.py scan` to identify restricted PDFs; report them as findings,
   without unlocking or changing them.
3. Run `shotgun.py plan` to report file/page counts, workers, and planned splits.
4. For text assessment, enumerate unencrypted supported input files. Run the
   plain `ocrdeskew` CLI at `--quality fast --json`, with `--out` pointing at a
   fresh scratch directory outside the input folder. Set the handwriting flag
   according to the chosen scope below. Save JSON reports locally;
   read only `ok`, `error`, `audit_status`, `word_count`, and `quality_score`
   into the model context. Do not print extracted text or overwrite originals.
5. Classify files with missing, weak, or usable text, plus restricted/unreadable
   files. State which conclusions are based on fast OCR assessment.
6. Recommend a repair plan. Follow the AI Vision handoff only for an opted-in
   audit. Start a production repair job separately when requested. Keep assessment outputs separate from
   repaired deliverables. Remove only scratch files you created when no longer
   needed; leave source files and pre-existing outputs alone.

## AI Vision follow-up for opted-in audits

With **Standard audit**, omit `--check-handwriting`, skip the AI Vision plan,
and finish with the local report and repair recommendation.

With **Audit with AI Vision follow-up**, use the steps below. Save the assessment CLI JSON locally and keep the scratch PDFs for the
handoff. Use absolute input and output paths. Include `--check-handwriting`
when the installed CLI advertises it in `--help`. On older versions, report
that local handwriting detection was unavailable. Keep OCR text and page
images out of model-facing tool output.

Use the shared AI Vision workflow at ../../claude-plugin/skills/ocrdeskew/reference/ai-vision.md, relative to this skill directory.
Run its `plan` command with `--audit-report`. If the plan has eligible pages,
use its first approval question as the offer to run AI Vision. Name
low-confidence text and possible handwriting when present, list the exact
pages, and include the warning at the bottom. The user's approval of those
pages and the named provider also approves the first vision pass. Continue the
shared workflow, including its separate handwriting question and warning if
the image review confirms handwriting. If declined, conclude the local audit.
