import { describe, expect, it } from 'vitest';

import {
  componentLabel, componentValue, confirmationLabel, coreMatchLabel, expandTerms, filterLabel, marketLabel, productTypeLabel, regimeLabel,
} from '@/lib/labels';
import { accountLabel, formatStrategyLabel } from '@/lib/strategy';

describe('화면 표시 이름', () => {
  it.each([
    ['strategy_one_1h_v2_r1', '과매도 반등'],
    ['strategy_six_channel_grid_w', '돌파 후 지지 확인'],
    ['strategy_seven_cfi', '추세 전환'],
    ['strategy_core_r1', '저점 급락 반전'],
    ['strategy_core_r5', '신저가 반등'],
    ['strategy_core_r3', '수렴 돌파+수급 확인'],
    ['strategy_core_r4', '3일 하락 후 첫 상승+수급 확인'],
    ['custom', '원래 라벨'],
  ])('%s 전략은 %s로 표시한다', (id, label) => {
    expect(formatStrategyLabel(id, '원래 라벨')).toBe(label);
  });

  it('옛 라벨이 저장된 계좌도 새 이름으로 표시한다', () => {
    expect(accountLabel('muse_recommendation', '뮤즈 추천')).toBe('AI 추천');
    expect(accountLabel('strategy_one_d_v2', '전략 1')).toBe('과매도 반등');
  });

  it('필터, 시장, 국면, 등급 값을 한국어로 바꾸고 모르는 값은 그대로 둔다', () => {
    expect(['ALL', '1D', '1W', '1h', 'ETF'].map(filterLabel)).toEqual(['전체', '일봉', '주봉', '1시간봉', 'ETF']);
    expect(['KOSPI', 'KOSDAQ'].map(marketLabel)).toEqual(['코스피', '코스닥']);
    expect(['REIT', 'SPAC', 'ETF'].map(productTypeLabel)).toEqual(['리츠', '스팩', 'ETF']);
    expect(['BULL','NEUTRAL', 'BEAR'].map(regimeLabel)).toEqual(['상승', '중립', '하락']);
    expect(['STRONG', 'MEDIUM', 'WEAK'].map(confirmationLabel)).toEqual(['강함', '보통', '약함']);
  });
});

describe('지표 약어 병기', () => {
  it.each([
    ['RSI(14) 35↓ 과매도', '14일 상대강도지수(RSI) 35↓ 과매도'],
    ['낙폭과대(20일선 -5%↓ 또는 RSI 40↓)', '낙폭과대(20일선 -5%↓ 또는 상대강도지수(RSI) 40↓)'],
    ['PER×PBR 22.5 이하', '주가수익비율(PER)×주가순자산비율(PBR) 22.5 이하'],
    ['저PER 또는 저PBR', '낮은 주가수익비율(PER) 또는 낮은 주가순자산비율(PBR)'],
    ['지수 MA60 위', '지수 60일 이동평균선(MA60) 위'],
    ['OBV 상승, OBV 약세', '누적 거래량 지표(OBV) 상승, OBV 약세'],
    ['상대강도지수(RSI) 30 이하', '상대강도지수(RSI) 30 이하'],
    ['KOSPI·KOSDAQ 거래량', '코스피·코스닥 거래량'],
    ['관리·CB 제외', '관리·CB 제외'],
  ])('%s', (text, expected) => {
    expect(expandTerms(text)).toBe(expected);
  });

  it('신호 구성 요소의 라벨과 값을 풀어 쓴다', () => {
    expect(componentLabel('BB 하단 터치')).toBe('볼린저 밴드(BB) 하단 터치');
    expect(componentLabel('채널 폭 W')).toBe('채널 폭');
    expect(componentValue('POC 997원 위')).toBe('최대 거래량 가격대(POC) 997원 위');
    expect(componentValue('tsl 1,000원 상향')).toBe('추적 손절선 1,000원 상향');
    expect(componentValue('R1 저점권 급락 반전 핵심')).toBe('저점 급락 반전');
  });

  it('추천에 붙은 핵심 조합 코드를 이름으로 바꾼다', () => {
    expect(['R5', '핵심 R3', '핵심 조합 R4', '추세+수급'].map(coreMatchLabel))
      .toEqual(['신저가 반등', '수렴 돌파+수급 확인', '3일 하락 후 첫 상승+수급 확인', '추세+수급']);
  });
});
