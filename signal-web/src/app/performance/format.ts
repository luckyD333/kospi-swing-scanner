// 표시값과 색상 판정에 같은 반올림 결과를 사용한다.
export function formatValue(value: number, unit: '%' | '원') {
  const rounded = unit === '%' ? Number(value.toFixed(2)) : Math.round(value);
  const amount = rounded === 0 ? 0 : rounded;
  const text = unit === '%' ? amount.toFixed(2) + '%' : amount.toLocaleString('ko-KR') + '원';
  return { amount, text };
}

export const pct = (value: number | null) => value === null ? '—' : formatValue(value, '%').text;
export const money = (value: number | null) => value === null ? '—' : formatValue(value, '원').text;
