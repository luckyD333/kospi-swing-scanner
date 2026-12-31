'use client';

import React from 'react';
import type { GridCard } from '@/lib/home-grid';
import { confirmationLabel, productTypeLabel } from '@/lib/labels';
import { confirmationColor, signalStatusBadge } from '@/lib/signal-colors';
import { formatTickerState } from '@/lib/ticker-state';
import { buildReasonItem } from '@/lib/card-display';
import CardShell, { MetricRow, type Badge } from './CardShell';
import { confidenceMetric } from './LlmVerdict';

const fmtPrice = (v: number | null | undefined): string => v == null ? '—' : v.toLocaleString('ko-KR');

const fmtScore = (v: number | null | undefined): string => v == null ? '—' : v.toFixed(1);

// 1h 만료 countdown (signalDate + TF별 임계, KST 고정 파싱). 렌더 시점 계산 — 120s refresh 의존.
function expiryText(signalDate: string | null) {
  if (!signalDate) return null;
  const sdRaw = signalDate.includes('+') || signalDate.endsWith('Z')
    ? signalDate
    : `${signalDate}+09:00`;
  const expiry = new Date(sdRaw).getTime() + 2 * 3600_000;  // 1h 신호 = 2봉
  if (Number.isNaN(expiry)) return null;
  const remainMin = Math.floor((expiry - Date.now()) / 60_000);
  if (remainMin <= 0) return '만료';
  if (remainMin >= 60) return `${Math.floor(remainMin / 60)}시간 ${remainMin % 60}분`;
  return `${remainMin}분 남음`;
}

// 출처마다 다른 값을 같은 항목으로 맞춘다. 전략 신호는 지표로, AI 추천과 스크리너는 단계로 상태를 나타낸다.
function commonFields(card: GridCard) {
  if (card.source === 'AI 추천' || card.source === '스크리너') {
    return { score: card.score, state: { label: '상태', value: card.stage || '—' } };
  }
  const { label, sub, tone } = formatTickerState(card.rsi, card.perTickerRegime, card.atrBucket);
  return { score: card.signalStrength, state: { label: '상태', value: label, sub, tone } };
}

export default React.memo(function TickerCard({ card, index }: { card: GridCard; index: number }) {
  const { entry, stop, target1, signalStatus, signalFreshness, productType, source, confirmationLevel } = card;
  const standalone = source === 'AI 추천' || source === '스크리너';
  const status = signalStatusBadge(signalStatus);
  const expiry = card.timeframe === '1h' ? expiryText(card.signalDate) : null;
  const { score, state } = commonFields(card);
  const badges: Badge[] = (card.sources ?? []).map(label => ({ label }));
  if (card.excluded) badges.push({ label: '스크리너 제외 사유 있음', tone: 'var(--quality-warn)' });
  if (status) badges.push({ label: status.label, tone: status.color });
  if (signalFreshness?.plan_expired) badges.push({ label: '신호 만료', tone: 'var(--quality-warn)' });
  if (expiry) badges.push(expiry === '만료' ? { label: '1시간봉 만료', tone: 'var(--quality-bad)' } : { label: `1시간봉 ${expiry}` });

  return (
    <CardShell
      name={card.name} ticker={card.ticker} index={index} badges={badges}
      productLabel={productType && !['STOCK', 'UNKNOWN'].includes(productType) ? productTypeLabel(productType) : null}
      priceDisplay={card.priceDisplay} changeDisplay={card.changeDisplay} direction={card.direction}
      dimmed={!standalone && (signalStatus !== 'VALID' || signalFreshness?.plan_expired)}
    >
      <MetricRow compact={Math.max(entry ?? 0, stop ?? 0, target1 ?? 0) >= 100_000} items={[
        { label: '진입가', value: fmtPrice(entry), tone: 'var(--link)' },
        { label: '손절가', value: fmtPrice(stop), tone: 'var(--quality-bad)' },
        {
          label: '목표가', value: fmtPrice(target1), tone: 'var(--quality-good)',
          sub: target1 != null && card.targetEstimated && '추정',
        },
      ]} />
      <MetricRow items={[
        confidenceMetric(card.llm),
        {
          label: '점수', value: fmtScore(score),
          sub: confirmationLevel && card.strategyId?.startsWith('strategy_one_') && (
            <span style={{ color: confirmationColor(confirmationLevel) }}>{confirmationLabel(confirmationLevel)}</span>
          ),
        },
        state,
      ]} />
      <MetricRow items={[buildReasonItem(card.signalComponents, card.strategyLabel)]} />
    </CardShell>
  );
});
