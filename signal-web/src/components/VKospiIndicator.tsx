import type { VKospiSnapshot } from '@/types/signal';
import { ts } from '@/lib/typography';

interface Props {
  data: VKospiSnapshot;
}

export default function VKospiIndicator({ data }: Props) {
  const changeColor = data.change_pct > 0
    ? 'var(--gain)'
    : data.change_pct < 0
      ? 'var(--loss)'
      : 'var(--flat)';
  const signedChange = `${data.change_pct > 0 ? '+' : ''}${data.change_pct.toFixed(2)}%`;
  const tooltip =
    `정보용 · 방향성 지표가 아님 · 매수 판단 미반영 · 기준일 ${data.asof} · 90일 ${data.percentile_90d.toFixed(1)}%`;

  return (
    <span title={tooltip}>
      <span style={ts('caption-sm', 'var(--muted)')}>코스피 변동성 지수(VKOSPI)</span>
      <span style={ts('caption', 'var(--body-strong)')}>{data.value.toFixed(2)}</span>
      <span style={ts('caption-sm', changeColor)}>{signedChange}</span>
    </span>
  );
}
