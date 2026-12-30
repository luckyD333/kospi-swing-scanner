import { formatChange, formatPrice } from '@/lib/judge';
import { ts } from '@/lib/typography';
import styles from './PriceRange.module.css';

type Props = {
  price: number | null;
  entry: number | null;
  stop: number | null;
  target: number | null;
  estimated?: boolean;
};

export default function PriceRange({ price, entry, stop, target, estimated }: Props) {
  let bar = null;
  if (price != null && entry != null && stop != null && target != null) {
    const low = Math.min(stop, price);
    const high = Math.max(target, price);
    const left = (value: number) => ((value - low) / (high - low) * 100).toFixed(2) + '%';
    const status = price >= target ? '목표가 도달'
      : price <= stop ? '손절가 이하'
      : price < entry ? '진입가 아래'
      : price === entry ? '진입가와 같음'
      : `진입가보다 ${formatChange((price / entry - 1) * 100)}`;
    bar = (
      <>
        {high !== low && (
          <div
            className={styles.bar}
            role="img"
            aria-label={`손절 ${formatPrice(stop)}, 진입 ${formatPrice(entry)}, 현재 ${formatPrice(price)}, 목표 ${formatPrice(target)}`}
          >
            <span className={styles.entry} style={{ left: left(entry) }} />
            <span className={styles.price} style={{ left: left(price) }} />
          </div>
        )}
        <div style={ts('body-sm')}>{status}</div>
      </>
    );
  }

  return (
    <div className={styles.root}>
      <div className={styles.labels}>
        {([['진입', entry], ['손절', stop], ['목표', target]] as const).map(([name, value]) => (
          <span key={name}>
            <span style={ts('caption', 'var(--muted)')}>{name} </span>
            <span style={ts('body-sm')}>
              {formatPrice(value)}
              {name === '목표' && estimated && value != null && ' (추정)'}
            </span>
          </span>
        ))}
      </div>
      {bar}
    </div>
  );
}
