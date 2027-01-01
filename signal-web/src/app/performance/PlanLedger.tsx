import { decisionLabels } from '@/lib/plan-judgments';
import type { PlanPerformanceResponse, PlanSummary } from '@/types/performance';
import { pct } from './format';
import { Change, Table, reasons } from './Table';

const groups = [['allowed', '매매 허용'], ['blocked', '매매 차단(참고용)'], ['all', '전체']] as const;
const decisions = ['approve', 'reduce', 'reject', 'none'] as const;

const change = (value: number | null) => value === null ? '—' : <Change value={value} unit="%" />;

const headers = ['구분', '거래 수', '승률', '평균 수익률', '평균 이익', '평균 손실', '체결률', '보유 중', '체결 대기', '무효'];
const row = (label: string, s: PlanSummary) => [
  label, s.trade_count, pct(s.win_rate_pct), <strong key="average">{change(s.avg_return_pct)}</strong>,
  change(s.avg_win_pct), change(s.avg_loss_pct), pct(s.fill_rate_pct), s.open_count, s.pending_count, s.void_count,
];

// 승인·축소·거부가 실제 성과를 가르는지 보기 위한 비교. 실제로 거래할 수 있는 매매 허용 계획만 보여 준다.
function DecisionSummary({ data }: { data: PlanPerformanceResponse }) {
  if (data.decision_status === 'malformed') return <p role="alert">LLM 판정 기록을 읽지 못해 판정별 성과를 표시하지 않습니다.</p>;
  const summary = data.decision_summary?.allowed;
  if (!summary) return null;
  return (
    <>
      <h3>LLM 판정별 성과</h3>
      <p>매매 허용 계획만 집계 · 판정은 shadow 기록으로 주문에 반영하지 않으며, 축소도 같은 비중으로 계산</p>
      <Table title="LLM 판정별 성과" headers={headers}
        rows={decisions.map(key => row(key === 'none' ? '무판정' : decisionLabels[key], summary[key]))} />
    </>
  );
}

// 체결, 보유, 대기, 무효가 하나도 없으면 0으로 채운 표를 보여 주지 않는다.
const isBlank = (all: PlanSummary, recent: PlanPerformanceResponse['recent_trades']) =>
  !(all.trade_count || all.open_count || all.pending_count || all.void_count || recent.length);

// 스크리너 매매 계획을 그대로 따랐을 때의 가상 성과. 위의 8계좌와는 규칙과 비용이 다르다.
export default function PlanLedger({ data }: { data: PlanPerformanceResponse | null }) {
  return (
    <section aria-label="기술 분석 계획 성과">
      <h2>기술 분석 계획 성과</h2>
      {!data ? <p role="alert">계획 성과를 불러오지 못했습니다.</p> : <>
        <p>
          계획 다음 거래일에 진입가 도달 시 체결 · 손절·목표 또는 {data.holding_limit}거래일 만기 청산 ·
          왕복 비용 {data.cost_pct}% · 같은 날 손절·목표 동시 도달은 손절 처리
        </p>
        {data.status === 'empty' ? <p>아직 정산한 계획이 없습니다. 첫 마감 정산 후 표시됩니다.</p> : <>
          <p>시작일 {data.started_at} · 마지막 정산일 {data.last_run_date}
            {!!data.missing_dates.length && ` · 판정 기록이 없어 빠진 날 ${data.missing_dates.length}일`}</p>
          {isBlank(data.summary.all, data.recent_trades) ? <>
            <p>아직 체결되거나 대기 중인 계획이 없습니다.</p>
            {data.decision_status === 'malformed' && <DecisionSummary data={data} />}
          </> : <>
            <Table title="계획 성과 요약" headers={headers}
              rows={groups.map(([key, label]) => row(label, data.summary[key]))} />
            <DecisionSummary data={data} />
            <h3>최근 청산</h3>
            <Table title="최근 계획 청산" headers={['종목', '구분', '계획일', '체결일', '청산일', '수익률', '청산 사유']}
              rows={data.recent_trades.map(t => [
                <>{t.name} <small>{t.code}</small></>, t.trade_allowed ? '허용' : '차단', t.signal_date, t.fill_date, t.exit_date,
                <Change key="rate" value={t.return_pct} unit="%" />, reasons[t.reason],
              ])} />
          </>}
        </>}
      </>}
    </section>
  );
}
