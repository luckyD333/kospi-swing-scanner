import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import Link from 'next/link';
import { formatChange, formatPrice } from '@/lib/judge';
import { fetchScreenStock } from '@/lib/api';
import type { Sort, SortKey } from '@/lib/judge-screen';
import { marketLabel } from '@/lib/labels';
import { llmNotice } from '@/lib/llm-judgments';
import { decisionLabels, judgmentFor } from '@/lib/plan-judgments';
import { ts } from '@/lib/typography';
import { LlmCell, PassedOnlyButton } from '@/components/LlmVerdict';
import page from '@/components/Page.module.css';
import type { ScreenList, ScreenListStock, ScreenStock } from '@/types/judge-screen';
import type { PlanJudgmentsResponse } from '@/types/plan-judgments';
import StockReport from './StockReport';
import styles from './screen.module.css';

type Shared = { labels: Map<string, string>; generatedAt: string; judgments?: PlanJudgmentsResponse | null };

// 펼친 행의 상세. 펼칠 때와 새 배치 결과가 나왔을 때 받는다.
function StockDetail({ code, labels, generatedAt, judgments }: Shared & { code: string }) {
  const [stock, setStock] = useState<ScreenStock | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    fetchScreenStock(code, signal).then(next => {
      if (signal.aborted) return;
      setStock(next);
      setFailed(false);
    }, () => {
      if (!signal.aborted) setFailed(true);
    });
    return () => controller.abort();
  }, [code, generatedAt]);
  return (
    <>
      {failed ? <p role="alert">상세를 불러오지 못했습니다. 행을 접었다가 다시 펼쳐 주세요.</p>
        : !stock && <p className={styles.meta}>상세를 불러오는 중입니다.</p>}
      {stock && <StockReport stock={stock} labels={labels} judgment={judgmentFor(judgments, stock)} />}
    </>
  );
}

export function StockRow({ stock: s, ids, expanded, toggle, ...shared }: Shared & {
  stock: ScreenListStock; ids: string[]; expanded: boolean; toggle: () => void;
}) {
  const { labels, judgments } = shared;
  const judgment = judgmentFor(judgments, s);
  const change = s.pct_change ?? 0;
  // 표에는 선택한 조건을 우선해 하나만 보여 주고 전체 이름은 펼친 상세에 둔다.
  const first = s.matched.find(id => ids.includes(id)) ?? s.matched[0];
  const plan = s.plan;
  const allowed = plan?.trade_allowed;
  return (
    <>
      <tr className={styles.stock} onClick={toggle}>
        <th scope="row">
          <button aria-expanded={expanded}>{expanded ? '▾' : '▸'} {s.name}</button>
          <p className={styles.meta}>
            {s.code} · {marketLabel(s.market)} ·{' '}
            <Link href={`/signals/${encodeURIComponent(s.code)}`} prefetch={false}
              aria-label={s.name + ' 상세 보기'} onClick={event => event.stopPropagation()}>상세 보기</Link>
          </p>
        </th>
        <td className={styles.num}>{formatPrice(s.price)}</td>
        <td className={styles.num} style={{ color: change > 0 ? 'var(--gain)' : change < 0 ? 'var(--loss)' : 'var(--flat)' }}>
          {formatChange(s.pct_change)}
        </td>
        <td><LlmCell summary={s.llm ?? undefined} /></td>
        <td className={styles.num} style={{ ...ts('numeric-md'), fontSize: 14 }}>{s.score ?? '-'}</td>
        <td>{s.stage_name}{s.stage_sub && ' · ' + s.stage_sub}<p>{s.verdict}</p></td>
        <td>
          {first ? labels.get(first) ?? first : '-'}
          {s.matched.length > 1 && ` 외 ${s.matched.length - 1}개`}
        </td>
        <td>{s.masters.representative}</td>
        <td>{plan ? <>
          {allowed != null && <p style={{ color: allowed ? 'var(--ink)' : 'var(--muted)' }}>{allowed ? '매매 허용' : '매매 차단'}</p>}
          {judgment && <p className={styles.meta}>LLM {decisionLabels[judgment.decision]} · 주문 미반영</p>}
        </> : '-'}</td>
      </tr>
      {expanded && <tr><td colSpan={9}>
        <section className={styles.detail} aria-label={s.name + ' 상세'}>
          <StockDetail code={s.code} {...shared} />
        </section>
      </td></tr>}
    </>
  );
}

// passedOnly 는 지금 고른 값이고 listPassedOnly 는 data 를 받을 때의 값이다. pending 이면 새 목록을 받는 중이다.
export default function Results({
  data, ids, labels, judgments, sort, onSort, passedOnly, onPassedOnly, pending, listPassedOnly,
}: {
  data: ScreenList; ids: string[]; labels: Map<string, string>; judgments?: PlanJudgmentsResponse | null;
  sort: Sort; onSort: (sort: Sort) => void; passedOnly: boolean; onPassedOnly: (value: boolean) => void;
  pending: boolean; listPassedOnly: boolean;
}) {
  const { stocks } = data;
  const passUnknown = listPassedOnly && !data.llm_available;
  const [open, setOpen] = useState<string | null>(null);
  const [atEnd, setAtEnd] = useState(false);
  const scrollRef = useRef<HTMLDivElement>(null);
  function syncAtEnd() {
    const el = scrollRef.current;
    if (el) setAtEnd(el.scrollLeft + el.clientWidth >= el.scrollWidth - 1);
  }

  useLayoutEffect(() => {
    syncAtEnd();
    window.addEventListener('resize', syncAtEnd);
    return () => window.removeEventListener('resize', syncAtEnd);
  }, [stocks, passedOnly]);

  function header(key: SortKey, title: string) {
    const active = key === sort.key;
    return <th className={key === 'ai' ? undefined : styles.num} aria-sort={active ? sort.desc ? 'descending' : 'ascending' : undefined}>
      <button onClick={() => onSort({ key, desc: !active || !sort.desc })}>
        {title} {active ? sort.desc ? '↓' : '↑' : '↕'}
      </button>
    </th>;
  }

  return (
    <section>
      <h2 aria-live="polite" style={ts('title-md')}>
        {passUnknown ? '결과 확인 불가' : `결과 ${stocks.length}종목`}
        {pending && <span className={styles.meta}> · 새 목록을 받는 중</span>}
      </h2>
      {!data.llm_available && <p role="alert">AI 판정을 불러오지 못했습니다.</p>}
      <div className={page.toolbar}>
        <span className={styles.meta}>{llmNotice}</span>
        <div className="filters">
          <PassedOnlyButton active={passedOnly} onChange={onPassedOnly}
            available={data.llm_available || passedOnly || listPassedOnly} />
        </div>
      </div>
      {!stocks.length ? <p>{passUnknown ? 'AI 판정 통과 여부를 확인할 수 없습니다.'
        : listPassedOnly ? 'AI 판정을 통과한 종목이 없습니다.'
        : data.qualified_only ? '기본 목록 기준을 충족하는 종목이 없습니다.'
        : `선택한 조건을 충족하는 종목이 없습니다. 확인 불가로 제외된 종목은 ${data.unknown_count}개입니다.`}</p> :
        <>
          <p className={styles.hint}>옆으로 밀어 보기</p>
          <div ref={scrollRef} className={styles.scroll} data-at-end={atEnd} onScroll={syncAtEnd}>
            <table aria-label="기술 분석 결과">
              <thead><tr>
                <th>종목 / 코드</th>{header('price', '현재가')}{header('pct_change', '등락률')}
                {header('ai', '신뢰도')}{header('score', '점수')}<th>단계와 판정</th><th>충족 조건</th>
                <th>거장 판정</th><th>계획 상태</th>
              </tr></thead>
              <tbody>
                {stocks.map(s =>
                  <StockRow key={s.code} stock={s} ids={ids} labels={labels} expanded={open === s.code}
                    judgments={judgments} generatedAt={data.generated_at}
                    toggle={() => setOpen(open === s.code ? null : s.code)} />)}
              </tbody>
            </table>
          </div>
        </>}
    </section>
  );
}
