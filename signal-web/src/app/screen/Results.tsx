import { useLayoutEffect, useRef, useState } from 'react';
import Link from 'next/link';
import PriceRange from '@/components/PriceRange';
import { formatChange, formatPrice } from '@/lib/judge';
import { compareStocks, type SortKey } from '@/lib/judge-screen';
import { marketLabel } from '@/lib/labels';
import { decisionLabels, judgmentFor } from '@/lib/plan-judgments';
import { ts } from '@/lib/typography';
import type { ScreenStock, Votes } from '@/types/judge-screen';
import type { PlanJudgment, PlanJudgmentsResponse } from '@/types/plan-judgments';
import StockReport from './StockReport';
import styles from './screen.module.css';

type Tags = { ids: string[]; labels: Map<string, string> };

function summary(v: Votes) {
  return `매수 ${v.buy} · 중립 ${v.neutral} · 매도 ${v.sell} · 유보 ${v.hold}`;
}

export function StockRow({ stock: s, ids, labels, expanded, toggle, judgment }: Tags & {
  stock: ScreenStock; expanded: boolean; toggle: () => void; judgment?: PlanJudgment;
}) {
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
        <td className={styles.num} style={{ ...ts('numeric-md'), fontSize: 14 }}>{s.score ?? '-'}</td>
        <td>{s.stage_name}{s.stage_sub && ' · ' + s.stage_sub}<p>{s.verdict}</p></td>
        <td>
          {first ? labels.get(first) ?? first : '-'}
          {s.matched.length > 1 && ` 외 ${s.matched.length - 1}개`}
        </td>
        <td className={styles.num}>{s.votes24.buy}/24</td>
        <td className={styles.num}>{s.masters.buy}/12</td>
        <td>{plan ? <>
          <p style={allowed == null ? undefined : { color: allowed ? 'var(--ink)' : 'var(--muted)' }}>
            {(allowed == null ? '' : allowed ? '매매 허용 · ' : '매매 차단 · ')
              + `손익비 ${plan.rr}` + (plan.target_estimated ? ' (추정)' : '')}
          </p>
          {judgment && <p className={styles.meta}>LLM {decisionLabels[judgment.decision]} · 주문 미반영</p>}
        </> : '-'}</td>
      </tr>
      {expanded && <tr><td colSpan={9}>
        <section className={styles.detail} aria-label={s.name + ' 상세'}>
          <div className={styles.overview}>
            {plan && <PriceRange price={s.price} entry={plan.entry} stop={plan.stop} target={plan.target}
              estimated={plan.target_estimated} />}
            <p>규칙 24명 · {summary(s.votes24)}</p>
            <p>거장 12명 · {summary(s.masters)}</p>
            <p><strong>{s.masters.representative}</strong></p>
          </div>
          <StockReport stock={s} labels={labels} judgment={judgment} />
        </section>
      </td></tr>}
    </>
  );
}

export default function Results({ stocks, ids, labels, unknownCount, judgments }: Tags & {
  stocks: ScreenStock[]; unknownCount: number; judgments?: PlanJudgmentsResponse | null;
}) {
  const [open, setOpen] = useState<string | null>(null);
  const [atEnd, setAtEnd] = useState(false);
  const [sort, setSort] = useState<{ key: SortKey; desc: boolean }>({ key: 'score', desc: true });

  const scrollRef = useRef<HTMLDivElement>(null);
  function syncAtEnd() {
    const el = scrollRef.current;
    if (el) setAtEnd(el.scrollLeft + el.clientWidth >= el.scrollWidth - 1);
  }

  useLayoutEffect(() => {
    syncAtEnd();
    window.addEventListener('resize', syncAtEnd);
    return () => window.removeEventListener('resize', syncAtEnd);
  }, [stocks]);

  function header(key: SortKey, title: string) {
    const active = key === sort.key;
    return <th className={styles.num} aria-sort={active ? sort.desc ? 'descending' : 'ascending' : undefined}>
      <button onClick={() => setSort({ key, desc: !active || !sort.desc })}>
        {title} {active ? sort.desc ? '↓' : '↑' : '↕'}
      </button>
    </th>;
  }

  return (
    <section>
      <h2 aria-live="polite" style={ts('title-md')}>결과 {stocks.length}종목</h2>
      {!stocks.length ? <p>선택한 조건을 충족하는 종목이 없습니다. 확인 불가로 제외된 종목은 {unknownCount}개입니다.</p> :
        <>
          <p className={styles.hint}>옆으로 밀어 보기</p>
          <div ref={scrollRef} className={styles.scroll} data-at-end={atEnd} onScroll={syncAtEnd}>
            <table aria-label="스크리너 결과">
              <thead><tr>
                <th>종목 / 코드</th>{header('price', '현재가')}{header('pct_change', '등락률')}
                {header('score', '점수')}<th>단계와 판정</th><th>충족 조건</th>
                {header('votes24', '규칙 24명 매수')}{header('masters', '거장 12명 매수')}
                <th>매매 계획</th>
              </tr></thead>
              <tbody>
                {[...stocks].sort(compareStocks(sort.key, sort.desc)).map(s =>
                  <StockRow key={s.code} stock={s} ids={ids} labels={labels} expanded={open === s.code}
                    judgment={judgmentFor(judgments, s)}
                    toggle={() => setOpen(open === s.code ? null : s.code)} />)}
              </tbody>
            </table>
          </div>
        </>}
    </section>
  );
}
