'use client';

import { useState } from 'react';
import { useSearchParams } from 'next/navigation';
import { formatKST, timestamp } from '@/lib/judge';
import { evaluate, isBatchStale, parseSelection, presets, serializeSelection, type Selection } from '@/lib/judge-screen';
import { ts } from '@/lib/typography';
import type { Algorithm, JudgeScreenResponse, ScreenData } from '@/types/judge-screen';
import Results from './Results';
import styles from './screen.module.css';

const majority = '유보 제외 과반 (매수 > 중립 + 매도)';
const groups = { core: '핵심 조합', strategy: '조건식', condition: '개별 조건' };

export function algorithmLabel(a: Algorithm) {
  return a.name.startsWith(a.id) ? a.name : a.id + ' ' + a.name;
}

function Scanner({ data, now }: { data: ScreenData; now: number }) {
  const { algorithms, universe, generated_at, failed, stocks } = data;
  const query = useSearchParams();
  const selection = parseSelection(query.toString(), algorithms);
  const { ids, mode, preset } = selection;
  const [group, setGroup] = useState<Algorithm['kind']>(
    () => algorithms.find(a => a.id === ids[0])?.kind ?? 'core'
  );
  const selected = algorithms.filter(a => ids.includes(a.id));
  const stale = isBatchStale(timestamp(generated_at), now);
  let unknownCount = 0;
  const results = stocks.filter(stock => {
    const result = evaluate(stock, selection);
    if (result === null) unknownCount++;
    return result === true;
  });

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

  return (
    <>
      <header>
        <p>{universe.definition} · <strong>{universe.count}종목</strong></p>
        <p className={styles.meta}>생성 {formatKST(generated_at)} · {' '}
          {stale ? <span className={styles.warn}>오래된 데이터 · 예정 배치 미반영</span> : '예정 배치 반영'} · 평일 16:40 KST (17:40부터 확인)
        </p>
        {universe.partial && <p role="alert">순위 일부를 불러오지 못해 종목 구성이 달라질 수 있습니다.</p>}
        {!!failed.length && <details className={styles.warn}>
          <summary>판정 실패 {failed.length}종목 제외</summary>
          {failed.map(f => <p key={f.code}>{f.name} ({f.code}) · {f.reason}</p>)}
        </details>}
      </header>
      <section aria-label="프리셋" className={styles.row}>
        <strong>프리셋</strong>
        {algorithms.filter(a => a.kind === 'core').map(a =>
          <button key={a.id} title={a.name} aria-pressed={!preset && ids.length === 1 && ids.includes(a.id)}
            onClick={() => { setGroup('core'); update({ ids: [a.id], mode: 'and' }); }}>{a.id}</button>)}
        {(Object.keys(presets) as (keyof typeof presets)[]).map(key =>
          <button key={key} title={key === 'score' ? undefined : majority} aria-pressed={preset === key}
            onClick={() => update({ ids: [], mode: 'and', preset: key })}>{presets[key]}</button>)}
      </section>
      <section aria-label="알고리즘">
        <div className={styles.tabs}>
          {(Object.keys(groups) as Algorithm['kind'][]).map(kind =>
            <button key={kind} aria-pressed={group === kind} onClick={() => setGroup(kind)}>
              {groups[kind]} {algorithms.filter(a => a.kind === kind).length}
            </button>)}
        </div>
        <div className={styles.row}>
          {algorithms.filter(a => a.kind === group).map(a =>
            <button key={a.id} title={a.desc} aria-pressed={ids.includes(a.id)}
              className={a.computable ? undefined : styles.unavailable} onClick={() => toggle(a.id)}>
              {algorithmLabel(a)} <b>{a.matched_count}</b>
              {!!a.unknown_count && <span className={styles.meta}> 확인 불가 {a.unknown_count}</span>}
              {!a.computable && ' · 데이터 없음'}
            </button>)}
        </div>
      </section>
      <div className={styles.row}>
        <button aria-pressed={mode === 'and'} onClick={() => update({ ...selection, mode: 'and' })}>AND 모두</button>
        <button aria-pressed={mode === 'or'} onClick={() => update({ ...selection, mode: 'or' })}>OR 하나 이상</button>
        {preset && <button onClick={() => update({ ids, mode })}>{presets[preset]} ×</button>}
        {ids.map(id => <button key={id} onClick={() => toggle(id)}>{id} ×</button>)}
        <button onClick={() => update({ ids: [], mode: 'and' })}>초기화</button>
      </div>
      {preset && preset !== 'score' && <p className={styles.meta}>{presets[preset]} · {majority}</p>}
      {selected.map(a => <p key={a.id} className={a.computable ? styles.meta : styles.warn}>
        {a.id} · {a.computable ? a.desc : '필요한 공개 데이터가 없어 모든 종목에서 확인할 수 없습니다.'}
        {a.kind === 'core' && a.evidence && <><br />근거 · {a.evidence}</>}
        {a.kind === 'core' && a.exit && <><br />청산 · {a.exit}</>}
      </p>)}
      <Results stocks={results} unknownCount={unknownCount} ids={ids}
        labels={new Map(algorithms.map(a => [a.id, algorithmLabel(a)]))} />
    </>
  );
}

export default function JudgeScreen({ data, now }: { data: JudgeScreenResponse | null; now: number }) {
  return (
    <main className={styles.main}>
      <h1 style={ts('display-md')}>스크리너</h1>
      {!data ? <p role="alert">판정 결과를 불러오지 못했습니다. 잠시 후 다시 시도해 주세요.</p>
        : data.status === 'empty' ? <p>아직 배치가 실행되지 않았습니다. 첫 실행 후 판정 결과가 표시됩니다.</p>
        : <Scanner data={data} now={now} />}
    </main>
  );
}
