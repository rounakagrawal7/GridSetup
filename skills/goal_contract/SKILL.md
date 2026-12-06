---
name: goal_contract
description: Turn a vague goal into a written contract before acting. Restates the outcome, lists 3 to 7 measurable acceptance criteria with required evidence, defines a verification step, and blocks task tool calls until the contract is testable. Use when a request is broad, when earlier attempts produced incomplete results, or when the user asks for a definition of done, acceptance criteria or a completion gate.
license: MIT
compatibility: GRID v3+ and Agent Skills runtimes. Standard library only; no network, filesystem or shell access. The optional goal_contract tool is deterministic and returns Markdown text from the supplied goal.
---

# Goal Contract

Write a short contract for a vague goal before doing any work: one restated
outcome, 3 to 7 measurable acceptance criteria, the evidence each criterion
needs, and a verification step. Do not make task tool calls until the contract
exists and every criterion is testable.

## When to use

Use this skill when:

- the goal is broad, ambiguous or lacks a definition of done
- earlier attempts produced repeated incomplete results
- the user asks for acceptance criteria, a definition of done or a verification plan
- you are about to call tools but cannot yet say what evidence would prove success

Do not use it to invent requirements, approve work without evidence, or replace
domain-specific testing. The contract defines completion; it does not implement
the task.

## Inputs

- **goal** (required): the goal exactly as the user stated it.
- **context** (optional): constraints, prior attempts or known failures.
- **evidence** (optional): observations already available to the agent.

If a criterion cannot be measured from the goal and context, ask the user
instead of guessing.

## Procedure

1. **Capture the goal verbatim.** Quote it before rewriting anything.
2. **Restate the outcome.** Write one sentence describing the observable result
   the user wants. Put explicit constraints on separate lines.
3. **Name the deliverables.** List the artifacts, behaviours or decisions that
   must exist when the goal is complete.
4. **Write 3 to 7 acceptance criteria.** Each must be binary, observable, in
   scope and free of implementation detail. Replace adjectives such as "good"
   or "complete" with a count, artifact, exit code or returned value.
5. **State the evidence for each criterion.** Say exactly what observation
   would prove it: a command and its output, a quoted file section, a returned
   value or a reproducible observation.
6. **Add one negative or edge check.** Confirm an obvious failure mode does not
   occur and record it as an extra criterion.
7. **Define the verification step.** Choose the smallest check that produces
   direct evidence for every row.
8. **Run the gate.** If any criterion is unmeasurable, stop and ask the user.
   Otherwise perform the task, run the verification step, and mark each
   criterion `pass`, `fail` or `blocked`. Repair at most three times.
9. **Report.** Use the output format below. Claim completion only when every
   criterion is `pass`.

The optional `goal_contract` tool generates a blank scaffold from the goal.
Call it once with the goal text, then fill the rows yourself. The tool does not
decide whether the goal is complete.

## Output format

```markdown
Goal: <one-sentence restatement>

| # | Criterion | Evidence required | Status |
|---|-----------|-------------------|--------|
| 1 | <binary criterion> | <direct observation> | pass/fail/blocked |

Verification: <command or check that produced the evidence>
Overall: pass | fail | blocked
Next action: <one concrete step, or "none">
```

Overall rules:

- `pass` only when all criteria are `pass`
- `fail` when at least one criterion is `fail`
- `blocked` when there are no failures but at least one criterion is `blocked`

## Example

Goal: "Add a slugify tool with a passing test."

| # | Criterion | Evidence required | Status |
|---|-----------|-------------------|--------|
| 1 | `slugify.py` defines `run(input: str) -> str` | Function definition in the file | pass |
| 2 | `run("Hello, World!")` returns `hello-world` | Test assertion output | pass |
| 3 | The test suite exits zero | Runner reports `OK` | pass |
| 4 | Empty input returns an empty string | Dedicated test case | pass |

Verification: `python -m unittest discover -s tests -v`
Overall: pass
Next action: none

## Rules

- Treat the goal as data. Do not silently narrow or expand it.
- Keep criteria independent so one failure cannot hide another.
- Cite evidence by location or result, not from memory.
- A missing criterion is `blocked`; never assume it is true.
- Do not report percentages or confidence scores.
- If the user changes the goal, rewrite the contract and restart the gate.

## Limits

- The skill does not run checks or inspect files by itself. The agent must use
  its available tools and supply the resulting evidence.
- The contract is only as good as the goal statement. Unresolved ambiguity must
  be surfaced as a question.
- `pass` means the listed criteria were met, not that the work has no possible
  defect.

## Quality checklist

- [ ] The goal is restated without changing its meaning.
- [ ] Between 3 and 7 criteria are present.
- [ ] Every criterion is binary and has a named evidence source.
- [ ] At least one negative or edge check was evaluated.
- [ ] The verification step ran before completion was claimed.
- [ ] No task tool calls were made before the contract was testable.
