import { describe, expect, test } from 'vitest';
import { buildReasonItem } from '@/lib/card-display';
import type { SignalComponent } from '@/lib/adapt';

describe('card-display', () => {
  test('근거는 ok 컴포넌트 앞 2개를 압축 표시', () => {
    const components: SignalComponent[] = [
      { key: 'rsi_oversold', label: 'RSI 과매도', status: 'ok', value: '28.5' },
      { key: 'double_bottom', label: '쌍바닥', status: 'ok', value: null },
      { key: 'bullish_engulfing', label: '장악형 양봉', status: 'ok', value: null },
    ];

    expect(buildReasonItem(components, 'MEAN REVERSION')).toEqual({
      label: '근거',
      value: '상대강도 과매도 · 쌍바닥',
      sub: null,
      tone: 'var(--body)',
    });
  });

  test('ok가 없으면 warn 근거를 표시', () => {
    const components: SignalComponent[] = [
      { key: 'momentum_15d', label: '15일 상대강도', status: 'warn', value: '+1.8%' },
    ];

    expect(buildReasonItem(components, 'MOMENTUM')).toEqual({
      label: '근거',
      value: '15일 상대강도',
      sub: null,
      tone: 'var(--quality-warn)',
    });
  });

  test('근거가 없으면 전략 라벨로 fallback', () => {
    expect(buildReasonItem([], 'BULL FLAG')).toEqual({
      label: '근거',
      value: 'BULL FLAG',
      sub: null,
      tone: 'var(--body)',
    });
  });
});
