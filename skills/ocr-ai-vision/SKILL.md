---
name: ocr-ai-vision
description: Review exact pages from an OCRDeskew desktop Copy AI Prompt or saved AI manifest with Codex vision after the user approves sending those images. Use for a standalone OCRDeskew AI review.
---

# OCRDeskew AI Vision

Use a complete **Copy AI Prompt** pasted in this conversation or the path to a
saved OCRDeskew AI manifest. Ask for either if missing. This skill runs on its own.

Follow the [shared AI vision workflow](../../claude-plugin/skills/ocrdeskew/reference/ai-vision.md)
with [ai_vision.py](../../claude-plugin/skills/ocrdeskew/scripts/ai_vision.py), both
relative to this skill directory. Use an available question tool or ask directly
for both approvals. After page approval, use the host's local image viewer
(for example `view_image`) on the individual PNG paths returned by the helper.
If image attachment is unavailable, return the local review plan.
