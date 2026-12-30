'use client';

import React from 'react';
import type { GridCard } from '@/lib/home-grid';
import { HOLDING_GUIDE_ENABLED } from '@/lib/adapt';
import { confirmationLabel, productTypeLabel, timeframeLabel } from '@/lib/labels';
import { confirmationColor, signalStatusBadge } from '@/lib/signal-colors';
import { formatTickerState } from '@/lib/ticker-state';
import { buildCheckItem, buildReasonItem } from '@/lib/card-display';
import CardShell, { MetricRow, type Badge } from './CardShell';
import styles from './Card.module.css';

const fmtNum = (v: number | null): string =>
  v == null ? '—' : v.toLocaleString('ko-KR');

const fmtScore = (v: number | null): string => v == null ? '—' : v.toFixed(1);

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

function SignalBody({ card }: { card: GridCard }) {
  const { currentPrice, stop, target1, timeframe, strategyLabel, allStrategyTags, confirmationLevel,
    recommendedHoldingBars, holdingConfidence, holdingStatus } = card;
  const isIntraday = timeframe === '1h';
  const tickerState = formatTickerState(card.rsi, card.perTickerRegime, card.atrBucket);
  const tags = allStrategyTags?.length ? allStrategyTags : [{ label: strategyLabel, timeframe }];

  return (
    <>
      <MetricRow items={[
        buildReasonItem(card.signalComponents, strategyLabel),
        buildCheckItem({
          currentPrice, stop, target1, isIntraday,
          expiryCountdown: isIntraday ? expiryText(card.signalDate) : null,
        }),
        { label: '종목상태', value: tickerState.label, sub: tickerState.sub, tone: tickerState.tone },
      ]} />
      {HOLDING_GUIDE_ENABLED && holdingStatus === 'OK' && recommendedHoldingBars != null && (
        <MetricRow items={[{
          label: '보유 가이드', value: `${recommendedHoldingBars}거래일`,
          sub: `${holdingConfidence != null ? `근거 ${Math.round(holdingConfidence * 100)}% · ` : ''}D+${recommendedHoldingBars} 매도 검토`,
        }]} />
      )}
      <MetricRow items={[
        {
          label: '신호 강도', value: fmtScore(card.signalStrength),
          sub: confirmationLevel && card.strategyId.startsWith('strategy_one_') && (
            <span style={{ color: confirmationColor(confirmationLevel) }}>{confirmationLabel(confirmationLevel)}</span>
          ),
        },
        { label: '잠재력 점수', value: fmtScore(card.decisionScore) },
        { label: '기회 점수', value: fmtScore(card.decisionRegretScore) },
      ]} />
      <p className={styles.note}>
        {[...new Set([...tags.map(t => t.label), ...tags.map(t => timeframeLabel(t.timeframe))])].join(' · ')}
      </p>
    </>
  );
}

export default React.memo(function TickerCard({ card, index }: { card: GridCard; index: number }) {
  const { entry, stop, target1, signalStatus, signalFreshness, productType, orderTypeLabel, maxChase, source } = card;
  const standalone = source === 'AI 추천' || source === '스크리너';
  const status = signalStatusBadge(signalStatus);
  const badges: Badge[] = (card.sources ?? []).map(label => ({ label }));
  if (card.excluded) badges.push({ label: '스크리너 제외 사유 있음', tone: 'var(--quality-warn)' });
  if (card.tradeBlocked) badges.push({ label: '매매 차단 · 계획 참고용', tone: 'var(--quality-warn)' });
  if (status) badges.push({ label: status.label, tone: status.color });
  if (signalFreshness?.plan_expired) badges.push({ label: '신호 만료', tone: 'var(--quality-warn)' });

  return (
    <CardShell
      name={card.name} ticker={card.ticker} index={index} badges={badges}
      productLabel={productType && !['STOCK', 'UNKNOWN'].includes(productType) ? productTypeLabel(productType) : null}
      priceDisplay={card.priceDisplay} changeDisplay={card.changeDisplay} direction={card.direction}
      dimmed={!standalone && (signalStatus !== 'VALID' || signalFreshness?.plan_expired)}
    >
      <MetricRow compact={Math.max(entry ?? 0, stop ?? 0, target1 ?? 0) >= 100_000} items={[
        {
          label: '진입', value: fmtNum(entry), tone: 'var(--link)',
          sub: orderTypeLabel && `${orderTypeLabel}${maxChase != null ? ` ${fmtNum(maxChase)}` : ''}`,
        },
        { label: '손절', value: fmtNum(stop), tone: 'var(--quality-bad)' },
        {
          label: '목표', tone: 'var(--quality-good)',
          value: `${fmtNum(target1)}${target1 != null && card.targetEstimated ? ' (추정)' : ''}`,
        },
      ]} />
      {standalone ? (
        <MetricRow items={[
          { label: '점수', value: card.score ?? '—' },
          { label: '단계', value: card.stage || '—' },
          source === 'AI 추천'
            ? { label: '추천 순위', value: card.rank ?? '—' }
            : { label: '판정', value: card.strategyLabel },
        ]} />
      ) : <SignalBody card={card} />}
      {(card.sources?.length ?? 0) > 1 && (
        <p className={styles.note}>표시 기준: {[source, card.sourceTime].filter(Boolean).join(' · ')}</p>
      )}
    </CardShell>
  );
});
