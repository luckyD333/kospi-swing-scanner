import { isTradingDay } from './trading-days';
// offset이 없는 생성 시각은 국내 시장 시각으로 해석한다.
export function timestamp(value: string) {
  return Date.parse(/(Z|[+-]\d{2}:?\d{2})$/i.test(value) ? value : value + '+09:00');
}

// 새 추천은 평일 장중에만 온다. 장이 닫혀 있는 동안에는 직전 거래일 15:30을 기준으로 삼아
// 마감 후 확정본이 저녁과 주말에 오래된 추천으로 표시되지 않게 한다. 첫 전송(09:45)은 10:00까지 기다린다.
function lastExpected(now: number) {
  const kstOffset = 9 * 3600000;
  const kst = now + kstOffset;
  const close = new Date(kst);
  close.setUTCHours(15, 30, 0, 0);
  const open = new Date(kst).setUTCHours(10, 0, 0, 0);
  if (kst < open) close.setUTCDate(close.getUTCDate() - 1);
  while (!isTradingDay(close)) close.setUTCDate(close.getUTCDate() - 1);
  return Math.min(now, close.getTime() - kstOffset);
}

export function isStale(value: string, now: number) {
  const time = timestamp(value);
  return !Number.isFinite(time) || lastExpected(now) - time > 2 * 60 * 60 * 1000;
}

const kst = new Intl.DateTimeFormat('sv-SE', {
  timeZone: 'Asia/Seoul', dateStyle: 'short', timeStyle: 'short',
});

export function formatKST(value: string) {
  const time = timestamp(value);
  return Number.isFinite(time) ? kst.format(time) + ' KST' : '—';
}

export function formatPrice(value: number | null) {
  return value == null ? '—' : value.toLocaleString('ko-KR') + '원';
}

export function formatChange(value: number | null) {
  return value == null ? '—' : `${value > 0 ? '+' : ''}${value.toFixed(2)}%`;
}
