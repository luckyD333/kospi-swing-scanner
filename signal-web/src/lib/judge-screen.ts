import { isTradingDay } from './trading-days';
import { CORE_NAMES, expandTerms } from './labels';
import type { Algorithm } from '@/types/judge-screen';

export const presets = {
  score: '점수 60점 이상',
  masters: '거장 판정 12명 매수 우세',
  votes24: '규칙 판정 24명 매수 우세',
};

const qualifiedNames = ['R1', 'R5', 'R3', 'R4'].map(id => CORE_NAMES[id]).join(' · ');
export const defaultListNotice =
  `기본 목록은 핵심 조합(${qualifiedNames}) 중 하나를 충족하거나 점수 60 이상인 종목만 표시합니다. ` +
  'AI 최종 10 선정 여부는 기준에 포함하지 않습니다. 조건을 선택하면 전체 종목에서 검색합니다.';

// 화면에는 코드 대신 이 이름을 쓴다. 정확한 기준은 API의 name과 desc로 보여 준다.
const conditionNames: Record<string, string> = {
  ...CORE_NAMES,
  P01: '20일선 상향 돌파 초기',
  P02: '과매도 급락 후 반등',
  P03: '상승 추세 5일선 눌림',
  P04: '조정 중 거래량 감소와 매집',
  P05: '하락 쐐기 상단 돌파',
  P06: '주봉 20주선 상향 전환',
  P07: '급등 후 조정과 이평선 수렴',
  P08: '60일선 지지 반등과 매집',
  P09: '상대강도지수(RSI) 저점 상승 반전',
  P10: '스토캐스틱 과매도 반등',
  P11: '60일 전고점 거래량 돌파',
  P12: '거래대금 500억 이상 + 20일 고가 돌파',
  P13: '120일선 돌파와 매집',
  P14: '일목균형표 구름대 돌파',
  P15: '갭상승 후 시가 지지',
  P16: '볼린저밴드 수축 후 거래량 돌파',
  P17: '52주 신고가 눌림 후 재상승',
  P18: '52주 신고가 부근 상승 추세',
  P19: '컵앤핸들 패턴 돌파',
  P20: '고가 부근 마감 강한 양봉',
  P21: '상승 삼각수렴 돌파',
  P22: '쌍바닥 패턴 돌파',
  P23: '장기 박스권 상단 돌파',
  K01: '급등 후 거래량 줄며 조정',
  K02: '5일선과 20일선 수렴',
  K03: '거래대금 500억 이상',
  K04: '외국인·기관 동반 순매수',
  K05: '거래대금 100억 이상',
  K06: '20일 최고가 돌파',
  K07: '볼린저밴드 수축 후 상단 돌파',
  K08: '52주 신고가 10% 이내',
  K09: '120일선 상향 돌파',
  K10: '거래량 5일 평균의 3배 이상',
  K11: '3일 연속 양봉',
  K12: '갭상승 후 시가 지지',
  K13: '20일선 지지 눌림',
  K14: '60일선 지지 반등',
  K15: '5일선이 20일선 상향 돌파',
  K16: '20일선이 60일선 상향 돌파',
  K17: '이평선 정배열 (5일>20일>60일)',
  K18: '주봉 20주선 위 유지',
  K19: '월봉 양봉 전환',
  K20: '긴 아래꼬리 양봉',
  K21: '52주 신저가에서 15% 이내 반등',
  K22: '3일 연속 음봉 후 첫 양봉',
  K23: '외국인 5일 연속 순매수',
  K24: '기관 5일 연속 순매수',
  K25: '연기금 3일 이상 순매수',
  K26: '외국인 보유율 20일 연속 상승',
  K27: '개인 매도, 외국인·기관 매수',
  K28: '거래량 20일 평균의 2배 이상',
  K29: '프로그램 비차익 순매수',
  K30: '상대강도지수(RSI) 40~65 (과열 아님)',
  K31: '상대강도지수(RSI) 30 이하 (과매도)',
  K32: '이동평균수렴·확산지수(MACD) 시그널선 상향 돌파',
  K33: '이동평균수렴·확산지수(MACD) 히스토그램 양수 전환',
  K34: '스토캐스틱 상향 교차',
  K35: '누적 거래량 지표(OBV) 매집 우위',
  K36: '볼린저밴드 하단 이탈 후 복귀',
  K37: '시가총액 1,000억 이상',
  K38: '시가총액 5,000억 이상',
  K39: '시가총액 1조 이상',
  K40: '주가순자산비율(PBR) 1배 이하, 분기 흑자',
  K41: '주가수익비율(PER) 10배 이하',
  K42: '자기자본이익률(ROE) 10% 이상',
  K43: '영업이익률 10% 이상',
  K44: '매출 전년 대비 15% 이상 성장',
  K45: '분기 실적 예상치 상회 기대',
  K46: '부채비율 100% 이하',
  K47: '유보율 500% 이상',
  K48: '배당수익률 3% 이상',
  K49: '자사주 매입·소각 공시',
  K50: '관리종목·전환사채 위험 제외',
};

export function conditionName({ id, name }: Pick<Algorithm, 'id' | 'name'>) {
  return conditionNames[id] ?? expandTerms(name.startsWith(id + ' ') ? name.slice(id.length + 1) : name);
}

export interface Selection {
  ids: string[];
  mode: 'and' | 'or';
  preset?: keyof typeof presets;
}

// 조건 목록을 받기 전에는 algorithms 없이 읽는다. 모르는 ID 는 서버도 버린다.
export function parseSelection(query: string, algorithms?: Algorithm[]): Selection {
  const params = new URLSearchParams(query);
  const ids = [...new Set(params.get('a')?.split(',').filter(id =>
    algorithms ? algorithms.some(a => a.id === id) : id))];
  const preset = params.get('preset');
  return {
    ids,
    mode: params.get('mode') === 'or' ? 'or' : 'and',
    preset: preset === 'score' || preset === 'masters' || preset === 'votes24' ? preset : undefined,
  };
}

export function serializeSelection({ ids, mode, preset }: Selection) {
  const params = new URLSearchParams();
  if (ids.length) params.set('a', ids.join(','));
  if (mode === 'or') params.set('mode', mode);
  if (preset) params.set('preset', preset);
  return params.toString().replaceAll('%2C', ',');
}

export type SortKey = 'score' | 'price' | 'pct_change' | 'ai';
export interface Sort { key: SortKey; desc: boolean }
export const defaultSort: Sort = { key: 'score', desc: true };

// 서버가 조건 ID를 검증한 뒤 기본 목록 제한 여부를 결정한다.
export function listQuery(search: string, sort: Sort = defaultSort, passedOnly = false) {
  const params = new URLSearchParams({ view: 'list', qualified: 'true' });
  const selection = parseSelection(search);
  for (const [key, value] of new URLSearchParams(serializeSelection(selection))) {
    params.set(key, value);
  }
  if (sort.key !== defaultSort.key) params.set('sort', sort.key);
  if (!sort.desc) params.set('direction', 'asc');
  if (passedOnly) params.set('ai_pass', 'true');
  return params.toString();
}

// KST 17:10부터 당일 16:10 배치를 요구하고 그 전에는 직전 거래일을 본다.
export function isBatchStale(generated: number, now: number) {
  const kstOffset = 9 * 3600000;
  const deadline = new Date(now + kstOffset);
  deadline.setUTCHours(17, 10, 0, 0);
  if (deadline.getTime() > now + kstOffset) deadline.setUTCDate(deadline.getUTCDate() - 1);
  while (!isTradingDay(deadline)) {
    deadline.setUTCDate(deadline.getUTCDate() - 1);
  }
  const scheduled = deadline.getTime() - kstOffset - 3600000;
  return !Number.isFinite(generated) || generated < scheduled;
}

// 판정 엔진의 문장은 원본과 글자까지 같게 유지하므로 조사, 띄어쓰기, 날짜, 지표 약어는 화면에서만 다듬는다.
export function readableText(text: string) {
  return expandTerms(text
    .replace(/([가-힣])((?:\([^()]*\))?)은\(는\)/g, (_, last: string, note: string) =>
      last + note + ((last.charCodeAt(0) - 0xac00) % 28 ? '은' : '는'))
    .replace(/다\.(?=[가-힣])/g, '다. ')
    .replace(/\u6BD4/g, ' 대비')
    .replace(/\b(20\d{2})(\d{2})(\d{2})\b/g, '$1-$2-$3'));
}
