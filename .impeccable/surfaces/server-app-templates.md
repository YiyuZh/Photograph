---
version: 1
slug: "server-app-templates"
primary_target: "server/app/templates"
related_targets: []
---

# 智摄 web app (all pages)

Scope: every server-rendered page of the 智摄 web app (login, home, tasks, task steps, knowledge, templates, settings). Mode: Operate (Read for report and knowledge reading). Primary use: desktop browser, often half-screen beside ChatGPT/DeepSeek; phone occasionally for reports.

Task: move one video from 分析包 → Prompt → 回填 → 报告 with as little friction as possible; copy and paste are the core actions.

## Direction contract

THESIS: The analysis is a contact sheet on a lightbox: frames are the evidence, and a red grease pencil marks what matters now. Refuses the dark pro-video-tool dashboard and the grey card SaaS.
OWN-WORLD: Luminous cool-white lightbox ground, film-black top bar and frame rebates, edge-code amber monospace for shot numbers and timecodes, grease-pencil red used only as hand-drawn marks (circles, ticks, crosses). Ink-black solid buttons; plain system sans for everything else.
STORY: The user sees which step the task is on, the frames chosen to send are already circled, copies the prompt, pastes the answer back, and reads a report whose must-fix items are marked in red.
FIRST VIEWPORT: Black top bar with nav; task header with title, type and a four-step stepper where the current step is circled in red; below, the step's primary action first (upload / copy prompt / paste answer / report actions), then the contact grid of frames with amber shot numbers.
FORM: Grounded candidate 1 of 7 (look-board pick over the roll), seed:549b94c095e498e2.
FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance
