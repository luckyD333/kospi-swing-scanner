interface Props {
  priceDisplay: string;
  changeDisplay?: string | null;
  direction?: 'up' | 'down' | 'flat';
  fontSize: string;
  color?: string;
}

export default function PriceDisplay({ priceDisplay, changeDisplay, direction, fontSize, color }: Props) {
  // 한국 관례: 상승=빨강 / 하락=파랑 / 보합=화이트
  const directionColor =
    direction === 'up' ? 'var(--gain)' :
    direction === 'down' ? 'var(--loss)' :
    'var(--flat)';

  return (
    <div style={{ display: 'flex', alignItems: 'baseline', gap: '16px', flexWrap: 'wrap' }}>
      <span style={{
        fontFamily: 'var(--f-mono-stack)',
        fontSize,
        fontWeight: 400,
        lineHeight: 1.1,
        letterSpacing: '-0.5px',
        color: color ?? directionColor,
      }}>
        {priceDisplay}
      </span>
      {changeDisplay != null && (
        <span style={{
          fontFamily: 'var(--f-mono-stack)',
          fontSize: `calc(${fontSize} * 0.55)`,
          fontWeight: 400,
          color: directionColor,
          letterSpacing: '1px',
        }}>
          {changeDisplay}
        </span>
      )}
    </div>
  );
}
