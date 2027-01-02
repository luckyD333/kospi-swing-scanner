'use client';

import { useEffect, useState } from 'react';
import { formatKST, formatPrice } from '@/lib/judge';
import type { Panel } from '@/lib/api';
import type { DisclosureObservation } from '@/types/llm-judgment';
import { type Flow, type FlowSummary, signed, unavailable } from '@/lib/detail-view';
import { FlowBars } from './DetailCharts';
import { DetailItem } from './DetailSection';
import styles from './Detail.module.css';

type Bar = { date: string; close: number; volume: number };
type Document = {
  title: string; date: string; source: string; url: string | null; original: boolean;
  clauses: string[]; importance?: string | null;
};
type Data = {
  chart: Bar[];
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

function Chart({ bars }: { bars: Bar[] }) {
  const [index, setIndex] = useState<number>();
  const prices = bars.map(b => b.close);
  const last = bars.length - 1;
  const current = Math.min(last, index ?? last);
  const bar = bars[current];
  // 전체 표시 구간 종가에 대한 최소제곱 추세선
  const mean = prices.reduce((a, b) => a + b, 0) / bars.length;
  const slope = last ? prices.reduce((sum, price, i) => sum + (i - last / 2) * price, 0)
    / prices.reduce((sum, _, i) => sum + (i - last / 2) ** 2, 0) : 0;
  const start = mean - slope * last / 2;
  const end = mean + slope * last / 2;
  const high = Math.max(start, end, ...prices);
  const low = Math.min(start, end, ...prices);
  const x = (i: number) => i * 500 / Math.max(1, last);
  const y = (p: number) => high === low ? 96 : 172 - 152 * (p - low) / (high - low);
  return <div className={styles.chart} onPointerLeave={() => setIndex(undefined)}>
    <p><strong>{day(bar.date)} · {formatPrice(bar.close)}</strong>거래량 {bar.volume.toLocaleString('ko-KR')}주</p>
    <p>{bars.length}일 종가 · 점선은 추세선 <span>거래일당 {slope > 0 ? '+' : ''}{slope.toLocaleString('ko-KR', { maximumFractionDigits: 1 })}원</span></p>
    <svg viewBox="-5 0 600 210" role="img" aria-label={`종가 추이 ${day(bars[0].date)}부터 ${day(bars[last].date)}까지`}>
      {[high, (low + high) / 2, low].map((value, i) => <g key={i}>
        <line x2="500" y1={20 + i * 76} y2={20 + i * 76} stroke="var(--hairline)" />
        <text x="595" y={25 + i * 76} textAnchor="end">{Math.round(value).toLocaleString('ko-KR')}</text>
      </g>)}
      <polyline points={prices.map((p, i) => `${x(i)},${y(p)}`).join(' ')} fill="none" stroke="var(--accent)" strokeWidth="2" vectorEffect="non-scaling-stroke" />
      <line x2="500" y1={y(start)} y2={y(end)} stroke="var(--muted)" strokeWidth="1.5" strokeDasharray="5 4" />
      <line x1={x(current)} x2={x(current)} y1="12" y2="180" stroke="var(--hairline-strong)" />
      <circle cx={x(current)} cy={y(bar.close)} r="5" fill="var(--ink)" />
      <text y="204">{day(bars[0].date)}</text>
      <text x="500" y="204" textAnchor="end">{day(bars[last].date)}</text>
    </svg>
    <input type="range" min={0} max={last} value={current} aria-label="거래일별 종가"
      aria-valuetext={day(bar.date) + ' ' + formatPrice(bar.close)}
      onPointerMove={event => {
        const rect = event.currentTarget.getBoundingClientRect();
        setIndex(Math.max(0, Math.round((event.clientX - rect.left) / rect.width * last)));
      }}
      onChange={event => setIndex(Number(event.target.value))} />
  </div>;
}

function Documents({ items }: { items: Document[] }) {
  return items.map((item, i) => <details key={i}>
    <summary>{item.title}</summary>
    <p className={styles.meta}>{item.source} {item.date} · {item.original ? '원문 발췌' : '원문 미확인'}
      {item.url && <> · <a href={item.url} target="_blank" rel="noopener noreferrer">원문 보기</a></>}</p>
    {item.clauses.length ? item.clauses.map((text, j) => <p key={j}>{text}</p>)
      : <p className={styles.meta}>{unavailable('본문 미제공')}</p>}
  </details>);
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

export default function DeepAnalysis({ sections, saved, evidence, flow, flowReason }: {
  sections: Sections; saved?: Sections; evidence?: Panel['evidence'];
  flow: FlowSummary; flowReason: string;
}) {
  const items = [
    { key: 'chart', label: '일봉 차트', source: sections.chart ?? saved?.chart },
    { key: 'flow', label: '투자자별 순매수 (주)', source: sections.flow ?? saved?.flow },
    { key: 'disclosure', label: '공시 세부조항', source: sections.disclosure ?? saved?.disclosure },
    { key: 'news', label: '뉴스 원문', source: sections.news ?? saved?.news },
  ] as const;
  return <div className={styles.deep}>
    {items.map(({ key, label, source }) => {
      const meta = source && formatKST(source.fetched_at) + (sections[key] ? ' 조회' : ' 저장본')
        + (sections[key] === null ? ' · 최신 조회 실패' : '');
      const reason = source ? (key === 'chart' ? '일봉 데이터 없음' : '문서 없음')
        : sections[key] === null ? '조회 실패' : '조회 중';
      return <DetailItem item={key} title={label} key={key} meta={meta}>
        {key === 'flow' ? <>
          <FlowBars flow={flow} reason={flowReason} />
          {source?.data.length ? <FlowTable rows={source.data} />
            : <p className={styles.meta}>{unavailable(reason)}</p>}
        </> : !source?.data.length ? <p className={styles.meta}>{unavailable(reason)}</p>
          : key === 'chart' ? <Chart bars={source.data} />
          : <Documents items={source.data} />}
        {evidence?.filter(item => item.kind === key).map((item, i) => <details key={i}>
          <summary>{item.title}</summary>
          <p className={styles.meta}>Muse 분석 근거 · {item.source} · {formatKST(item.published_at)} · <a href={item.url} target="_blank" rel="noopener noreferrer">원문 보기</a></p>
          <p>{item.section} · {item.clause}</p>
          <p>영향 · {item.impact}</p>
        </details>)}
      </DetailItem>;
    })}
  </div>;
}
