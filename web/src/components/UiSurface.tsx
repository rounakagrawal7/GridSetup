import { FileText } from "lucide-react";
import { Markdown } from "./Markdown";

interface UiNodeShape {
  type?: string;
  title?: string;
  subtitle?: string;
  tone?: string;
  children?: UiNodeShape[];
  text?: string;
  items?: Array<{ label?: string; value?: string }>;
  columns?: string[];
  rows?: unknown[][];
  path?: string;
  label?: string;
  kind?: string;
}

function asNode(root: unknown): UiNodeShape | null {
  if (!root) return null;
  if (typeof root === "string") {
    try {
      const parsed = JSON.parse(root);
      return parsed && typeof parsed === "object" ? (parsed as UiNodeShape) : null;
    } catch {
      return null;
    }
  }
  return typeof root === "object" ? (root as UiNodeShape) : null;
}

function ArtifactChip({ path, label }: { path?: string; label?: string }) {
  if (!path) return null;
  const name = path.split(/[\\/]/).pop() || path;
  return (
    <div className="ui-artifact" title={path}>
      <FileText size={14} />
      <span className="ui-artifact-label">{label || name}</span>
      <span className="ui-artifact-path">{path}</span>
    </div>
  );
}

function renderNode(node: UiNodeShape, key: string) {
  switch (node.type) {
    case "card":
      return (
        <section className={`ui-card tone-${node.tone || "default"}`} key={key}>
          {node.title ? (
            <header className="ui-card-head">
              <strong>{node.title}</strong>
              {node.subtitle ? <span>{node.subtitle}</span> : null}
            </header>
          ) : null}
          <div className="ui-card-body">
            {(node.children || []).map((child, index) =>
              renderNode(child, `${key}-${index}`),
            )}
          </div>
        </section>
      );
    case "markdown":
      return <Markdown text={node.text || ""} key={key} />;
    case "keyValue":
      return (
        <dl className="ui-kv" key={key}>
          {(node.items || []).map((item, index) => (
            <div key={`${key}-${index}`}>
              <dt>{item.label || ""}</dt>
              <dd>{item.value || ""}</dd>
            </div>
          ))}
        </dl>
      );
    case "table":
      return (
        <div className="ui-table-wrap" key={key}>
          <table className="ui-table">
            <thead>
              <tr>
                {(node.columns || []).map((column, index) => (
                  <th key={`${key}-h-${index}`}>{column}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {(node.rows || []).map((row, rowIndex) => (
                <tr key={`${key}-r-${rowIndex}`}>
                  {(row || []).map((cell, cellIndex) => (
                    <td key={`${key}-c-${rowIndex}-${cellIndex}`}>
                      {cell === null || cell === undefined ? "" : String(cell)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
    case "artifact":
      return <ArtifactChip path={node.path} label={node.label} key={key} />;
    default:
      return null;
  }
}

export function UiSurface({
  root,
  fallback,
}: {
  root: unknown;
  fallback?: string;
}) {
  const node = asNode(root);
  if (!node) {
    return fallback ? <div className="ui-fallback">{fallback}</div> : null;
  }
  return <div className="ui-surface">{renderNode(node, "ui")}</div>;
}
