'use client';

import { useEffect, useState } from 'react';
import { unavailable } from '@/lib/detail-view';
import { formatPrice } from '@/lib/judge';
import type { LlmPrices } from '@/types/llm-judgment';
import styles from './Detail.module.css';

// 검증된 대표 계획 가격만 쓴다. 빈 입력에서 시작하고 기본 시드·계좌 연동이 없다.
// 만료·차단·공시 보류 등으로 비활성화되면 입력이 꺼지고 이전 계산 결과가 제거된다.
export default function PlanCalculator({ prices, enabled, validityLabel }: {
  prices?: LlmPrices | null;
  enabled: boolean;
  validityLabel: string;
}) {
  const [amount, setAmount] = useState('');
  const usable = enabled && prices != null
    && 0 < prices.stop && prices.stop < prices.entry && prices.entry < prices.target;
  useEffect(() => {
    if (!usable) setAmount('');
  }, [usable]);

  const invested = Number(amount.replace(/[^\d]/g, ''));
  const quantity = usable && invested > 0 ? Math.floor(invested / prices.entry) : 0;
  const rr = prices && prices.entry > prices.stop
    ? (prices.target - prices.entry) / (prices.entry - prices.stop) : null;

  return <div className={styles.calculator}>
    <label>투자금<input type="text" inputMode="numeric" value={amount}
      disabled={!usable} placeholder="금액 입력"
      onChange={event => setAmount(event.target.value)} /></label>
    {!usable
      ? <p className={styles.meta}>
        {unavailable(prices ? `계획 비활성 · ${validityLabel}` : '가격 계획 없음')}
      </p>
      : quantity > 0 && prices && <dl>
        <div><dt>수량</dt><dd>{quantity.toLocaleString('ko-KR')}주</dd></div>
        <div><dt>투입 금액</dt><dd>{formatPrice(quantity * prices.entry)}</dd></div>
        <div><dt>예상 손실액</dt><dd>{formatPrice(quantity * (prices.entry - prices.stop))}</dd></div>
        <div><dt>예상 이익액</dt><dd>{formatPrice(quantity * (prices.target - prices.entry))}</dd></div>
        <div><dt>손익비</dt><dd>{rr == null ? unavailable('손익비 산출 불가') : rr.toFixed(2)}</dd></div>
      </dl>}
    <p className={styles.meta}>수수료·세금 제외</p>
  </div>;
}
