// offset이 없는 생성 시각은 국내 시장 시각으로 해석한다.
export function timestamp(value: string) {
  return Date.parse(/(Z|[+-]\d{2}:?\d{2})$/i.test(value) ? value : value + '+09:00');
}

export function isStale(value: string, now: number) {
  const time = timestamp(value);
  return !Number.isFinite(time) || now - time > 2 * 60 * 60 * 1000;
}

const kst = new Intl.DateTimeFormat('sv-SE', {
  timeZone: 'Asia/Seoul', dateStyle: 'short', timeStyle: 'medium',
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
