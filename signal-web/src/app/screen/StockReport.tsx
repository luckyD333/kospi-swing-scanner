import { isExpertPerspective } from '@/lib/avatars';
import SpeakerAvatar from '@/components/SpeakerAvatar';
import { formatKST, formatPrice } from '@/lib/judge';
import { readableText } from '@/lib/judge-screen';
import { decisionLabels } from '@/lib/plan-judgments';
import type { ScreenStock } from '@/types/judge-screen';
import type { PlanJudgment } from '@/types/plan-judgments';
import styles from './screen.module.css';

type Labels = Map<string, string>;

function levels(items: ScreenStock['supports']) {
  return items.map(l => formatPrice(l.price) + ' (' + l.strength + '%)').join(' · ') || '-';
}

const inputLabels: Record<string, string> = {
  integration: '종목 종합 정보', trend: '투자자별 수급', disclosure: '공시', news: '뉴스',
  finance_annual: '연간 재무', finance_quarter: '분기 재무', index_bars: '지수 일봉',
};

function ConditionTags({ ids, labels }: { ids: string[]; labels: Labels }) {
  if (!ids.length) return <>없음</>;
  return <div className={styles.tags}>{ids.map(id => <span key={id}>{labels.get(id) ?? id}</span>)}</div>;
}

// 스크리너 표의 펼친 행과 종목 상세가 함께 쓰는 판정 근거
export default function StockReport({ stock: s, labels, judgment }: {
  stock: ScreenStock; labels: Labels; judgment?: PlanJudgment;
}) {
  // 규칙 엔진의 MASTER_NOS는 8~19번이다.
  const masters = s.judges.filter(j => j.no >= 8 && j.no <= 19);
  const others = s.judges.filter(j => j.no < 8 || j.no > 19);
  const experts = others.filter(j => isExpertPerspective(j.name));
  const judges = others.filter(j => !isExpertPerspective(j.name));
  const missingDisclosure = s.missing_inputs.includes('disclosure');
  return (
    <div className={styles.report}>
      <strong>{s.name} · {s.base_date} 확정 일봉 기준 {s.intraday_excluded && '(당일 봉 제외)'}</strong>
      {!s.plan && <p>매매 계획 없음 — {s.plan_reason || (
        s.stage === 5 ? '과열 단계로 신규 진입 금지'
          : s.stage === 1 ? '대기 단계에서 진입 조건 미충족'
          : '진입 구간 또는 손절가 산정 조건 미충족'
      )}</p>}
      {s.plan?.trade_allowed === false && <p className={styles.warn}>
        <strong>매매 차단</strong> · 계획은 참고용입니다 — {s.plan.block_reasons?.join(' · ')}
      </p>}
      {s.plan?.trade_allowed && <p>매매 허용</p>}
      {judgment && <section aria-label="LLM 판정">
        <p><strong>LLM 판정 · {decisionLabels[judgment.decision]}</strong>{judgment.reason && ` — ${judgment.reason}`}</p>
        <p className={styles.meta}>
          shadow 기록으로 주문과 매매 허용 여부에 반영하지 않습니다 · {s.base_date} 마감 계획 기준 ·{' '}
          {formatKST(judgment.judged_at)} · {judgment.model} · {judgment.prompt_version}
        </p>
      </section>}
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
      <details className={styles.judges}>
        <summary>규칙 판정 24명</summary>
        {[{ title: '거장', members: masters }, { title: '전문가', members: experts }, { title: '판정단', members: judges }].map(({ title, members }) => (
          members.length > 0 && <section key={title} aria-label={title}>
            <h4>{title} {members.length}명</h4>
            <div className={styles.grid}>
              {members.map(j => <article key={j.no}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8, overflowWrap: 'anywhere' }}>
                  <SpeakerAvatar name={j.name} />
                  <div>
                    <strong>{j.no}. {j.name} · {j.verdict}</strong> · 조건 충족도 {j.confidence ?? '-'}
                  </div>
                </div>
                <p>{readableText(j.reason)}</p>
              </article>)}
            </div>
          </section>
        ))}
      </details>
    </div>
  );
}
