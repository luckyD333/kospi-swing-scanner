'use client';

import { useEffect, useState, type ReactNode } from 'react';
import { fetchScreenList } from '@/lib/api';
import { useSearchParams } from 'next/navigation';
import PageHeader from '@/components/PageHeader';
import page from '@/components/Page.module.css';
import { formatKST, timestamp } from '@/lib/judge';
import {
  conditionName, defaultSort, isBatchStale, listQuery, parseSelection, presets, serializeSelection, type Selection, type Sort,
} from '@/lib/judge-screen';
import { expandTerms } from '@/lib/labels';
import type { Algorithm, ScreenList, ScreenListResponse } from '@/types/judge-screen';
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

function Scanner({ data, search, judgments, children, ...results }: {
  data: ScreenList; search: string; judgments?: PlanJudgmentsResponse | null; children: ReactNode;
  sort: Sort; onSort: (sort: Sort) => void; passedOnly: boolean; onPassedOnly: (value: boolean) => void;
  pending: boolean; listPassedOnly: boolean;
}) {
  const { algorithms, universe, failed } = data;
  const selection = parseSelection(search, algorithms);
  const { ids, mode, preset } = selection;
  const [group, setGroup] = useState(() =>
    ids.map(id => algorithms.find(a => a.id === id)?.kind).find(kind => kind && kind !== 'core')
  );
  const labels = new Map(algorithms.map(a => [a.id, conditionName(a)]));
  const cores = algorithms.filter(a => a.kind === 'core');
  const selected = algorithms.filter(a => ids.includes(a.id));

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
        className={[page.button, !a.matched_count && styles.zero, !a.computable && styles.unavailable].filter(Boolean).join(' ')}
        onClick={() => toggle(a.id)}>
        {labels.get(a.id)} <b>{a.matched_count}</b>
        {!!a.unknown_count && <span className={styles.meta}> 확인 불가 {a.unknown_count}</span>}
        {!a.computable && ' · 데이터 없음'}
      </button>
    );
  }

  return (
    <>
      {universe.partial && <p role="alert">순위 일부를 불러오지 못해 종목 구성이 달라질 수 있습니다.</p>}
      {!!failed.length && <details className={styles.warn}>
        <summary>판정 실패 {failed.length}종목 제외</summary>
        {failed.map(f => <p key={f.code}>{f.name} ({f.code}) · {f.reason}</p>)}
      </details>}
      <section aria-label="조건" className={styles.row}>
        {(Object.keys(presets) as (keyof typeof presets)[]).map(key =>
          <button key={key} className={page.button} title={key === 'score' ? undefined : buyCondition}
            aria-pressed={preset === key} onClick={() => update({ ...selection, preset: preset === key ? undefined : key })}>
            {presets[key]}
          </button>)}
        <p><strong>핵심 조합 {cores.length}개</strong></p>
        {cores.map(option)}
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
          <p className={styles.meta}>{expandTerms(universe.definition)}</p>
          {algorithms.filter(a => a.kind === group).map(option)}
        </div>}
      </section>
      {(!!ids.length || preset) && <div className={styles.row}>
        {ids.length >= 2 && <>
          <button className={page.button} aria-pressed={mode === 'and'} onClick={() => update({ ...selection, mode: 'and' })}>모두 충족</button>
          <button className={page.button} aria-pressed={mode === 'or'} onClick={() => update({ ...selection, mode: 'or' })}>하나 이상 충족</button>
        </>}
        {preset && <button className={page.button} onClick={() => update({ ids, mode })}>{presets[preset]} ×</button>}
        {ids.map(id => <button key={id} className={page.button} onClick={() => toggle(id)}>{labels.get(id)} ×</button>)}
        <button className={page.button} onClick={() => update({ ids: [], mode: 'and' })}>초기화</button>
      </div>}
      {preset && preset !== 'score' && <p className={styles.meta}>{presets[preset]} · {buyCondition}</p>}
      {selected.map(a => <p key={a.id} className={a.computable ? styles.meta : styles.warn}>
        <strong>{labels.get(a.id)}</strong> · {a.computable ? criteria(a) : '필요한 공개 데이터가 없어 모든 종목에서 확인할 수 없습니다.'}
        {a.kind === 'core' && a.evidence && <><br />근거 · {a.evidence}</>}
        {a.kind === 'core' && a.exit && <><br />청산 · {a.exit}</>}
      </p>)}
      {children}
      <Results data={data} ids={ids} labels={labels} judgments={judgments} {...results} />
    </>
  );
}

const batchTime = (list: ScreenListResponse | null) => list?.generated_at ? timestamp(list.generated_at) : 0;

// data 는 서버 렌더가 query 로 받은 목록이다. 고른 조건이 query 와 다르면 브라우저가 다시 받는다.
export default function JudgeScreen({ data, query, now, museAt, judgments }: {
  data: ScreenListResponse | null; query: string; now: number; museAt?: string; judgments?: PlanJudgmentsResponse | null;
}) {
  const search = useSearchParams().toString();
  const [sort, setSort] = useState(defaultSort);
  const [passedOnly, setPassedOnly] = useState(false);
  const wanted = listQuery(parseSelection(search), sort, passedOnly);
  // 화면의 목록과 그 목록을 받은 쿼리. 새 목록을 받기 전까지 wanted 와 다를 수 있다.
  const [{ list, listedBy }, setShown] = useState({ list: data, listedBy: query });
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  // 이미 더 새로운 배치의 목록을 보여 줬으면 data 로 되돌아가지 않고 다시 받는다.
  const ready = wanted === query && !(batchTime(data) < batchTime(list)) ? data : null;
  // data 는 2분마다 새로 고칠 때 바뀐다. 그때도 지금 고른 조건으로 다시 받는다.
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    const request = ready ? Promise.resolve(ready) : fetchScreenList(wanted, signal);
    request.then(next => {
      if (!signal.aborted) setShown({ list: next, listedBy: wanted });
    }, () => {
      if (!signal.aborted) setFailed(true);
    });
    return () => {
      controller.abort();
      setFailed(false);
    };
  }, [data, ready, wanted, attempt]);
  const screenAt = list?.generated_at;
  const stale = screenAt && isBatchStale(timestamp(screenAt), now);
  return (
    <main className={page.page + ' ' + styles.main}>
      <PageHeader title="기술 분석" meta={<>
        {list?.universe && list.universe.count + '종목 · '}
        조건식 {screenAt ? formatKST(screenAt) + ' 갱신' : '아직 없음'}
        {stale && <> · <span className={styles.warn}>오래된 데이터 · 최근 갱신 누락</span></>}
        {' · '}거장·판정단 {museAt ? formatKST(museAt) + ' 갱신' : '아직 없음'}
      </>} />
      {!list ? <p role="alert">판정 결과를 불러오지 못했습니다. 잠시 후 다시 시도해 주세요.</p>
        : list.status === 'empty' ? <p>아직 배치가 실행되지 않았습니다. 첫 실행 후 판정 결과가 표시됩니다.</p>
        : <Scanner data={list} search={search} judgments={judgments}
            sort={sort} onSort={setSort} passedOnly={passedOnly} onPassedOnly={setPassedOnly}
            pending={listedBy !== wanted && !failed} listPassedOnly={new URLSearchParams(listedBy).has('ai_pass')}>
            {failed && <p role="alert">
              목록을 불러오지 못해 이전 결과를 표시합니다. 다시 시도해 주세요.{' '}
              <button onClick={() => setAttempt(attempt + 1)}>다시 시도</button>
            </p>}
          </Scanner>}
    </main>
  );
}
