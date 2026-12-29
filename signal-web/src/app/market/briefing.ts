import { closingFence } from './fence';
import type { Briefing } from '@/types/muse-market';

// 앱마다 '3줄 해석', '다가오는 주요 일정 (KST)'처럼 소제목을 조금씩 다르게 보낸다.
const sections = {
  analysis: /^(?:(?:시장 )?(?:\d+줄 )?해석|강세·약세 섹터)(?=$|[:\s(])/,
  news: /^(?:주요 뉴스|주요 헤드라인|새 뉴스)(?=$|[:\s(])/,
  events: /^다가오는 (?:\S+ )?일정(?=$|[:\s(])/,
  indicators: /^(?:주요|핵심) 지표(?=$|[:\s(])/,
  other: /^기타(?=$|[:\s(])/,
};

type Section = keyof typeof sections;
const bullet = /^(?:[-*+]|\d+[.)])\s+/;
const link = /\[((?:[^\[\]\n]|\[[^\[\]\n]*\])+)\]\(((?:[^()\s]|\([^()\s]*\))+)\)/;

function clean(text: string) {
  return text.replace(/^[^\p{L}\p{N}]+/u, '').replace(/\*\*/g, '').trim();
}

function sectionOf(title: string): Section | undefined {
  return (Object.keys(sections) as Section[]).find(key => sections[key].test(title));
}

function split(item: Briefing) {
  const parts: Record<Section, string[]> = { analysis: [], news: [], events: [], other: [], indicators: [] };
  let section: Section = 'other';
  let close: RegExp | undefined;
  let hiddenTable = false;
  for (const raw of item.body_markdown.split(/\r?\n/)) {
    const line = raw.trim();
    if (close) {
      parts[section].push(raw);
      if (close.test(raw)) close = undefined;
      continue;
    }
    close = closingFence(line);
    if (close) {
      parts[section].push(raw);
      continue;
    }
    // 소제목 없이 표 머리글에만 지표 이름을 적은 표도 숨긴다.
    hiddenTable = line.includes('|') &&
      (hiddenTable || sectionOf(clean(line.replace(/^\|/, '').split('|')[0])) === 'indicators');
    if (hiddenTable) continue;
    if (!line || line === '---') {
      const lines = parts[section];
      if (lines.at(-1)?.includes('|')) lines.push('');
      continue;
    }
    if (/^#{4,6}\s/.test(line)) {
      parts[section].push(line);
      continue;
    }
    const heading = line.match(/^#{1,3}\s+(.+)/);
    if (heading || /^\*\*.+\*\*$/.test(line)) {
      const title = clean(heading?.[1] ?? line).replace(/^\d+[.)]\s+/, '');
      if (title === clean(item.title)) continue;
      const known = sectionOf(title);
      if (known) {
        section = known;
        continue;
      }
      if (heading) section = 'other';
    }
    if (section === 'indicators') {
      // 지표 표 밖의 설명은 기타에 남긴다.
      if (!line.includes('|')) parts.other.push(line);
    } else parts[section].push(raw.trimEnd());
  }
  return parts;
}

const eventTime = /(오전|오후)?\s*\b([01]?\d|2[0-3])(?::([0-5]\d)|시(?:\s*([0-5]?\d)분)?)/;
function eventDate(text: string, day: string) {
  const base = Date.parse(day.slice(0, 10));
  const year = Number(day.slice(0, 4));
  const dates = text.matchAll(/(?<![\d.])(?:(\d{4})[./년-]\s*)?(\d{1,2})([./월-])\s*(\d{1,2})(?!\d|%)일?/g);
  for (const date of dates) {
    const [label, explicitYear, month, separator, dayOfMonth] = date;
    // 연도 없는 점 표기는 괄호나 '일'이 있어야 일반 소수와 구별된다.
    if (separator === '.' && !explicitYear && !label.endsWith('일') &&
        !(text[date.index - 1] === '(' && text[date.index + label.length] === ')')) continue;
    const years = explicitYear ? [Number(explicitYear)] : [year, year - 1, year + 1];
    const [dayStart] = years.map(y => Date.UTC(y, Number(month) - 1, Number(dayOfMonth)))
      .filter(ms => new Date(ms).getUTCMonth() === Number(month) - 1)
      .sort((a, b) => Math.abs(a - base) - Math.abs(b - base));
    if (dayStart === undefined) continue;
    const time = text.match(eventTime);
    const elapsed = dayStart - base;
    const tone = elapsed < 0 ? 'past' : elapsed === 0 ? 'today' : elapsed <= 3 * 86400000 ? 'soon' : 'later';
    const highlight = { label, tone };
    if (!time) return { key: dayStart, highlight };
    let hour = Number(time[2]);
    if (time[1]) hour = hour % 12 + (time[1] === '오후' ? 12 : 0);
    return { highlight, key: dayStart + (hour * 60 + Number(time[3] ?? time[4] ?? 0) + 1) * 60000 };
  }
  return { key: Infinity, highlight: undefined };
}

function rows(lines: string[]) {
  const result: string[] = [];
  const divider = /^\|?\s*:?-{3,}:?\s*\|/;
  let indent = 0;
  for (const [i, raw] of lines.entries()) {
    const line = raw.trim();
    if (!line || /^#{4,6}\s/.test(line)) continue;
    const depth = raw.length - line.length;
    if (depth > indent && result.length) {
      result[result.length - 1] += '\n' + line.replace(bullet, '');
      continue;
    }
    indent = depth;
    if (!line.includes('|')) result.push(line.replace(bullet, ''));
    else if (!divider.test(line) && !divider.test(lines[i + 1]?.trim())) {
      result.push(line.split('|').map(s => s.trim()).filter(Boolean).join(' · '));
    }
  }
  return result;
}

// 중복 뉴스는 처음 전한 브리핑의 시각을 남기고 화면에는 최신순으로 보여 준다.
export function merge(items: Briefing[]) {
  const sources = new Set<string>();
  const analysis = [];
  const other = [];
  const events = [];
  const seenEvents = new Set<string>();
  const news: { title: string; href: string; summary: string; time: string; kind: Briefing['kind'] }[] = [];
  const titles = new Set<string>();
  const urls = new Set<string>();
  const parsed = items.map(item => ({ item, parts: split(item) }));
  for (const { item, parts } of parsed) {
    if (parts.analysis.length) {
      analysis.push({ item, body: parts.analysis.join('\n'), open: !sources.has(item.source) });
      sources.add(item.source);
    }
    // 본문이 모두 다른 구역으로 옮겨져 제목만 남은 기타는 표시하지 않는다.
    if (parts.other.some(line => line.trim() && !/^#{1,6}\s/.test(line))) other.push({ item, body: parts.other.join('\n') });
    for (const text of rows(parts.events)) {
      const date = eventDate(text, item.generated_at);
      const title = date.highlight ? text.replace(date.highlight.label, '').replace(eventTime, '') : text;
      const key = date.key + ':' + title.replace(/[\s*]+/g, '');
      if (seenEvents.has(key)) continue;
      seenEvents.add(key);
      events.push({ text, ...date });
    }
  }
  for (const { item, parts } of parsed.reverse()) {
    const articles = item.news_items ?? [];
    const byUrl = new Map([...articles].reverse().map(a => [a.url.trim(), a]));
    const byTitle = new Map([...articles].reverse().map(a => [a.title.trim(), a]));
    function add(title: string, url: string, summary = '') {
      title = title.trim();
      url = url.trim();
      if (!title || titles.has(title) || (url && urls.has(url))) return;
      titles.add(title);
      if (url) urls.add(url);
      const href = /^https?:\/\//i.test(url) && URL.canParse(url) ? url : '';
      news.push({ title, href, summary, time: item.generated_at, kind: item.kind });
    }
    for (const line of rows(parts.news)) {
      const match = line.match(link);
      const [first, ...details] = line.split('\n');
      const [title, ...description] = first.split(/\s+—\s+/);
      const plain = title.replace(link, '$1').replace(/\*\*/g, '').trim();
      const headline = match?.[1] === '기사'
        ? title.replace(link, '').replace(/\*\*/g, '').trim() || plain : plain;
      const article = byUrl.get(match?.[2] ?? '') ?? byTitle.get(headline);
      const summary = [description.join(' — '), ...details].filter(Boolean).join(' ');
      add(headline, match?.[2] ?? article?.url ?? '', summary.replace(/\*\*/g, ''));
    }
    for (const article of articles) add(article.title, article.url);
  }
  news.sort((a, b) => Date.parse(b.time) - Date.parse(a.time));
  return { analysis, news, events: events.sort((a, b) => a.key - b.key), other };
}
