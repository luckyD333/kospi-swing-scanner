import { expect, it } from 'vitest';
import { isBatchStale } from './judge-screen';
import { isStale } from './judge';

it('휴장일 저녁에는 직전 거래일 마감본을 정상으로 판정한다', () => {
  const now = Date.parse('2026-12-25T19:00:00+09:00');
  expect(isBatchStale(Date.parse('2026-12-24T16:30:00+09:00'), now)).toBe(false);
  expect(isStale('2026-12-24T15:45:00+09:00', now)).toBe(false);
  expect(isStale('2026-12-23T15:45:00+09:00', now)).toBe(true);
});
