'use client';

import { useEffect, useState } from 'react';
import { fetchJudgeScreenFiltered } from '@/lib/api';
import { useSearchParams } from 'next/navigation';
import { formatKST, timestamp } from '@/lib/judge';
import { conditionName, evaluate, isBatchStale, parseSelection, presets, serializeSelection, type Selection, type SortKey } from '@/lib/judge-screen';
import { expandTerms } from '@/lib/labels';
import { ts } from '@/lib/typography';
import type { Algorithm, JudgeScreenResponse, ScreenData } from '@/types/judge-screen';
import type { LlmSummaries } from '@/types/llm-judgment';
import type { PlanJudgmentsResponse } from '@/types/plan-judgments';
import Results from './Results';
import styles from './screen.module.css';

const buyCondition = '매수 > 매도';
const groups = [
  { kind: 'strategy', label: '조건식', hint: '여러 기준을 묶은 전략 선택' },
  { kind: 'condition', label: '개별 조건', hint: '원하는 기준을 직접 조합' },
] as const;

// 개별 조건은 '±1.5% 이내' 같은 정확한 기준이 원래 이름에만 있다.
function criteria({ kind, name, desc }: Algorithm) {
  return expandTerms(kind === 'condition' ? name + ' · ' + desc : desc);
}

function Scanner({ data, judgments, llm }: {
  data: ScreenData; judgments?: PlanJudgmentsResponse | null; llm?: LlmSummaries | null;
}) {
  const { algorithms, universe, failed, stocks } = data;
  const query = useSearchParams();
  const selection = parseSelection(query.toString(), algorithms);
  const { ids, mode, preset } = selection;
  const [group, setGroup] = useState(() =>
    ids.map(id => algorithms.find(a => a.id === id)?.kind).find(kind => kind && kind !== 'core')
  );
  const labels = new Map(algorithms.map(a => [a.id, conditionName(a)]));
  const selected = algorithms.filter(a => ids.includes(a.id));
  const [sort, setSort] = useState<{ key: SortKey; desc: boolean }>({ key: 'score', desc: true });
  const [passedOnly, setPassedOnly] = useState(false);
  // 조건·프리셋·AI 통과 필터와 정렬은 서버가 수행한다. 실패하면 기존 계산을 유지한다.
  const orderKey = [ids.join(','), mode, preset ?? '', sort.key, sort.desc, passedOnly].join('|');
  const isDefault = !ids.length && !preset && sort.key === 'score' && sort.desc && !passedOnly;
  const [serverResult, setServerResult] = useState<{
    key: string; stocks: typeof stocks; unknownCount: number;
  } | null>(null);
  useEffect(() => {
    if (isDefault) return;
    let cancelled = false;
    fetchJudgeScreenFiltered({
      ids, mode, preset, sort: sort.key, descending: sort.desc, aiPass: passedOnly,
    }).then(data => {
      if (cancelled || !data) return;
      setServerResult({
        key: orderKey,
        stocks: data.stocks as typeof stocks,
        unknownCount: data.unknown_count ?? 0,
      });
    });
    return () => { cancelled = true; };
    // ids 배열 identity 가 매 렌더 바뀌므로 orderKey 로만 다시 요청한다.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [orderKey]);
  let unknownCount = 0;
  const clientResults = stocks.filter(stock => {
    const result = evaluate(stock, selection);
    if (result === null) unknownCount++;
    return result === true;
  });
  const fromServer = serverResult?.key === orderKey ? serverResult : null;
  const results = fromServer ? fromServer.stocks : clientResults;
  if (fromServer) unknownCount = fromServer.unknownCount;

  function update(next: Selection) {
    const search = serializeSelection(next);
    const url = search ? '/screen?' + search : '/screen';
    if (url !== window.location.pathname + window.location.search) {
      window.history.pushState(null, '', url);
    }
  }

  function toggle(id: string) {
    update({ ...selection, ids: ids.includes(id) ? ids.filter(x => x !== id) : [...ids, id] });
  }

  function option(a: Algorithm) {
    return (
      <button key={a.id} title={criteria(a)} aria-pressed={ids.includes(a.id)}
        className={a.computable ? undefined : styles.unavailable}
        onClick={() => toggle(a.id)}>
        {labels.get(a.id)} <b>{a.matched_count}</b>
        {!!a.unknown_count && <span className={styles.meta}> 확인 불가 {a.unknown_count}</span>}
        {!a.computable && ' · 데이터 없음'}
      </button>
    );
  }

  return (
    <>
      <header>
        <p>{expandTerms(universe.definition)} · <strong>{universe.count}종목</strong></p>
        {universe.partial && <p role="alert">순위 일부를 불러오지 못해 종목 구성이 달라질 수 있습니다.</p>}
        {!!failed.length && <details className={styles.warn}>
          <summary>판정 실패 {failed.length}종목 제외</summary>
          {failed.map(f => <p key={f.code}>{f.name} ({f.code}) · {f.reason}</p>)}
        </details>}
      </header>
      <section aria-label="조건" className={styles.row}>
        {(Object.keys(presets) as (keyof typeof presets)[]).map(key =>
          <button key={key} title={key === 'score' ? undefined : buyCondition}
            aria-pressed={preset === key} onClick={() => update({ ...selection, preset: preset === key ? undefined : key })}>
            {presets[key]}
          </button>)}
        {algorithms.filter(a => a.kind === 'core').map(option)}
        <p className={styles.meta}>
          점수·매수 우세 중 하나를 선택하면 해당 종목만 남습니다. 핵심 조합과 아래 조건은 여러 개 선택할 수 있습니다.
        </p>
        <div className={styles.tabs}>
          {groups.map(({ kind, label, hint }) =>
            <button key={kind} aria-pressed={group === kind} aria-expanded={group === kind}
              onClick={() => setGroup(group === kind ? undefined : kind)}>
              {label} {algorithms.filter(a => a.kind === kind).length} · {hint}
            </button>)}
        </div>
        {group && <div className={styles.row}>
          {algorithms.filter(a => a.kind === group).map(option)}
        </div>}
      </section>
      {(!!ids.length || preset) && <div className={styles.row}>
        {ids.length >= 2 && <>
          <button aria-pressed={mode === 'and'} onClick={() => update({ ...selection, mode: 'and' })}>모두 충족</button>
          <button aria-pressed={mode === 'or'} onClick={() => update({ ...selection, mode: 'or' })}>하나 이상 충족</button>
        </>}
        {preset && <button onClick={() => update({ ids, mode })}>{presets[preset]} ×</button>}
        {ids.map(id => <button key={id} onClick={() => toggle(id)}>{labels.get(id)} ×</button>)}
        <button onClick={() => update({ ids: [], mode: 'and' })}>초기화</button>
      </div>}
      {preset && preset !== 'score' && <p className={styles.meta}>{presets[preset]} · {buyCondition}</p>}
      {selected.map(a => <p key={a.id} className={a.computable ? styles.meta : styles.warn}>
        <strong>{labels.get(a.id)}</strong> · {a.computable ? criteria(a) : '필요한 공개 데이터가 없어 모든 종목에서 확인할 수 없습니다.'}
        {a.kind === 'core' && a.evidence && <><br />근거 · {a.evidence}</>}
        {a.kind === 'core' && a.exit && <><br />청산 · {a.exit}</>}
      </p>)}
      <Results stocks={results} unknownCount={unknownCount} ids={ids} labels={labels} judgments={judgments} llm={llm}
        sort={sort} passedOnly={passedOnly} onSort={setSort} onPassedOnly={setPassedOnly}
        serverOrdered={Boolean(fromServer)} />
    </>
  );
}

export default function JudgeScreen({ data, now, museAt, judgments, llm }: {
  data: JudgeScreenResponse | null; now: number; museAt?: string; judgments?: PlanJudgmentsResponse | null;
  llm?: LlmSummaries | null;
}) {
  const screenAt = data?.generated_at;
  const stale = screenAt && isBatchStale(timestamp(screenAt), now);
  return (
    <main className={styles.main}>
      <h1 style={ts('display-md')}>기술 분석</h1>
      <p className={styles.meta}>
        조건식 {screenAt ? formatKST(screenAt) + ' 갱신' : '아직 없음'}
        {stale && <> · <span className={styles.warn}>오래된 데이터 · 최근 갱신 누락</span></>}
        {' · '}거장·판정단 {museAt ? formatKST(museAt) + ' 갱신' : '아직 없음'}
      </p>
      {!data ? <p role="alert">판정 결과를 불러오지 못했습니다. 잠시 후 다시 시도해 주세요.</p>
        : data.status === 'empty' ? <p>아직 배치가 실행되지 않았습니다. 첫 실행 후 판정 결과가 표시됩니다.</p>
        : <Scanner data={data} judgments={judgments} llm={llm} />}
    </main>
  );
}
