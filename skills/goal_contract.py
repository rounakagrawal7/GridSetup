"""Build a deterministic goal-contract scaffold from a free-text goal."""

MAX_GOAL_CHARS = 400
PLACEHOLDER = "(fill in)"


def _normalise(text: str) -> str:
    return " ".join(str(text or "").split())


def run(input: str) -> str:
    goal = _normalise(input)
    if not goal:
        return (
            "# Goal Contract\n\n"
            "Goal: (missing)\n\n"
            "Stop: no goal was supplied. Ask the user to restate the goal "
            "before any tool calls.\n"
        )
    if len(goal) > MAX_GOAL_CHARS:
        goal = goal[:MAX_GOAL_CHARS].rstrip() + "..."
    rows = "\n".join(
        f"| {index} | {PLACEHOLDER} | {PLACEHOLDER} | pending |"
        for index in range(1, 4)
    )
    return (
        "# Goal Contract\n\n"
        f"Goal: {goal}\n\n"
        "## Definition of done\n"
        "- [ ] Name each deliverable before taking action.\n\n"
        "## Acceptance criteria\n"
        "| # | Criterion (measurable) | Evidence required | Status |\n"
        "|---|------------------------|-------------------|--------|\n"
        f"{rows}\n\n"
        "## Verification step\n"
        "1. Re-read the goal and confirm every criterion is binary and in scope.\n"
        "2. Run the smallest check that produces direct evidence for each row.\n"
        "3. Mark each row pass, fail or blocked; do not guess.\n\n"
        "## Gate\n"
        "Do not claim completion until every criterion is pass and cites "
        "direct evidence. If a criterion cannot be measured, ask the user "
        "before any tool calls.\n"
    )