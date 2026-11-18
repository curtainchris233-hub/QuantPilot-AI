"use client";

import { useMemo } from "react";
import clsx from "clsx";

/**
 * Minimal, dependency-free renderer for the daily brief markdown.
 * Supports headings, bullet lists, bold, inline code and horizontal rules —
 * the subset the backend actually emits. Anything else is shown as plain text.
 */
export function BriefMarkdown({ markdown, className }: { markdown: string; className?: string }) {
  const blocks = useMemo(() => parse(markdown), [markdown]);
  return (
    <div className={clsx("brief-md", className)}>
      {blocks.map((b, i) => {
        if (b.type === "h1") return <h1 key={i}>{inline(b.text)}</h1>;
        if (b.type === "h2") return <h2 key={i}>{inline(b.text)}</h2>;
        if (b.type === "hr") return <hr key={i} />;
        if (b.type === "ul")
          return (
            <ul key={i}>
              {b.items.map((it, j) => (
                <li key={j}>{inline(it)}</li>
              ))}
            </ul>
          );
        return <p key={i}>{inline(b.text)}</p>;
      })}
    </div>
  );
}

export function BriefPreview({ markdown }: { markdown: string }) {
  const lines = markdown
    .split("\n")
    .map((l) => l.trim())
    .filter((l) => l && !l.startsWith("#") && l !== "---");
  const preview = lines.slice(0, 5);
  return (
    <ul className="space-y-1">
      {preview.map((l, i) => (
        <li key={i} className="text-body text-inkSoft">
          {l.replace(/^[-*]\s*/, "").replace(/\*\*/g, "")}
        </li>
      ))}
      {lines.length > preview.length ? (
        <li className="text-label text-muted">…共 {lines.length} 条内容，查看完整日报</li>
      ) : null}
    </ul>
  );
}

type Block =
  | { type: "h1" | "h2" | "p"; text: string }
  | { type: "ul"; items: string[] }
  | { type: "hr" };

function parse(md: string): Block[] {
  const out: Block[] = [];
  let list: string[] | null = null;

  const flush = () => {
    if (list && list.length) out.push({ type: "ul", items: list });
    list = null;
  };

  for (const raw of md.split("\n")) {
    const line = raw.trim();
    if (!line) {
      flush();
      continue;
    }
    if (line === "---") {
      flush();
      out.push({ type: "hr" });
      continue;
    }
    if (line.startsWith("## ")) {
      flush();
      out.push({ type: "h2", text: line.slice(3) });
      continue;
    }
    if (line.startsWith("# ")) {
      flush();
      out.push({ type: "h1", text: line.slice(2) });
      continue;
    }
    if (/^[-*]\s+/.test(line)) {
      if (!list) list = [];
      list.push(line.replace(/^[-*]\s+/, ""));
      continue;
    }
    flush();
    out.push({ type: "p", text: line });
  }
  flush();
  return out;
}

function inline(text: string) {
  // Split on **bold** and `code`, keeping delimiters.
  const parts = text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g).filter(Boolean);
  return parts.map((p, i) => {
    if (p.startsWith("**") && p.endsWith("**")) {
      return <strong key={i}>{p.slice(2, -2)}</strong>;
    }
    if (p.startsWith("`") && p.endsWith("`")) {
      return <code key={i}>{p.slice(1, -1)}</code>;
    }
    return <span key={i}>{p}</span>;
  });
}
