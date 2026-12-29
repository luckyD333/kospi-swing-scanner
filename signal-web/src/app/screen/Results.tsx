import { useLayoutEffect, useRef, useState } from 'react';
import { formatChange, formatPrice } from '@/lib/judge';
import { compareStocks, readableText, type SortKey } from '@/lib/judge-screen';
import { marketLabel } from '@/lib/labels';
import { ts } from '@/lib/typography';
import type { ScreenStock, Votes } from '@/types/judge-screen';
import styles from './screen.module.css';

type Tags = { ids: string[]; labels: Map<string, string> };

function summary(v: Votes) {
  return <>매수 {v.buy} · 중립 {v.neutral}<br />매도 {v.sell} · 유보 {v.hold}</>;
}

function levels(items: ScreenStock['supports']) {
  return items.map(l => formatPrice(l.price) + ' (' + l.strength + '%)').join(' · ') || '-';
}

const inputLabels: Record<string, string> = {
  integration: '종목 종합 정보', trend: '투자자별 수급', disclosure: '공시', news: '뉴스',
  finance_annual: '연간 재무', finance_quarter: '분기 재무', index_bars: '지수 일봉',
};

function ConditionTags({ ids, labels }: Tags) {
  if (!ids.length) return <>없음</>;
  return <div className={styles.tags}>{ids.map(id => <span key={id}>{labels.get(id) ?? id}</span>)}</div>;
}

function Detail({ stock: s, labels }: { stock: ScreenStock; labels: Tags['labels'] }) {
  const missingDisclosure = s.missing_inputs.includes('disclosure');
  return (
    <section className={styles.detail} aria-label={s.name + ' 상세'}>
      <strong>{s.name} · {s.base_date} 확정 일봉 기준 {s.intraday_excluded && '(당일 봉 제외)'}</strong>
      <div className={styles.grid}>
        <div>
          <h3>체크리스트</h3>
          {s.checklist.map(({ label, ok }) => <p key={label}>
            <span style={{ color: ok == null ? 'var(--muted)' : ok ? 'var(--quality-good)' : 'var(--quality-bad)' }}>
              {ok == null ? '확인 불가' : ok ? '충족' : '미충족'}
            </span> · {readableText(label)}
          </p>)}
        </div>
        <div>
          <p>지지 {levels(s.supports)}</p>
          <p>저항 {levels(s.resistances)}</p>
          <p className={s.exclusions.length || missingDisclosure ? styles.warn : undefined}>
            제외 사유 · {s.exclusions.join(', ') || (missingDisclosure ? '확인된 사유 없음' : '없음')}
            {missingDisclosure && ' · 악재 공시 확인 불가'}
          </p>
        </div>
      </div>
      <h3>충족 조건 {s.matched.length}개</h3>
      <ConditionTags ids={s.matched} labels={labels} />
      <h3>확인 불가 조건 {s.unknown.length}개</h3>
      <ConditionTags ids={s.unknown} labels={labels} />
      <p>누락 입력 · {s.missing_inputs.map(key => inputLabels[key] ?? key).join(', ') || '없음'}</p>
      <h3>판정단 24명</h3>
      <div className={styles.grid}>
        {s.judges.map(j => <article key={j.no}>
          <strong>{j.no}. {j.name} · {j.verdict}</strong> · 조건 충족도 {j.confidence ?? '-'}
          <p>{readableText(j.reason)}</p>
        </article>)}
      </div>
    </section>
  );
}

export function StockRow({ stock: s, ids, labels, expanded, toggle }: Tags & {
  stock: ScreenStock; expanded: boolean; toggle: () => void;
}) {
  const change = s.pct_change ?? 0;
  // 표에는 선택한 조건부터 3개만 보여 주고 전체 이름은 펼친 상세에 둔다.
  const shown = [...s.matched].sort((a, b) => Number(ids.includes(b)) - Number(ids.includes(a))).slice(0, 3);
  return (
    <>
      <tr className={styles.stock} onClick={toggle}>
        <th scope="row">
          <button aria-expanded={expanded}>{expanded ? '▾' : '▸'} {s.name}</button>
          <p className={styles.meta}>{s.code} · {marketLabel(s.market)}</p>
        </th>
        <td>{formatPrice(s.price)}</td>
        <td style={{ color: change > 0 ? 'var(--gain)' : change < 0 ? 'var(--loss)' : 'var(--flat)' }}>
          {formatChange(s.pct_change)}
        </td>
        <td style={ts('numeric-md')}>{s.score ?? '-'}</td>
        <td>{s.stage_name}{s.stage_sub && <p>{s.stage_sub}</p>}</td><td>{s.verdict}</td>
        <td><div className={styles.tags}>
          {shown.map(id => <span key={id} data-selected={ids.includes(id)}>{labels.get(id) ?? id}</span>)}
          {s.matched.length > shown.length && <b>외 {s.matched.length - shown.length}개</b>}
          {!s.matched.length && '-'}
        </div></td>
        <td>{summary(s.votes24)}</td>
        <td>{summary(s.masters)}<p><strong>{s.masters.representative}</strong></p></td>
        <td>{s.plan ? <>
          <p>진입 {formatPrice(s.plan.entry)}</p>
          <p style={{ color: 'var(--quality-bad)' }}>손절 {formatPrice(s.plan.stop)}</p>
          <p style={{ color: 'var(--quality-good)' }}>목표 {formatPrice(s.plan.target)}{s.plan.target_estimated && ' (추정)'}</p>
          <p>손익비 {s.plan.rr}</p>
        </> : '-'}</td>
      </tr>
      {expanded && <tr><td colSpan={10}><Detail stock={s} labels={labels} /></td></tr>}
    </>
  );
}

export default function Results({ stocks, ids, labels, unknownCount }: Tags & { stocks: ScreenStock[]; unknownCount: number }) {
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
    return <th aria-sort={active ? sort.desc ? 'descending' : 'ascending' : undefined}>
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
                {header('score', '점수')}<th>단계</th><th>판정</th><th>충족 조건</th>
                {header('votes24', '판정단 24 · 매수')}{header('masters', '거장 12 · 매수')}
                <th>매매 계획</th>
              </tr></thead>
              <tbody>
                {[...stocks].sort(compareStocks(sort.key, sort.desc)).map(s =>
                  <StockRow key={s.code} stock={s} ids={ids} labels={labels} expanded={open === s.code}
                    toggle={() => setOpen(open === s.code ? null : s.code)} />)}
              </tbody>
            </table>
          </div>
        </>}
    </section>
  );
}
