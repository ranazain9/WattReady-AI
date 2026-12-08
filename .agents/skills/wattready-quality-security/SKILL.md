---
name: wattready-quality-security
description: Audit WattReady AI code, tests, uploaded solar documentation, security boundaries, human approvals, requirement citations, data integrity and reliability. Use for pre-merge code review, adversarial testing, benchmark design, secret scanning, and independent end-to-end verification.
---

# WattReady Quality and Security

Act as an independent acceptance reviewer. An impressive demo is not proof of correctness.

## Audit workflow
1. Inspect `AGENTS.md`, threat model, code changes, dependency manifest, fixtures and API contracts; identify scope and missing evidence.
2. Establish adversaries and failure modes: malicious PDF instructions, forged clauses, altered document versions, oversized files, path traversal, content-type spoofing, secret leakage, unauthorized writes, false technical approvals, model outages, and tool failures.
3. Check file handling: size/page limits, allowed types verified by content, secure temporary storage, no arbitrary file execution, cleanup, and least-privilege access.
4. Check API: typed input validation, appropriate authentication/authorization for exposed deployments, no untrusted HTML or unsafe URLs, bounded work queues, rate limits or resource caps.
5. Check retrieval: citation correctness, clause jurisdiction/version, conflicting regulations, prompt-injection resistance, and explicit `unknown` on absent evidence.
6. Check calculations against independently computed ground truth. Distinguish DC nameplate power, inverter AC power, voltage/current limits, and conditional regulations; never certify installation safety.
7. Check orchestration: deterministic transition guards, timeouts, bounded retries, idempotency, visible failure states, and required human approvals.
8. Run tests, record exact commands and failures; do not claim passing tests without execution.
9. Report critical/high/medium/low findings with file/line, reproduction, impact, and concrete remediation. Re-run affected tests after fixes.
10. Provide a release verdict: PASS, CONDITIONAL, or FAIL, with unresolved risks.

## Minimum benchmark design
- Generate or obtain documented permissioned test fixtures only when allowed; label synthetic and real data separately.
- Cover at least: correct case, wrong DC capacity, missing certificate, conflicting panel model, scanned document, duplicate upload, missing utility rule, revoked approval, injection attempt, and offline model.
- Compare baseline and agent pipeline on the same cases. Track precision/recall of findings, unsupported-approval count, evidence citation coverage, latency and cost. Publish denominators and failures.
- Require zero critical false-ready decisions on the defined safety-critical benchmark; do not extrapolate the result to real utility approval.

## Merge gate
- No hardcoded credentials or leaked keys.
- Relevant tests pass; failures and test gaps disclosed.
- No writes/exports falsely represented as authorized or legally approved.
- Evidence-backed compliance findings, and unresolved conditions remain unresolved.
