---
description: Audit PDFs for missing or unreliable searchable text without repairing them
argument-hint: [file or folder] (blank to be asked)
---

# OCR Audit

Report the state of the text layer in the documents at `$ARGUMENTS`. **Read-only** — repair nothing.

Use this before committing a large batch to a slow `thorough` run, or to answer "is this production actually searchable?"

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

1. Confirm the paths exist. Name any that do not and stop.
2. Run `scripts/unlock.py scan` to find restricted PDFs. An encrypted file cannot be assessed and is a finding in its own right.
3. Run `scripts/shotgun.py plan` to report the batch size, page count, how it would be parallelized and the worker count this machine supports. This writes nothing.
4. For a text-layer assessment, run `ocrdeskew --quality fast --json` against an output directory in the scratchpad, never over the sources, and save the raw JSON locally. Return only metadata such as each result's `audit_status`, `word_count` and `quality_score` to the assistant. Set the handwriting flag according to the chosen scope below. Explain that the copies are for assessment.
5. Report:
   - Files with **no usable text layer** — these need OCR.
   - Files with a **low-confidence** layer (`quality_score` well under the rest of the batch) — these are the candidates for `thorough`.
   - Files that are **restricted** — these need `/ocr-unlock` first.
   - Files that look **fine** — leave them alone; re-OCR gains nothing and costs time.
6. Recommend a plan: which files to run at which quality, and roughly what it will cost in wall-clock time based on the worker count `plan` reported.

Offer `/ocr-batch` for a production repair. Follow the AI Vision handoff only for an opted-in audit.

## AI Vision follow-up for opted-in audits

With **Standard audit**, omit `--check-handwriting`, skip the AI Vision plan,
and finish with the local report and repair recommendation.

With **Audit with AI Vision follow-up**, use the steps below. Save the assessment CLI JSON locally and keep the scratch PDFs for the
handoff. Use absolute input and output paths. Include `--check-handwriting`
when the installed CLI advertises it in `--help`. On older versions, report
that local handwriting detection was unavailable. Keep OCR text and page
images out of model-facing tool output.

Use the shared AI Vision workflow at ${CLAUDE_PLUGIN_ROOT}/skills/ocrdeskew/reference/ai-vision.md.
Run its `plan` command with `--audit-report`. If the plan has eligible pages,
use its first approval question as the offer to run AI Vision. Name
low-confidence text and possible handwriting when present, list the exact
pages, and include the warning at the bottom. The user's approval of those
pages and the named provider also approves the first vision pass. Continue the
shared workflow, including its separate handwriting question and warning if
the image review confirms handwriting. If declined, conclude the local audit.
