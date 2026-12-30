import { closingFence } from './fence';
import type { Briefing } from '@/types/muse-market';

// 앱마다 '3줄 해석', '다가오는 주요 일정 (KST)'처럼 소제목을 조금씩 다르게 보낸다.
const sections = {
  analysis: /^(?:(?:(?:시장|시황)\s*)?(?:\d+\s*줄\s*)?해석|섹터\s*(?:해석|전망)|(?:예상\s*)?(?:주목(?:할)?|(?:강세|약세)(?:\s*[·ㆍ・/&,]\s*(?:강세|약세))?)\s*(?:예상\s*)?섹터)(?=$|[:\s(·&/])/,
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

// '주목 섹터 관련 뉴스'처럼 해석 이름으로 시작해도 뉴스·일정을 모은 소제목은 해석이 아니다.
function isListing(title: string) {
  return sections.analysis.test(title) && /^[^:(]*(?:뉴스|헤드라인|속보|일정)/.test(title);
}

function sectionOf(title: string): Section | undefined {
  if (isListing(title)) return undefined;
  return (Object.keys(sections) as Section[]).find(key => sections[key].test(title));
}

// '미국 12/28(월) 정규장 마감 · 나스닥 상승'처럼 날짜와 장 상황을 적은 소제목은 시장 해석의 제목으로 본다.
// 점 표기는 '2.5%' 같은 소수와 헷갈리므로 eventDate가 인정하는 날짜이거나 요일이 붙은 것만 날짜로 본다.
function isSessionTitle(title: string, day: string) {
  return (eventDate(title, day).highlight || /(?<![\d.])\d{1,2}\.\s*\d{1,2}\s*\([월화수목금토일]\)/.test(title))
    && /미국|뉴욕|한국|국내|증시|정규장|시장|코스피|코스닥|나스닥|(?:^|\s)장\s*마감/.test(title)
    && /마감|개장|장중|장전/.test(title)
    && !/뉴스|헤드라인|속보|일정|지표|특징주|공시|실적|청약/.test(title);
}

// 글머리 기호와 강조, 띄어쓰기, 끝 마침표만 다른 문장은 같은 문장으로 본다. 물음표와 느낌표는 뜻이 달라 구별한다.
function sentences(line: string) {
  return line.trim().replace(bullet, '').split(/(?<=[.!?])\s+/)
    .map(s => s.replace(/[\s*]+/g, '').replace(/(?<!\.)\.$/, '')).filter(Boolean);
}

// 이미 보여 준 문장만으로 된 줄과, 아래에 본문이 없는 소제목을 뺀다. 표와 코드 블록은 그대로 둔다.
function prune(lines: string[], shown = new Set<string>()) {
  const result: string[] = [];
  let titles: { level: number; line: string }[] = [];
  let close: RegExp | undefined;
  for (const line of lines) {
    const level = close ? 0 : line.match(/^\s*(#{1,6})\s/)?.[1].length ?? 0;
    if (level) {
      titles = [...titles.filter(t => t.level < level), { level, line }];
      continue;
    }
    if (close) {
      if (close.test(line)) close = undefined;
    } else {
      close = closingFence(line);
      if (!close && !line.includes('|')) {
        const parts = sentences(line);
        if (parts.length && parts.every(s => shown.has(s))) continue;
      }
    }
    if (line.trim()) {
      result.push(...titles.map(t => t.line));
      titles = [];
    }
    result.push(line);
  }
  return result.some(line => line.trim()) ? result : [];
}

function split(item: Briefing) {
  const parts: Record<Section, string[]> = { analysis: [], news: [], events: [], other: [], indicators: [] };
  let section: Section = 'other';
  let close: RegExp | undefined;
  let hiddenTable = false;
  // 장 상황 소제목은 바로 아래에 본문이 있을 때만 남긴다.
  let caption = '';
  function push(line: string) {
    if (caption) parts[section].push(caption);
    caption = '';
    parts[section].push(line);
  }
  for (const raw of item.body_markdown.split(/\r?\n/)) {
    const line = raw.trim();
    if (close) {
      push(raw);
      if (close.test(raw)) close = undefined;
      continue;
    }
    close = closingFence(line);
    if (close) {
      push(raw);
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
      push(line);
      continue;
    }
    const heading = line.match(/^#{1,3}\s+(.+)/);
    if (heading || /^\*\*.+\*\*$/.test(line)) {
      const title = clean(heading?.[1] ?? line).replace(/^\d+[.)]\s+/, '');
      const repeated = title === clean(item.title);
      if (heading && !sectionOf(title) && isSessionTitle(title, item.generated_at)) {
        section = 'analysis';
        caption = repeated ? '' : line;
        continue;
      }
      if (repeated) continue;
      const known = sectionOf(title);
      const listing = isListing(title);
      if (known || heading || listing) caption = '';
      if (known) {
        section = known;
        continue;
      }
      if (heading || listing) section = 'other';
    }
    if (section === 'indicators') {
      // 지표 표 밖의 설명은 기타에 남긴다.
      if (!line.includes('|')) parts.other.push(line);
    } else push(raw.trimEnd());
  }
  return parts;
}

const eventTime = /(오전|오후)?\s*\b([01]?\d|2[0-3])(?::([0-5]\d)|시(?:\s*([0-5]?\d)분)?)/;
// 날짜 바로 뒤의 기간 기호와 숫자. 그 숫자가 시각이면 기간이 아니다.
const rangeEnd = /^\s*(?:\([월화수목금토일]\))?\s*[~∼–-]\s*(?!(?:[01]?\d|2[0-3])(?::[0-5]\d|시))\d/;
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
    if (!time) return { key: dayStart, day: dayStart, highlight };
    let hour = Number(time[2]);
    if (time[1]) hour = hour % 12 + (time[1] === '오후' ? 12 : 0);
    return { highlight, day: dayStart, key: dayStart + (hour * 60 + Number(time[3] ?? time[4] ?? 0) + 1) * 60000 };
  }
  return { key: Infinity, day: undefined, highlight: undefined };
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
  const news: { title: string; href: string; summary: string; time: string }[] = [];
  const titles = new Set<string>();
  const urls = new Set<string>();
  const parsed = items.map(item => {
    const parts = split(item);
    return { item, parts: { ...parts, analysis: prune(parts.analysis) } };
  });
  const scheduled = new Set<string>();
  for (const { item, parts } of parsed) {
    if (parts.analysis.length) {
      analysis.push({ item, body: parts.analysis.join('\n'), open: !sources.has(item.source) });
      sources.add(item.source);
    }
    // 같은 브리핑의 시장 해석에 이미 있는 문장과 제목만 남은 기타는 표시하지 않는다.
    const rest = prune(parts.other, new Set(parts.analysis.flatMap(sentences)));
    if (rest.length) other.push({ item, body: rest.join('\n') });
    // 브리핑은 최신순이다. 앱마다 일정이 있는 첫 브리핑만 써서 옛 일정이 겹치지 않게 한다.
    const schedule = scheduled.has(item.source) ? [] : rows(parts.events);
    if (schedule.length) scheduled.add(item.source);
    for (const text of schedule) {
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
      news.push({ title, href, summary, time: item.generated_at });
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

export function groupEvents(events: ReturnType<typeof merge>['events'], now = Date.now()) {
  // 일정의 day 는 UTC 자정 값이므로 오늘도 한국 날짜의 UTC 자정으로 바꿔 비교한다.
  const today = Math.floor((now + 9 * 3600000) / 86400000) * 86400000;
  const groups = new Map<number, { label: string; today: boolean; items: string[] }>();
  for (const { text, day, highlight } of events) {
    let title = text.replaceAll('**', '');
    // 기간은 시작 날짜를 떼면 뜻이 깨지므로 원문을 남긴다.
    if (highlight && title.startsWith(highlight.label) && !rangeEnd.test(title.slice(highlight.label.length))) {
      title = title.slice(highlight.label.length);
    }
    title = title.replace(/^\s*\([월화수목금토일]\)/, '')
      .replace(new RegExp('(' + eventTime.source + ')\\s*:'), '$1')
      .replace(/^[\s:·]+/, '');
    const id = day ?? Infinity;
    let group = groups.get(id);
    if (!group) {
      const date = day === undefined ? undefined : new Date(day);
      const label = date
        ? `${date.getUTCMonth() + 1}/${date.getUTCDate()} ${'일월화수목금토'[date.getUTCDay()]}` : '날짜 미정';
      groups.set(id, group = { label, today: day === today, items: [] });
    }
    group.items.push(title || text);
  }
  // 23:59의 정렬 값은 다음 날 0시와 같아 events 순서만으로는 날짜 순서가 보장되지 않는다.
  return [...groups].sort(([a], [b]) => a - b).map(([, group]) => group);
}
