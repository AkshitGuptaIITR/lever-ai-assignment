---
name: spec-to-code-compliance
description: Check code against the documentation that specifies it - which requirements hold, which the code contradicts, which are absent, and what the code does that no document mentions. Use when comparing an implementation against a whitepaper, protocol spec, or design document.
allowed-tools: Agent, Read, Grep, Glob, Write
---

# Spec-to-Code Compliance

Two artifacts disagree, and the job is to find where. The documentation says what the system does; the code decides what it actually does. Every gap between them is either a bug or a documentation fix, and which one it is is the finding.

## When to Use

You have both documentation describing intended behavior and the code that should implement it. A whitepaper against a protocol, a design note against a service, an assignment specification or README's stated guarantees against the functions behind them.

Most useful when the document is authoritative — something a client wrote, published, or is audited against — because then a divergence is a defect rather than stale prose.

## When NOT to Use

Not for code with no documentation of intended behavior. There is nothing to check against, and a requirement inferred from the code is checked against itself.

Not for finding bugs in general. This finds one class: where the code and the document disagree. A bug both artifacts are silent about is out of scope, and a bug the document endorses is a finding against the document.

## Do not check many requirements inline

Checking requirements inline in one context window degrades accuracy: judging one requirement means reading the enforcement, its callees, and its callers, and doing that for dozens of requirements at once causes later checks to rest on plausible function names rather than actually reading the code.

Instead, fan out via bounded **subagents** (`Agent` tool):
1. Extract individually checkable requirements from the specification document(s).
2. Dispatch a read-only subagent per requirement (or small cohesive batch) using the format in [resources/ANALYSIS_FORMAT.md](resources/ANALYSIS_FORMAT.md) — requiring it to cite exact files, line ranges, and the `searched` patterns tried (especially for `absent` verdicts).
3. For every non-`implemented` divergence (`partial`, `contradicted`, `stronger-than-spec`, `absent`), run an independent refutation subagent (that did not author the finding) to re-read both the code and the spec and drop anything it refutes.
4. Aggregate into a concise report (e.g., `spec-compliance/REPORT.md`) plus per-requirement records if needed, keeping the main session context lean.

## What comes back, and how to read it

Every requirement gets one of six verdicts: `implemented`, `partial`, `contradicted`, `stronger-than-spec`, `absent`, or `undecidable`. The interesting ones are the middle four.

- **`partial`** is usually the most serious thing in the report. The requirement holds on the paths anyone would test and fails on one nobody did, which is how it survived long enough to be found.
- **`absent`** rests entirely on its `searched` record. Read it. Enforcement often lives somewhere the search did not go — a modifier, a base class, a caller that checks first.
- **`undecidable`**, and any `documentProblem`, are findings about the documentation. A requirement too vague to check is one the client cannot hold anyone to.
- **`stronger-than-spec`** is an undocumented constraint. It works today, and nothing tells the next person changing that code that anything depended on it.

Also do a reverse pass — behavior the code has that no document mentions — which the per-requirement pass cannot find by construction, since it is driven by the documents.

Track `notChecked`, `unverified`, and `unreadableDocuments` explicitly before treating a report as complete. Requirements skipped or whose refutation check failed must be marked unverified rather than confirmed.

## Judgment

Severity is consequence, not distance from the text: see [resources/DIVERGENCE_RUBRIC.md](resources/DIVERGENCE_RUBRIC.md). A behavioral flaw that silently corrupts state or leaks scope outranks a MUST satisfied by different means than the document describes, and documentation drift with no behavioral consequence is a docs fix.

The verdict is not the finding. `absent` on a mandatory requirement is a finding; `absent` on a stretch/optional item is not.

## Domain mapping

The question is the same everywhere — what does this requirement demand, where would it be enforced, is it enforced on every path — but what counts as a specification and where enforcement hides change by domain. Read [resources/DOMAIN_NOTES.md](resources/DOMAIN_NOTES.md) when mapping requirements across services, APIs, or protocols.

## Reference

- [resources/ANALYSIS_FORMAT.md](resources/ANALYSIS_FORMAT.md) — the on-disk format for a per-requirement analysis.
- [resources/WORKED_EXAMPLE.md](resources/WORKED_EXAMPLE.md) — three requirements chased to a verdict.
- [resources/DOMAIN_NOTES.md](resources/DOMAIN_NOTES.md) — per-domain mapping of specifications and enforcement.
- [resources/DIVERGENCE_RUBRIC.md](resources/DIVERGENCE_RUBRIC.md) — severity, and the two directions of a gap.
