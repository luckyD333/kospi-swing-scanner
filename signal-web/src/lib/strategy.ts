import { CORE_NAMES } from './labels';

// 전략 id의 접두어로 화면 이름을 정한다. API의 label은 등록되지 않은 전략에만 쓴다.
const STRATEGY_NAMES: Record<string, string> = {
  one: CORE_NAMES.S1,
  six: CORE_NAMES.S6,
  seven: CORE_NAMES.S7,
};

export function formatStrategyLabel(id: string, fallback: string): string {
  const core = id.match(/^strategy_core_(r\d+)$/i)?.[1].toUpperCase();
  if (core && CORE_NAMES[core]) return CORE_NAMES[core];
  const word = id.match(/^strategy_([a-z]+)/i)?.[1].toLowerCase();
  return (word && STRATEGY_NAMES[word]) || fallback;
}

// 이전에 저장된 계좌 파일에는 옛 라벨이 있으므로 계좌 id로 이름을 정한다.
export function accountLabel(id: string, fallback: string): string {
  return id === 'muse_recommendation' ? 'AI 분석' : formatStrategyLabel(id, fallback);
}
