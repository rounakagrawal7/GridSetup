---
name: daily-project-brief
description: Write a short daily project status brief from raw notes, recent changes and open risks. Use when the user asks for a stand-up update, daily progress report, project status summary or end-of-day brief that separates completed work, next steps, risks and decisions.
license: MIT
compatibility: GRID v3+ and Agent Skills runtimes. No network, filesystem or shell access; works only from material supplied by the user.
---

# Daily Project Brief

Turn working notes into a compact brief a teammate can read in under a minute.
Keep the user's facts; never invent progress, dates, owners or risks.

## When to use

Use this skill when the user asks for:

- a daily status update, stand-up note or end-of-day summary
- a short progress report built from notes, a change list or meeting minutes
- a summary of what changed, what comes next and what is blocked

Do not use it for performance reviews, long-form project plans, retrospectives
or priority decisions. Report trade-offs; do not invent a decision the user has
not made. Do not infer status from systems you cannot access.

## Inputs to confirm

Identify these from the request. Ask only for what is missing and material.

1. **Project and date** - use the supplied names. If the date is missing, write
   "Date not supplied" rather than guessing.
2. **Notes** - raw observations, meeting notes or free text.
3. **Recent changes** - completed work, merges, releases or decisions.
4. **Open risks** - known risks, blockers, dependencies and unknowns.
5. **Audience and limit** - optional reader and word limit. Default to the
   project team and 120-220 words.

The three content inputs may overlap. Merge duplicates and prefer the more
specific statement.

## Procedure

1. **Read everything first.** Extract only concrete items: work done, work in
   progress, next actions, risks, blockers and decisions needed.
2. **Classify each item** as Done, In progress, Next, Risk or blocker, or
   Decision needed. Preserve the original meaning; do not upgrade "started" to
   "completed".
3. **Drop noise.** Remove routine chatter, praise, repeated background and
   details that do not change what the reader should know today.
4. **De-duplicate.** When two notes describe the same item, keep one bullet with
   the most specific fact.
5. **Set the overall status** using the evidence:
   - **Blocked** - an active blocker stops progress.
   - **At risk** - a risk threatens scope, quality or a date.
   - **On track** - no open risk or blocker is reported.
   - **Unknown** - the notes are too thin to judge.
6. **Draft with the template below.** Lead with the overall status, then the
   smallest set of bullets that explains it.
7. **Attribute only what is known.** Include an owner or date only when supplied.
   Otherwise omit it or write "owner not given" / "date not given".
8. **Separate risks from blockers.** A risk may happen; a blocker is happening
   now. State the impact and the next check for each.
9. **Cut to length.** Target 120-220 words excluding the heading. Remove
   background the audience already has before removing facts.
10. **Verify against the checklist** before returning the brief.

## Brief template

```markdown
# <Project> daily brief - <YYYY-MM-DD>

**Overall:** On track | At risk | Blocked | Unknown

**Done**
- <Completed item with owner only if supplied.>

**In progress / next**
- <Current work or next action.>

**Risks and blockers**
- <Risk or blocker> - impact: <effect>; owner: <name or not given>; next check: <date or not given>.

**Needs a decision**
- <Decision, owner and deadline only if supplied.>
```

Omit an empty section rather than writing "None", unless the user asks for a
fixed template. If no updates were supplied, say so and ask for the notes.

## Example

Input:

```text
Project: Atlas migration
Date: 2026-12-06
Notes: Priya finished the backfill script review. Sam started the staging
cutover and hit a schema mismatch on the invoices table. We are waiting on
finance to confirm the retention window. Need a decision on whether to delay
the 2026-12-09 cutover. Two low-priority flaky tests are still open.
```

Output:

```markdown
# Atlas migration daily brief - 2026-12-06

**Overall:** At risk

**Done**
- Backfill script review completed (Priya).

**In progress / next**
- Staging cutover started (Sam); invoices schema mismatch is under investigation.
- Two low-priority flaky tests remain open.

**Risks and blockers**
- Invoices schema mismatch may delay the 2026-12-09 cutover; owner and fix date not given.
- Retention window is unconfirmed; finance input is pending.

**Needs a decision**
- Whether to keep or move the 2026-12-09 cutover date.
```

## Writing rules

- Use plain language, short sentences and one fact per bullet.
- Use ISO dates (`YYYY-MM-DD`) and keep timezones when supplied.
- Name the outcome before the activity, for example "Cutover started" rather
  than "Working on cutover".
- Do not add context from memory, a repository or a tracker.
- Do not expose credentials, personal data or confidential details beyond the
  stated audience. If the audience is unknown, keep the brief neutral.
- If notes conflict, state the conflict instead of choosing a version.

## Quality checklist

- [ ] Every statement traces to the supplied notes.
- [ ] Done, in progress, next, risk and decision items are separated.
- [ ] No owner, date or status was invented.
- [ ] Risks and blockers include an impact.
- [ ] The overall status matches the reported evidence.
- [ ] The brief fits the requested limit or the 120-220 word default.
- [ ] No sensitive material is exposed beyond the intended audience.
