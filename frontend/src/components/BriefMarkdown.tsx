"use client";

import { useMemo } from "react";
import clsx from "clsx";

/**
 * Dependency-free renderer for Daily Research Brief & Weekly Attribution Digest markdown.
 * Supports headings, blockquotes, GFM pipe tables (with column alignment), bullet lists,
 * bold, inline code, and horizontal rules.
 */
export function BriefMarkdown({ markdown, className }: { markdown: string; className?: string }) {
  const blocks = useMemo(() => parse(markdown), [markdown]);
  return (
    <div className={clsx("brief-md", className)}>
      {blocks.map((b, i) => {
        if (b.type === "h1") return <h1 key={i}>{inline(b.text)}</h1>;
        if (b.type === "h2") return <h2 key={i}>{inline(b.text)}</h2>;
        if (b.type === "hr") return <hr key={i} />;
        if (b.type === "blockquote")
          return (
            <blockquote
              key={i}
              className="my-2 rounded-control border-l-2 border-accent bg-panelAlt/65 px-3 py-1.5 text-micro text-inkSoft"
            >
              {inline(b.text)}
            </blockquote>
          );
        if (b.type === "table")
          return (
            <div key={i} className="my-2.5 overflow-x-auto rounded-subcard border border-line/80">
              <table className="w-full min-w-[540px] border-collapse text-micro">
                <thead>
                  <tr className="border-b border-line bg-surfaceMuted/65 text-nano font-semibold text-muted">
                    {b.headers.map((h, cIdx) => (
                      <th
                        key={cIdx}
                        className={clsx(
                          "whitespace-nowrap px-3 py-2",
                          b.aligns[cIdx] === "right"
                            ? "text-right"
                            : b.aligns[cIdx] === "center"
                              ? "text-center"
                              : "text-left",
                        )}
                      >
                        {inline(h)}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-line/60">
                  {b.rows.map((row, rIdx) => (
                    <tr key={rIdx} className="hover:bg-accent/[0.04]">
                      {b.headers.map((_h, cIdx) => (
                        <td
                          key={cIdx}
                          className={clsx(
                            "num whitespace-nowrap px-3 py-2 text-inkSoft",
                            b.aligns[cIdx] === "right"
                              ? "text-right"
                              : b.aligns[cIdx] === "center"
                                ? "text-center"
                                : "text-left",
                          )}
                        >
                          {inline(row[cIdx] ?? "")}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          );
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
    .filter((l) => l && !l.startsWith("#") && !l.startsWith("|") && !l.startsWith(">") && l !== "---");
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

type CellAlign = "left" | "right" | "center";

type Block =
  | { type: "h1" | "h2" | "p" | "blockquote"; text: string }
  | { type: "ul"; items: string[] }
  | { type: "table"; headers: string[]; aligns: CellAlign[]; rows: string[][] }
  | { type: "hr" };

function splitPipeRow(line: string): string[] {
  const trimmed = line.replace(/^\|/, "").replace(/\|$/, "");
  return trimmed.split("|").map((c) => c.trim());
}

function isSeparatorRow(line: string): boolean {
  if (!line.startsWith("|") || !line.endsWith("|")) return false;
  const cells = splitPipeRow(line);
  return cells.length > 0 && cells.every((c) => /^:?-{2,}:?$/.test(c));
}

function parse(md: string): Block[] {
  const out: Block[] = [];
  let list: string[] | null = null;
  const rawLines = md.split("\n");

  const flush = () => {
    if (list && list.length) out.push({ type: "ul", items: list });
    list = null;
  };

  for (let idx = 0; idx < rawLines.length; idx++) {
    const line = rawLines[idx].trim();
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
    if (line.startsWith("> ")) {
      flush();
      out.push({ type: "blockquote", text: line.slice(2) });
      continue;
    }
    if (
      line.startsWith("|") &&
      line.endsWith("|") &&
      idx + 1 < rawLines.length &&
      isSeparatorRow(rawLines[idx + 1].trim())
    ) {
      flush();
      const headers = splitPipeRow(line);
      const aligns: CellAlign[] = splitPipeRow(rawLines[idx + 1].trim()).map((c) => {
        if (c.startsWith(":") && c.endsWith(":")) return "center";
        if (c.endsWith(":")) return "right";
        return "left";
      });
      idx += 2;
      const rows: string[][] = [];
      while (idx < rawLines.length) {
        const nextLine = rawLines[idx].trim();
        if (!nextLine.startsWith("|") || !nextLine.endsWith("|")) {
          idx -= 1;
          break;
        }
        rows.push(splitPipeRow(nextLine));
        idx += 1;
      }
      out.push({ type: "table", headers, aligns, rows });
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
