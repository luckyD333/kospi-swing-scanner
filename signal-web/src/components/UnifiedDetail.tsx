import type { MatchProps } from '@/lib/adapt';
import type { Panel } from '@/lib/api';
import { computeValidity, conditionsFor, type DetailValidity, recentFlow } from '@/lib/detail-view';
import { formatKST } from '@/lib/judge';
import type { StagedCandidate } from '@/lib/home-candidates';
import type { ScreenData, ScreenStock } from '@/types/judge-screen';
import type {
  DisclosureObservation, FinalValue, LlmJudgment, QuoteSnapshot,
  ReferencePlan, RepresentativeJudgment,
} from '@/types/llm-judgment';
import type { DiscussionTurn, MusePick } from '@/types/muse-results';
import type { PlanJudgment } from '@/types/plan-judgments';
import BullBearSection from './BullBearSection';
import ConditionSection from './ConditionSection';
import { DocumentsSection, FlowSection, type Sections } from './DeepAnalysis';
import DetailPriceChart from './DetailPriceChart';
import DetailSection, { DetailItem } from './DetailSection';
import DetailSummary from './DetailSummary';
import JudgmentSection from './JudgmentSection';
import PlanCalculator from './PlanCalculator';

export interface UnifiedDetailProps {
  // 헤더와 가격 구간의 단일 최신 시세.
  quoteSnapshot: QuoteSnapshot | null;
  ai: {
    panel?: Panel | null;
    pick: MusePick | null;
    pickReason?: string;
    pickGeneratedAt?: string;
    discussion?: DiscussionTurn[];
    representative?: RepresentativeJudgment | null;
    finalValue?: FinalValue | null;
    referencePlan?: ReferencePlan | null;
    disclosureObservation?: DisclosureObservation | null;
    planReason?: string;
    llmJudgments: LlmJudgment[];
    llmReason?: string;
    now: number;
  };
  technical: {
    stock: ScreenStock | null;
    screen: Pick<ScreenData, 'algorithms' | 'generated_at'> | null;
    stockReason?: string;
    candidate?: Omit<StagedCandidate, 'stock'>;
    judgment?: PlanJudgment;
    matches: MatchProps[];
    showStrategy: boolean;
    strategyReason?: string;
    generatedAtDisplay?: string;
    signalDate?: string | null;
    now: number;
  };
  sections: Sections;
  saved?: Sections;
  // 서버 규칙 선별 찬반 근거. 조회 실패면 undefined + 사유로 구분한다.
  bulls?: string[];
  bears?: string[];
  bullBearReason?: string;
  // DetailClient가 실시간 공시 관측·만료 경과를 반영해 계산한 공통 상태.
  validity?: DetailValidity;
}

// 최종 IA: 요약(4칸) → 차트·계산기 → 찬반 근거 → 통합 판정 → 조건 → 공시·뉴스.
// ETF·일반·최종10 모두 같은 섹션·항목·순서를 유지하고, 없는 자료는 미제공 사유와 함께 남긴다.
export default function UnifiedDetail({
  quoteSnapshot, ai, technical, sections, saved, bulls, bears, bullBearReason, validity,
}: UnifiedDetailProps) {
  const source = sections.flow ?? saved?.flow;
  const flow = recentFlow(source?.data ?? []);
  const flowReason = source ? '수급 내역 없음' : sections.flow === null ? '조회 실패' : '조회 중';
  const blocked = technical.stock?.plan?.trade_allowed === false;
  const state = validity ?? computeValidity({
    blocked,
    representative: ai.representative,
    finalValue: ai.finalValue,
    observation: sections.disclosure?.observation ?? ai.disclosureObservation,
    disclosureFailed: sections.disclosure === null,
    quoteSnapshot,
    now: ai.now,
  });
  const chartSource = sections.chart ?? saved?.chart;
  const chartReason = chartSource ? '일봉 데이터 없음'
    : sections.chart === null ? '조회 실패' : '조회 중';
  const prices = ai.representative?.prices ?? ai.referencePlan?.prices ?? null;
  const supports = (technical.stock?.supports ?? []).map(level => level.price)
    .filter(price => quoteSnapshot?.price == null || price <= quoteSnapshot.price);
  const support = supports.length ? Math.max(...supports) : null;
  const conditions = conditionsFor(technical.stock, technical.screen?.algorithms);
  const conditionReason = technical.stock ? '조건 목록 없음'
    : technical.stockReason || '현재 기술 분석 결과에 없음';
  return <>
    <DetailSection section="summary" id="summary">
      <DetailSummary ai={ai} technical={technical} quoteSnapshot={quoteSnapshot}
        flow={flow} flowReason={flowReason} validity={state} />
    </DetailSection>
    <DetailSection section="chart" id="chart">
      <DetailItem item="price-chart" title="가격 차트" meta={chartSource &&
        formatKST(chartSource.fetched_at) + (sections.chart ? ' 조회' : ' 저장본')
        + (sections.chart === null ? ' · 최신 조회 실패' : '')}>
        <DetailPriceChart bars={chartSource?.data ?? []} prices={prices} support={support}
          planEnabled={state.planEnabled} referenceLabel={state.referenceLabel}
          reason={chartReason} />
      </DetailItem>
      <DetailItem item="plan-calculator" title="투자금 계산기">
        <PlanCalculator prices={prices} enabled={state.planEnabled}
          validityLabel={state.label} />
      </DetailItem>
      <FlowSection sections={sections} saved={saved} flow={flow} flowReason={flowReason} />
    </DetailSection>
    <DetailSection section="bull-bear" id="bull-bear">
      <BullBearSection bulls={bulls} bears={bears} reason={bullBearReason} />
    </DetailSection>
    <DetailSection section="judgment" id="judgment">
      <JudgmentSection ai={ai} technical={technical} validity={state}
        currentPrice={quoteSnapshot?.price ?? null} />
    </DetailSection>
    <DetailSection section="conditions" id="conditions">
      <DetailItem item="condition-explorer" title="조건 탐색">
        <ConditionSection conditions={conditions} stock={technical.stock}
          reason={conditionReason} />
      </DetailItem>
    </DetailSection>
    <DetailSection section="documents" id="documents">
      <DocumentsSection sections={sections} saved={saved} evidence={ai.panel?.evidence} />
    </DetailSection>
  </>;
}
