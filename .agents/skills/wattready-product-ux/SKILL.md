---
name: wattready-product-ux
description: "Design and implement WattReady AI React/TypeScript interface: project dashboard, source-linked document review, agent investigation timeline, issue triage, approvals, and application readiness reports. Use for accessible responsive UI layouts, UX workflows, component systems and design reviews."
---

# WattReady Product and UI/UX

Design a credible, operational application-review product. Do not create a decorative mock dashboard disconnected from working APIs.

## Workflow
1. Read `AGENTS.md` and inspect current routes, design tokens, backend contracts, and real data models.
2. Plan user journeys: create project -> upload documents -> inspect extracted facts -> review findings and source evidence -> supply corrections -> approve changes -> revalidate -> export readiness report.
3. Design compact, information-dense responsive screens: Projects, Review Workspace, Evidence & Requirements, Investigations, Approvals, and Report. Avoid huge empty cards and excessive whitespace.
4. For each finding show severity, status (`pass`/`fail`/`unknown`), cited source location, requirement version, recommended next action, and confidence where applicable.
5. Integrate UI states for upload progress, empty content, missing requirement set, in-progress analysis, untrusted or low-confidence extraction, failure, offline API, and successful verification.
6. Keep approval an explicit operation; show before/after changes, permission scope, and a visible audit record. Never disguise incomplete review as approved.
7. Use accessible semantic controls, labeled inputs, visible focus states, sufficient contrast, and keyboard flows. Respect reduced motion; animate only to clarify transitions or progress.
8. Reuse a small component library and consistent design tokens; avoid hardcoded one-off styles and invented analytics.
9. Validate responsiveness on phone, tablet, and desktop; ensure real or clearly marked simulated content and working actions.

## Implementation defaults
- React + TypeScript + Vite + Tailwind CSS; keep data in a typed API client.
- Centralize loading/error states and field validation. Avoid direct LLM calls from the browser.
- For document viewing, link each issue to a page number/region where possible.
- Build minimal, useful data visualizations: issue breakdown, readiness checklist, and investigation timeline.

## Acceptance checks
- Every visible control has working behavior or is explicitly marked unavailable.
- A user can trace a finding to its document evidence in at most two clicks.
- Approval/rejection modifies actual application state via validated API.
- Responsive layout, keyboard support, and no unsupported performance claims.
