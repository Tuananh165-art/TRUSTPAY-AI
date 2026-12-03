import React from "react";

function isSafeWebUrl(raw: string): boolean {
  try {
    const u = new URL(raw);
    return u.protocol === "https:" || u.protocol === "http:";
  } catch {
    return false;
  }
}

function inline(text: string): React.ReactNode {
  const tokenRegex =
    /(\*\*[^*\n]+\*\*|\[[^\]\n]+\]\(https?:\/\/[^\s)]+\)|https?:\/\/[^\s<>()]+|`[^`\n]+`|\[(?:ev|web|doc|rag|a2a|ocr|qr)-[\w:.-]+\]|\[web:[\w:.-]+\])/gi;

  return text.split(tokenRegex).map((part, index) => {
    if (!part) return null;
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) {
      return <strong key={index}>{inline(part.slice(2, -2))}</strong>;
    }
    const mdLink = part.match(/^\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)$/);
    if (mdLink && isSafeWebUrl(mdLink[2])) {
      return (
        <a
          key={index}
          href={mdLink[2]}
          target="_blank"
          rel="noopener noreferrer"
          className="font-medium text-trust underline underline-offset-2 hover:opacity-80"
        >
          {mdLink[1]}
        </a>
      );
    }
    if (/^https?:\/\/\S+$/i.test(part) && isSafeWebUrl(part)) {
      return (
        <a
          key={index}
          href={part}
          target="_blank"
          rel="noopener noreferrer"
          className="font-medium text-trust underline underline-offset-2 hover:opacity-80 break-all"
        >
          {part}
        </a>
      );
    }
    if (part.startsWith("`") && part.endsWith("`") && part.length > 2) {
      return (
        <code key={index} className="rounded bg-elevated px-1 text-xs">
          {part.slice(1, -1)}
        </code>
      );
    }
    if (/^\[(?:ev|web|doc|rag|a2a|ocr|qr)[:\-][\w:.-]+\]$/i.test(part)) {
      return null;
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
