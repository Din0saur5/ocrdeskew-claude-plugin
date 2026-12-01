---
description: Review the exact pages from OCRDeskew Copy AI Prompt using Claude image analysis
argument-hint: [paste Copy AI Prompt here | path to saved AI manifest]
disable-model-invocation: true
---

# OCRDeskew AI Vision

Use ${CLAUDE_PLUGIN_ROOT}/skills/ocrdeskew/reference/ai-vision.md for the shared
workflow. Its helper is ${CLAUDE_PLUGIN_ROOT}/skills/ocrdeskew/scripts/ai_vision.py.

Use $ARGUMENTS or a complete OCRDeskew **Copy AI Prompt** pasted in the current
conversation. With neither, ask the user to paste it or give a saved manifest
path. The command runs on its own.

Use AskUserQuestion or a direct reply for both approvals described in the
workflow. Only after page approval, use Claude's image-capable Read tool on the
individual PNG paths returned by the helper. If the tool is unavailable,
return the local review plan.
