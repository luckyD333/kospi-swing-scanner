export function confirmationColor(level: string): string {
  if (level === 'STRONG') return 'var(--quality-good)';
  if (level === 'MEDIUM') return 'var(--quality-warn)';
  return 'var(--quality-bad)';
}

export interface SignalStatusBadgeStyle {
  label: string;
  color: string;
}

export function signalStatusBadge(
  status: string | undefined | null,
): SignalStatusBadgeStyle | null {
  switch (status) {
    case 'TARGET_REACHED':
      return { label: '목표', color: 'var(--quality-good)' };
    case 'STOPPED_OUT':
      return { label: '손절', color: 'var(--quality-bad)' };
    case 'STALE':
      return { label: '만료', color: 'var(--muted)' };
    default:
      return null;
  }
}
