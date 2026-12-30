import type { SignalComponent } from '@/lib/adapt';
import { shortComponentLabel } from '@/lib/labels';

export interface CardMetricItem {
  label: string;
  value: string;
  sub: string | null;
  tone: string;
}

export function buildReasonItem(
  signalComponents: SignalComponent[],
  strategyLabel: string,
): CardMetricItem {
  const okComponents = signalComponents.filter((c) => c.status === 'ok');
  const displayComponents = (okComponents.length > 0
    ? okComponents
    : signalComponents.filter((c) => c.status === 'warn')
  ).slice(0, 2);

  if (displayComponents.length === 0) {
    return {
      label: '근거',
      value: strategyLabel || '—',
      sub: null,
      tone: 'var(--body)',
    };
  }

  return {
    label: '근거',
    value: displayComponents.map((c) => shortComponentLabel(c.label)).join(' · '),
    sub: null,
    tone: okComponents.length > 0 ? 'var(--body)' : 'var(--quality-warn)',
  };
}
