// 내부 코드와 API 값을 화면 문구로 바꾼다. 원래 값은 필터·정렬·조회에 그대로 쓴다.

// 핵심 조합 이름. 스크리너, 전략 신호, 성과 계좌가 함께 쓴다.
export const CORE_NAMES: Record<string, string> = {
  R1: '저점 급락 반전',
  R5: '신저가 반등',
  R3: '수렴 돌파+수급 확인',
  R4: '3일 하락 후 첫 상승+수급 확인',
};

const TIMEFRAMES: Record<string, string> = { '1d': '일봉', '1w': '주봉', '1h': '1시간봉' };
const REGIMES: Record<string, string> = { BULL: '상승', NEUTRAL: '중립', BEAR: '하락' };
const CONFIRMATIONS: Record<string, string> = { STRONG: '강함', MEDIUM: '보통', WEAK: '약함' };
const MARKETS: Record<string, string> = { KOSPI: '코스피', KOSDAQ: '코스닥' };
const PRODUCT_TYPES: Record<string, string> = { REIT: '리츠', SPAC: '스팩' };

export const timeframeLabel = (value: string) => TIMEFRAMES[value.toLowerCase()] ?? value;
export const regimeLabel = (value: string) => REGIMES[value] ?? value;
export const confirmationLabel = (value: string) => CONFIRMATIONS[value] ?? value;
export const marketLabel = (value: string) => MARKETS[value] ?? value;
export const productTypeLabel = (value: string) => PRODUCT_TYPES[value] ?? value;
export const filterLabel = (value: string) => value === 'ALL' ? '전체' : timeframeLabel(value);

const TERMS: Record<string, string> = {
  RSI: '상대강도지수',
  PER: '주가수익비율',
  ROE: '자기자본이익률',
  PBR: '주가순자산비율',
  MACD: '이동평균수렴·확산지수',
  OBV: '누적 거래량 지표',
  ATR: '평균 실제 변동폭',
  BB: '볼린저 밴드',
  POC: '최대 거래량 가격대',
};
const TERM_PATTERN = new RegExp(
  `(저)?(?<![A-Za-z0-9])(?:(${Object.keys(TERMS).join('|')})(?:\\((\\d+)\\))?|MA(\\d+)|(KOSPI|KOSDAQ))(?![A-Za-z0-9])`, 'g',
);

// 서버가 보낸 문장의 지표 약어를 한국어(약어)로 바꾼다. 한 문장에서 처음 나온 약어만 풀어 쓴다.
export function expandTerms(text: string) {
  const seen = new Set<string>();
  return text.replace(TERM_PATTERN, (
    match: string, low: string | undefined, term: string | undefined,
    period: string | undefined, average: string | undefined, market: string | undefined, offset: number,
  ) => {
    if (market) return (low ?? '') + marketLabel(market);
    const key = term ?? 'MA' + average;
    const explained = text[offset - 1] === '(' && text[offset + match.length] === ')';
    if (seen.has(key) || explained) {
      seen.add(key);
      return match;
    }
    seen.add(key);
    const name = term ? TERMS[term] : average + '일 이동평균선';
    return (low ? '낮은 ' : '') + (period ? period + '일 ' : '') + name + '(' + key + ')';
  });
}

// 'R1 저점권 급락 반전 핵심'이나 '핵심 R1'처럼 코드가 붙은 핵심 조합 이름을 바꾼다.
export function coreMatchLabel(text: string) {
  const id = text.match(/^(?:핵심 ?(?:조합 ?)?)?(R[1345])(?![A-Za-z0-9])/)?.[1];
  return id ? CORE_NAMES[id] : expandTerms(text);
}

export const componentLabel = (label: string) => expandTerms(label.replace(/^채널 폭 W$/, '채널 폭'));
export const componentValue = (value: string) => coreMatchLabel(value.replace(/^tsl /, '추적 손절선 '));

// 카드의 좁은 칸에는 약어를 병기하지 않고 짧은 한국어만 쓴다.
export const shortComponentLabel = (label: string) =>
  label.replace(/^RSI /, '상대강도 ').replace(/^BB /, '볼린저 밴드 ').replace(/^채널 폭 W$/, '채널 폭');
