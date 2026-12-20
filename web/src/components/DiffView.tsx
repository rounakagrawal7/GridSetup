export function looksLikeUnifiedDiff(text: string): boolean {
  const value = String(text || "");
  if (!value.trim()) return false;
  const lines = value.split(/\r?\n/).slice(0, 80);
  let markers = 0;
  for (const line of lines) {
    if (
      line.startsWith("diff --git ") ||
      line.startsWith("--- ") ||
      line.startsWith("+++ ") ||
      line.startsWith("@@ ") ||
      line.startsWith("@@@ ") ||
      /^[+-][^+-]/.test(line)
    ) {
      markers += 1;
    }
  }
  return (
    markers >= 2 &&
    lines.some(
      (line) =>
        line.startsWith("@@ ") ||
        line.startsWith("@@@ ") ||
        line.startsWith("diff --git ") ||
        line.startsWith("--- "),
    )
  );
}

type DiffKind = "add" | "del" | "hunk" | "meta" | "context" | "empty";

function lineKind(line: string): DiffKind {
  if (!line) return "empty";
  if (
    line.startsWith("diff --git ") ||
    line.startsWith("index ") ||
    line.startsWith("--- ") ||
    line.startsWith("+++ ") ||
    line.startsWith("new file ") ||
    line.startsWith("deleted file ") ||
    line.startsWith("similarity index ") ||
    line.startsWith("rename ")
  ) {
    return "meta";
  }
  if (line.startsWith("@@ ") || line.startsWith("@@@ ")) return "hunk";
  if (line.startsWith("+")) return "add";
  if (line.startsWith("-")) return "del";
  return "context";
}

export function DiffView({ text }: { text: string }) {
  const lines = String(text || "").replace(/\r\n/g, "\n").split("\n");
  if (lines.length && lines[lines.length - 1] === "") lines.pop();
  return (
    <div className="diff-view" role="group" aria-label="Diff">
      {lines.map((line, index) => {
        const kind = lineKind(line);
        const sign =
          kind === "add" ? "+" : kind === "del" ? "-" : kind === "hunk" ? "@@" : " ";
        const body =
          kind === "add" || kind === "del" ? line.slice(1) : line;
        return (
          <div key={`${index}-${line.slice(0, 24)}`} className={`diff-line diff-${kind}`}>
            <span className="diff-gutter" aria-hidden="true">
              {sign}
            </span>
            <code>{body || " "}</code>
          </div>
        );
      })}
    </div>
  );
}
