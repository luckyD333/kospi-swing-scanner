'use client';

import { useEffect, useState } from 'react';
import { formatKST } from '@/lib/judge';
import type { Panel } from '@/lib/api';
import type { DisclosureObservation } from '@/types/llm-judgment';
import { type Flow, type FlowSummary, signed, unavailable } from '@/lib/detail-view';
import type { DetailBar } from './DetailPriceChart';
import { FlowBars } from './DetailCharts';
import { DetailItem } from './DetailSection';
import styles from './Detail.module.css';

export type Document = {
  title: string; date: string; source: string; url: string | null; original: boolean;
  clauses: string[];
  importance?: string | null;
  // 공시 금액 슬롯. 금액 파싱은 제공하지 않으므로 항상 null(미제공)이다.
  amount?: number | null;
  sentiment?: string | null;
};
type Data = {
  chart: DetailBar[];
  flow: Flow[];
  disclosure: Document[];
  news: Document[];
};
// 공시 응답은 문서와 관측 결과(보류·만료·오류)를 함께 준다. 헤더 가격은 스냅샷만 쓰므로 quote 조회는 없다.
export type Sections = { [K in keyof Data]?: {
  data: Data[K]; fetched_at: string; observation?: DisclosureObservation;
} | null };

export function useAnalysis(ticker: string, refresh: number) {
  const [sections, setSections] = useState<Sections>({});
  useEffect(() => {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 18000);
    let active = true;
    for (const key of ['flow', 'chart', 'disclosure', 'news'] as const) {
      fetch(`${process.env.NEXT_PUBLIC_API_URL ?? ''}/api/stocks/${encodeURIComponent(ticker)}/analysis/${key}`, { signal: controller.signal })
        .then(async response => {
          const body = await response.json().catch(() => null);
          if (response.ok) return body;
          // 공시 조회 실패도 관측 상태(unavailable)를 담고 오면 그대로 적용한다.
          if (key === 'disclosure' && body?.observation) {
            return { data: body.data ?? [], fetched_at: body.fetched_at, observation: body.observation };
          }
          return null;
        })
        .catch(() => null)
        .then(result => {
          if (active) setSections(prev => ({ ...prev, [key]: result }));
        });
    }
    return () => { active = false; clearTimeout(timer); controller.abort(); };
  }, [ticker, refresh]);
  return sections;
}

function day(value: string) {
  return value.replace(/^(\d{4})(\d{2})(\d{2})$/, '$1.$2.$3');
}

function FlowTable({ rows }: { rows: Flow[] }) {
  return <div className={styles.tableWrap}>
    <table>
      <thead><tr>{['일자', '외국인', '기관', '개인'].map(label => <th key={label}>{label}</th>)}</tr></thead>
      <tbody>{rows.map(r => <tr key={r.date}><th scope="row">{day(r.date).slice(5)}</th>
        {[r.foreign, r.institution, r.individual].map((v, i) =>
          <td key={i} style={{ color: !v ? undefined : v > 0 ? 'var(--gain)' : 'var(--loss)' }}>
            {v == null ? '—' : signed(v)}
          </td>)}
      </tr>)}</tbody>
    </table>
  </div>;
}

export function FlowSection({ sections, saved, flow, flowReason }: {
  sections: Sections; saved?: Sections; flow: FlowSummary; flowReason: string;
}) {
  const source = sections.flow ?? saved?.flow;
  const meta = source && formatKST(source.fetched_at) + (sections.flow ? ' 조회' : ' 저장본')
    + (sections.flow === null ? ' · 최신 조회 실패' : '');
  return <DetailItem item="flow" title="투자자별 순매수 (주)" meta={meta}>
    <FlowBars flow={flow} reason={flowReason} />
    {source?.data.length ? <FlowTable rows={source.data} />
      : <p className={styles.meta}>{unavailable(flowReason)}</p>}
  </DetailItem>;
}

type Evidence = NonNullable<Panel['evidence']>[number];

function mergedDocuments(items: Document[], evidence: Evidence[]) {
  // 원문 URL 또는 제목이 같은 panel evidence 는 같은 문서에 병합하고 중복 표시하지 않는다.
  const merged = items.map(item => ({ ...item, evidence: [] as Evidence[] }));
  const extra: (Document & { evidence: Evidence[] })[] = [];
  for (const item of evidence) {
    const target = merged.find(doc =>
      (item.url && doc.url === item.url) || doc.title === item.title);
    if (target) {
      target.evidence.push(item);
    } else {
      extra.push({
        title: item.title, date: formatKST(item.published_at), source: item.source,
        url: item.url, original: true, clauses: [], evidence: [item],
      });
    }
  }
  return [...merged, ...extra];
}

function Documents({ items, kind }: { items: ReturnType<typeof mergedDocuments>; kind: string }) {
  return items.map((item, i) => <details key={i}>
    <summary>
      {item.importance && <span data-importance={item.importance}>중요 공시 · {item.importance} </span>}
      {item.sentiment && <span>{item.sentiment} </span>}
      {item.title}
    </summary>
    <p className={styles.meta}>{item.source} {item.date} · {item.original ? '원문 발췌' : '원문 미확인'}
      {kind === 'disclosure' && ' · 금액 미제공'}
      {item.url && <> · <a href={item.url} target="_blank" rel="noopener noreferrer">원문 보기</a></>}</p>
    {item.clauses.length ? item.clauses.map((text, j) => <p key={j}>{text}</p>)
      : item.evidence.length === 0
        && <p className={styles.meta}>{unavailable('본문 미제공')}</p>}
    {item.evidence.map((evidence, j) => <div key={j}>
      <p className={styles.meta}>Muse 분석 근거 · {evidence.section}</p>
      <p>{evidence.clause}</p>
      <p>영향 · {evidence.impact}</p>
    </div>)}
  </details>);
}

export function DocumentsSection({ sections, saved, evidence }: {
  sections: Sections; saved?: Sections; evidence?: Panel['evidence'];
}) {
  const items = [
    { key: 'disclosure', label: '공시', source: sections.disclosure ?? saved?.disclosure },
    { key: 'news', label: '뉴스', source: sections.news ?? saved?.news },
  ] as const;
  return <div className={styles.deep}>
    {items.map(({ key, label, source }) => {
      const meta = source && formatKST(source.fetched_at) + (sections[key] ? ' 조회' : ' 저장본')
        + (sections[key] === null ? ' · 최신 조회 실패' : '');
      const reason = source ? '문서 없음' : sections[key] === null ? '조회 실패' : '조회 중';
      const documents = mergedDocuments(source?.data ?? [],
        (evidence ?? []).filter(item => item.kind === key));
      return <DetailItem item={key} title={label} key={key} meta={meta}>
        {documents.length ? <Documents items={documents} kind={key} />
          : <p className={styles.meta}>{unavailable(reason)}</p>}
      </DetailItem>;
    })}
  </div>;
}
