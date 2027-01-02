import type { MatchProps } from '@/lib/adapt';
import type { Panel } from '@/lib/api';
import { computeValidity, type DetailValidity, recentFlow } from '@/lib/detail-view';
import type { StagedCandidate } from '@/lib/home-candidates';
import type { ScreenData, ScreenStock } from '@/types/judge-screen';
import type {
  DisclosureObservation, FinalValue, LlmJudgment, QuoteSnapshot,
  ReferencePlan, RepresentativeJudgment,
} from '@/types/llm-judgment';
import type { DiscussionTurn, MusePick } from '@/types/muse-results';
import type { PlanJudgment } from '@/types/plan-judgments';
import DeepAnalysis, { type Sections } from './DeepAnalysis';
import DetailSection from './DetailSection';
import DetailSummary from './DetailSummary';
import LlmPlan from './LlmPlan';
import LlmSection from './LlmSection';
import { PanelSection, PickSection, TechnicalSection } from './SourceSections';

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
  // DetailClient가 실시간 공시 관측·만료 경과를 반영해 계산한 공통 상태.
  validity?: DetailValidity;
}

export default function UnifiedDetail({ quoteSnapshot, ai, technical, sections, saved, validity }: UnifiedDetailProps) {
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
  return <>
    <DetailSection section="summary" id="summary">
      <DetailSummary ai={ai} technical={technical} quoteSnapshot={quoteSnapshot}
        flow={flow} flowReason={flowReason} validity={state} />
    </DetailSection>
    <DetailSection section="ai" id="source-ai">
      <PanelSection panel={ai.panel} now={ai.now} />
      <LlmPlan representative={ai.representative} finalValue={ai.finalValue}
        referencePlan={ai.referencePlan} validity={state}
        currentPrice={quoteSnapshot?.price ?? null} reason={ai.planReason} />
      <PickSection ai={ai} />
      <LlmSection judgments={ai.llmJudgments} now={ai.now} reason={ai.llmReason} blocked={blocked} />
    </DetailSection>
    <DetailSection section="technical" id="source-screen">
      <TechnicalSection technical={technical} validity={state} />
    </DetailSection>
    <DetailSection section="deep" id="deep-analysis">
      <DeepAnalysis saved={saved} sections={sections} flow={flow} flowReason={flowReason} evidence={ai.panel?.evidence} />
    </DetailSection>
  </>;
}
