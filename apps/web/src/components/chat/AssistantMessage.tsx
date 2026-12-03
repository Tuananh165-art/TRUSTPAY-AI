import React from "react";

function inline(text: string) {
  return text.split(/(\*\*[^*\n]+\*\*|`[^`\n]+`|\[ev-[\w:.-]+\])/g).map((part, index) => {
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) {
      return <strong key={index}>{part.slice(2, -2)}</strong>;
    }
    if (part.startsWith("`") && part.endsWith("`") && part.length > 2) {
      return <code key={index} className="rounded bg-elevated px-1 text-xs">{part.slice(1, -1)}</code>;
    }
    if (/^\[ev-[\w:.-]+\]$/.test(part)) {
      return <span key={index} className="rounded bg-trust/10 px-1.5 py-0.5 text-xs text-secondary">{part.slice(1, -1)}</span>;
    }
    return part;
  });
}

const tableRow = /^\s*\|.+\|\s*$/;
const tableSeparator = /^\s*\|(?:\s*:?-{3,}:?\s*\|)+\s*$/;
const listItem = /^\s*(?:[-*•]|\d+\.)\s+(.+)$/;
const cells = (row: string) => row.trim().slice(1, -1).split("|").map((value) => value.trim());

export function AssistantMessage({ content }: { content: string }) {
  const lines = content.split(/\r?\n/);
  const blocks: React.ReactNode[] = [];

  for (let i = 0; i < lines.length; i += 1) {
    const line = lines[i];
    if (!line.trim()) continue;
    if (tableRow.test(line) && tableSeparator.test(lines[i + 1] ?? "")) {
      const header = cells(line);
      const key = i;
      const rows: string[][] = [];
      i += 1;
      while (tableRow.test(lines[i + 1] ?? "")) rows.push(cells(lines[++i]));
      blocks.push(
        <div key={key} className="overflow-x-auto rounded-xl border border-subtle" tabIndex={0} role="region" aria-label="Bảng trong câu trả lời">
          <table className="w-full border-collapse text-left text-sm">
            <thead className="bg-elevated"><tr>{header.map((value, col) => <th key={col} scope="col" className="px-3 py-2">{inline(value)}</th>)}</tr></thead>
            <tbody>{rows.map((row, index) => <tr key={index} className="border-t border-subtle">{row.map((value, col) => <td key={col} className="px-3 py-2 align-top">{inline(value)}</td>)}</tr>)}</tbody>
          </table>
        </div>,
      );
      continue;
    }
    const heading = line.match(/^#{1,6}\s+(.+)$/) ?? line.match(/^\*\*([^*]+)\*\*:?$/);
    if (heading) {
      blocks.push(<h3 key={i} className="pt-1 font-semibold text-primary">{inline(heading[1])}</h3>);
    } else if (listItem.test(line)) {
      const key = i;
      const items = [line.match(listItem)![1]];
      while (listItem.test(lines[i + 1] ?? "")) items.push(lines[++i].match(listItem)![1]);
      const List = /^\s*\d/.test(line) ? "ol" : "ul";
      blocks.push(<List key={key} className={`${List === "ol" ? "list-decimal" : "list-disc"} space-y-1 pl-5`}>{items.map((item, index) => <li key={index}>{inline(item)}</li>)}</List>);
    } else {
      blocks.push(<p key={i}>{inline(line)}</p>);
    }
  }

  return <div className="min-w-0 space-y-2.5 [overflow-wrap:anywhere]">{blocks}</div>;
}
