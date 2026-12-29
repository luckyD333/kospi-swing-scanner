// id에서 영어 서수를 추출해 "전략 N" 형식으로 단축
// strategy_one_d_v2         → 전략 1
// strategy_six_channel_grid → 전략 6 (라벨이 STRATEGY_SIX_CHANNEL_GRID처럼 길어도 무관)

const NUMBER_WORD_TO_DIGIT: Record<string, string> = {
  one: '1',
  six: '6',
  seven: '7',
  eight: '8',
  nine: '9',
};

// 핵심 조합은 판정 엔진 정의(core/judge/definitions.py)의 이름을 쓴다
export const CORE_COMBO_LABELS: Record<string, string> = {
  strategy_core_r1: 'R1 저점권 급락 반전 핵심',
  strategy_core_r5: 'R5 신저가 반등',
  strategy_core_r3: 'R3 삼각수렴 돌파+수급',
  strategy_core_r4: 'R4 3음봉 후 첫 양봉+수급',
};

export function formatStrategyLabel(id: string, fallback: string): string {
  if (CORE_COMBO_LABELS[id]) return CORE_COMBO_LABELS[id];
  const m = id.match(/^strategy_([a-z]+)/i);
  const word = m?.[1]?.toLowerCase();
  if (word && NUMBER_WORD_TO_DIGIT[word]) {
    return `전략 ${NUMBER_WORD_TO_DIGIT[word]}`;
  }
  return fallback;
}
