import { closingFence } from './fence';
import { createElement, type ReactNode } from 'react';
import styles from './market.module.css';

type Highlight = { label: string; tone: string };

export function coloredText(text: string, highlight?: Highlight) {
  const nodes: ReactNode[] = [];
  const changes = /(?<![\d.+−%-])[+−▲▼-](?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?%(?![\d%])/g;
  let offset = 0;
  const dateIndex = highlight ? text.indexOf(highlight.label) : -1;
  function plain(end: number) {
    if (highlight && dateIndex >= offset && dateIndex < end) {
      nodes.push(text.slice(offset, dateIndex),
        <span key="date" className={styles[highlight.tone]}>{highlight.label}</span>);
      offset = dateIndex + highlight.label.length;
    }
    nodes.push(text.slice(offset, end));
  }
  for (const { 0: value, index } of text.matchAll(changes)) {
    plain(index);
    nodes.push(<span key={index} className={/^[+▲]/.test(value) ? styles.up : styles.down}>{value}</span>);
    offset = index + value.length;
  }
  plain(text.length);
  return nodes;
}

function inline(text: string, highlight?: Highlight) {
  const nodes: ReactNode[] = [];
  const tokens = /`([^`]+)`|\*\*([^*]+)\*\*|\[([^[\]]+)\]\(((?:[^()\s]|\([^()\s]*\))+)\)/g;
  let offset = 0;
  for (const match of text.matchAll(tokens)) {
    const [raw, code, bold, label, url] = match;
    const key = match.index;
    nodes.push(coloredText(text.slice(offset, key), highlight));
    if (code) nodes.push(<code key={key}>{code}</code>);
    else if (bold) nodes.push(<strong key={key}>{coloredText(bold, highlight)}</strong>);
    else if (/^https?:\/\//i.test(url) && URL.canParse(url)) {
      nodes.push(<a key={key} href={url} rel="noopener noreferrer" target="_blank">{coloredText(label, highlight)}</a>);
    } else nodes.push(coloredText(label, highlight));
    offset = key + raw.length;
  }
  nodes.push(coloredText(text.slice(offset), highlight));
  return nodes;
}

const MAX_TABLE_COLUMNS = 20;
const MAX_TABLE_ROWS = 100;

function cells(line: string) {
  return line.replace(/^\||\|$/g, '').split('|', MAX_TABLE_COLUMNS).map(cell => cell.trim());
}

export default function Markdown({ source, highlight }: { source: string; highlight?: Highlight }) {
  const raw = source.split(/\r?\n/);
  const lines = raw.map(line => line.trim());
  const blocks: ReactNode[] = [];
  for (let i = 0; i < lines.length;) {
    const key = i;
    const line = lines[i++];
    if (!line) continue;
    const close = closingFence(line);
    if (close) {
      const start = i;
      while (i < lines.length && !close.test(lines[i])) i++;
      blocks.push(<pre key={key}><code>{raw.slice(start, i).join('\n')}</code></pre>);
      if (i < lines.length) i++;
      continue;
    }
    const heading = line.match(/^(#{1,6})\s+(.+)/);
    const ordered = /^\d+\.\s+/;
    const list = ordered.test(line) ? ordered : /^[-+*]\s+/;
    if (heading) {
      blocks.push(createElement('h' + heading[1].length, { key }, inline(heading[2])));
    } else if (line === '---') {
      blocks.push(<hr key={key} />);
    } else if (line.startsWith('>')) {
      blocks.push(<blockquote key={key}>{inline(line.slice(1).trim())}</blockquote>);
    } else if (list.test(line)) {
      const Tag = list === ordered ? 'ol' : 'ul';
      const items = [line];
      while (i < lines.length && list.test(lines[i])) items.push(lines[i++]);
      blocks.push(<Tag key={key}>{items.map((item, n) =>
        <li key={n}>{inline(item.replace(list, ''))}</li>)}</Tag>);
    } else if (line.includes('|') && lines[i]?.includes('|') &&
        cells(lines[i]).every(cell => /^:?-{3,}:?$/.test(cell))) {
      i++;
      const rows = [];
      while (lines[i]?.includes('|')) {
        if (rows.length < MAX_TABLE_ROWS) rows.push(cells(lines[i]));
        i++;
      }
      blocks.push(
        <div key={key} className={styles.tableWrap}>
          <small>옆으로 밀어 보기 ↔</small>
          <table>
            <thead><tr>{cells(line).map((cell, n) => <th key={n}>{inline(cell)}</th>)}</tr></thead>
            <tbody>{rows.map((row, n) => <tr key={n}>
              {row.map((cell, j) => <td key={j}>{inline(cell)}</td>)}
            </tr>)}</tbody>
          </table>
        </div>
      );
    } else blocks.push(<p key={key}>{inline(line, highlight)}</p>);
  }
  return <>{blocks}</>;
}
