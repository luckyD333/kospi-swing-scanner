export type Decision = 'approve' | 'reduce' | 'reject';

export interface PlanJudgment {
  code: string;
  decision: Decision;
  reason: string;
  judged_at: string;
  model: string;
  prompt_version: string;
  input_hash: string;
  received_at: string;
}

// LLM shadow 판정 (/api/plan-judgments). 기록용이며 주문에 반영하지 않는다.
export interface PlanJudgmentsResponse {
  status: 'ok' | 'empty';
  shadow: true;
  date: string | null;
  dates: string[];
  judgments: PlanJudgment[];
}
