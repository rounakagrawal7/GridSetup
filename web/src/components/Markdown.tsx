import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { DiffView, looksLikeUnifiedDiff } from "./DiffView";

function isDiffLanguage(className?: string): boolean {
  const match = /language-([\w-]+)/i.exec(className || "");
  const lang = match?.[1]?.toLowerCase() || "";
  return lang === "diff" || lang === "patch" || lang === "udiff";
}

export function Markdown({ text }: { text: string }) {
  return (
    <div className="markdown">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          a: ({ node: _node, ...props }) => (
            <a {...props} target="_blank" rel="noreferrer noopener" />
          ),
          pre: ({ children }) => {
            const child = Array.isArray(children) ? children[0] : children;
            const props = (child as { props?: { className?: string; children?: unknown } } | null)
              ?.props;
            const raw = String(props?.children ?? "");
            if (isDiffLanguage(props?.className) || looksLikeUnifiedDiff(raw)) {
              return <DiffView text={raw} />;
            }
            return <pre>{children}</pre>;
          },
          code: ({ node: _node, className, children, ...props }) => (
            <code className={className} {...props}>
              {children}
            </code>
          ),
        }}
      >
        {text || ""}
      </ReactMarkdown>
    </div>
  );
}
