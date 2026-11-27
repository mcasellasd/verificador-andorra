"use client";

import { useId } from "react";
import type { CSSProperties } from "react";

interface MarkdownDataTableProps {
  markdown: string;
  caption: string;
}

function parseMarkdownTable(md: string): { headers: string[]; rows: string[][] } | null {
  const lines = md
    .split("\n")
    .map((l) => l.trim())
    .filter((l) => l.startsWith("|") && l.endsWith("|"));

  if (lines.length < 3) return null;

  const parseRow = (line: string) =>
    line
      .slice(1, -1)
      .split("|")
      .map((cell) => cell.trim());

  const headers = parseRow(lines[0]);
  const bodyLines = lines.slice(2);
  const rows = bodyLines.map(parseRow);
  return { headers, rows };
}

export function MarkdownDataTable({ markdown, caption }: MarkdownDataTableProps) {
  const captionId = useId();
  const parsed = parseMarkdownTable(markdown);
  if (!parsed) return null;

  const labelVars: Record<string, string> = {};
  parsed.headers.forEach((header, idx) => {
    labelVars[`--label-${idx + 1}`] = `"${header.replace(/"/g, "'")}"`;
  });

  return (
    <div
      tabIndex={0}
      role="region"
      aria-labelledby={captionId}
      className="table-wrapper"
    >
      <table className="data-table" style={labelVars as CSSProperties}>
        <caption id={captionId}>{caption}</caption>
        <thead>
          <tr>
            {parsed.headers.map((h, i) => (
              <th key={i} scope="col">
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {parsed.rows.map((row, rIdx) => (
            <tr key={rIdx}>
              {row.map((cell, cIdx) =>
                cIdx === 0 ? (
                  <th key={cIdx} scope="row">
                    {cell}
                  </th>
                ) : (
                  <td key={cIdx}>{cell}</td>
                )
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
