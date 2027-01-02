'use client';

import { useState } from 'react';
import {
  type Condition, conditionLabels, unavailable,
} from '@/lib/detail-view';
import type { ScreenStock } from '@/types/judge-screen';
import styles from './Detail.module.css';

// 조건 80개 탐색. 기본은 필수 조건이며 충족·미충족을 동시에 보여 준다.
// 카테고리 탭·검색으로 전체에 접근한다. 탭과 필터에 개수는 표시하지 않는다.
export default function ConditionSection({ conditions, stock, reason }: {
  conditions: Condition[];
  stock: ScreenStock | null;
  reason?: string;
}) {
  const categories = [...new Set(conditions.map(c => c.algorithm.group).filter(Boolean))];
  const [tab, setTab] = useState('필수 조건');
  const [query, setQuery] = useState('');
  const needle = query.trim().toLowerCase();
  const visible = conditions.filter(({ algorithm: a, name }) => {
    if (tab === '필수 조건' && !a.isCore) return false;
    if (tab !== '필수 조건' && tab !== '전체' && a.group !== tab) return false;
    if (!needle) return true;
    return [a.id, name, a.desc].some(text => text.toLowerCase().includes(needle));
  });

  if (!conditions.length) {
    return <p className={styles.meta}>{unavailable(reason || '조건 목록 없음')}</p>;
  }
  return <div>
    <div className={styles.tabs} role="group" aria-label="조건 카테고리">
      {['필수 조건', '전체', ...categories].map(label =>
        <button key={label} type="button" aria-pressed={tab === label}
          onClick={() => setTab(label)}>{label}</button>)}
      <input type="search" value={query} placeholder="이름·ID·설명 검색"
        aria-label="조건 검색" onChange={event => setQuery(event.target.value)} />
    </div>
    <div className={styles.conditions}>
      {visible.length ? visible.map(({ algorithm: a, name, status, value }) =>
        <details key={a.id} id={'condition-' + a.id}>
          <summary><span className={styles.row} data-status={status}>
            <span>{conditionLabels[status]}</span>
            <span>{a.isCore ? `${name} · 필수 조건` : name}</span>
            <span>{value ?? '—'}</span>
          </span></summary>
          <p>{a.desc || unavailable('조건 설명 미제공')}</p>
          {!value && <p className={styles.meta}>{unavailable('개별 조건 수치 미제공')}</p>}
          {a.evidence && <p>{a.evidence}</p>}
          {stock?.core_parts?.[a.id]?.map(part => <p key={part.label}>
            {part.label} · {part.ok == null ? unavailable('판정 자료 부족') : part.ok ? '충족' : '미충족'}
          </p>)}
        </details>)
        : <p className={styles.meta}>{unavailable('검색 결과 없음')}</p>}
    </div>
  </div>;
}
