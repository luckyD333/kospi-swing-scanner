import type { MatchProps } from '@/lib/adapt';
import type { Panel } from '@/lib/api';
import { recentFlow } from '@/lib/detail-view';
import type { StagedCandidate } from '@/lib/home-candidates';
import type { ScreenData, ScreenStock } from '@/types/judge-screen';
import type { LlmJudgment, LlmRepresentative } from '@/types/llm-judgment';
import type { DiscussionTurn, MusePick } from '@/types/muse-results';
import type { PlanJudgment } from '@/types/plan-judgments';
import DeepAnalysis, { type Sections } from './DeepAnalysis';
import DetailSection from './DetailSection';
import DetailSummary from './DetailSummary';
import LlmPlan from './LlmPlan';
import LlmSection from './LlmSection';
import { PanelSection, PickSection, TechnicalSection } from './SourceSections';

export interface UnifiedDetailProps {
  currentPrice: number | null;
  ai: {
    panel?: Panel | null;
    pick: MusePick | null;
    pickReason?: string;
    pickGeneratedAt?: string;
    discussion?: DiscussionTurn[];
    representative?: LlmRepresentative;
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
}

export default function UnifiedDetail({ currentPrice, ai, technical, sections, saved }: UnifiedDetailProps) {
  const source = sections.flow ?? saved?.flow;
  const flow = recentFlow(source?.data ?? []);
  const flowReason = source ? '수급 내역 없음' : sections.flow === null ? '조회 실패' : '조회 중';
  return <>
    <DetailSection section="summary" id="summary">
      <DetailSummary ai={ai} technical={technical} currentPrice={currentPrice} flow={flow} flowReason={flowReason} />
    </DetailSection>
    <DetailSection section="ai" id="source-ai">
      <PanelSection panel={ai.panel} now={ai.now} />
      <LlmPlan judgment={ai.representative} currentPrice={currentPrice} reason={ai.planReason} />
      <PickSection ai={ai} />
      <LlmSection judgments={ai.llmJudgments} now={ai.now} reason={ai.llmReason} />
    </DetailSection>
    <DetailSection section="technical" id="source-screen">
      <TechnicalSection technical={technical} />
    </DetailSection>
    <DetailSection section="deep" id="deep-analysis">
      <DeepAnalysis saved={saved} sections={sections} flow={flow} flowReason={flowReason} evidence={ai.panel?.evidence} />
    </DetailSection>
  </>;
}
