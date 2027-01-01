import Link from 'next/link';
import { SCREEN_MIN_SCORE } from '@/lib/home-grid';
import { isBatchStale } from '@/lib/judge-screen';
import { formatChange, formatPrice, formatKST, isStale, timestamp } from '@/lib/judge';
import type { JudgeScreenResponse } from '@/types/judge-screen';
import type { MuseResultsResponse } from '@/types/muse-results';
import styles from './HomeCandidates.module.css';

interface Props {
  confirmed: string[];
  muse: MuseResultsResponse | null;
  screen: JudgeScreenResponse | null;
}

function SectionTime({ value, stale }: { value: string; stale: boolean }) {
  return (
    <>
      <p>기준 시각 {formatKST(value)}</p>
      {stale && <p role="alert" style={{ color: 'var(--quality-warn)' }}>오래된 데이터 · 최근 갱신 누락</p>}
    </>
  );
}

export default function HomeSections({ confirmed, muse, screen }: Props) {
  const now = Date.now();
  const picks = [...(muse?.latest?.picks ?? [])].sort((a, b) => a.rank - b.rank).slice(0, 10);
  const stocks = (screen?.stocks ?? [])
    .filter(stock => stock.score != null && stock.score >= 70)
    .sort((a, b) => b.score! - a.score!);

  // 실제 목록에 포함된 종목 코드로 다른 출처만 표시한다.
  const signals = new Set(confirmed.map(code => code.toUpperCase()));
  const recommended = new Set(picks.map(p => p.code.toUpperCase()));
  const highScores = new Set(stocks.map(s => s.code.toUpperCase()));

  function badges(rawCode: string, source: 'muse' | 'screen') {
    const code = rawCode.toUpperCase();
    return (
      <>
        {signals.has(code) && <span className={styles.badge}>전략 신호</span>}
        {source === 'screen' && recommended.has(code) && <span className={styles.badge}>AI 분석</span>}
        {source === 'muse' && highScores.has(code) && <span className={styles.badge}>{SCREEN_MIN_SCORE}점+</span>}
      </>
    );
  }

  return (
    <>
      <section className={styles.panel} aria-label="AI 분석">
        <div className={styles.heading}>
          <h2>AI 분석</h2>
          <Link href="/judge">추천 상세 보기 →</Link>
        </div>
        {muse?.latest && (
          <SectionTime value={muse.latest.generated_at} stale={isStale(muse.latest.generated_at, now)} />
        )}
        {!picks.length ? (
          <p role="status">{muse ? 'AI 분석 종목 없음' : 'AI 분석을 불러오지 못했습니다'}</p>
        ) : (
          <ul>
            {picks.map(pick => (
              <li key={pick.code}>
                <div className={styles.title}>
                  <strong>{pick.rank}위 {pick.name}</strong>
                  {badges(pick.code, 'muse')}
                </div>
                {(pick.price != null || pick.pct_change != null) && (
                  <p>
                    {pick.price != null && formatPrice(pick.price)}{' '}
                    {pick.pct_change != null && (
                      <span style={{ color: pick.pct_change > 0 ? 'var(--gain)' : pick.pct_change < 0 ? 'var(--loss)' : 'var(--flat)' }}>
                        {formatChange(pick.pct_change)}
                      </span>
                    )}
                  </p>
                )}
                <p className={styles.reason}>{pick.reason || '선정 이유 없음'}</p>
              </li>
            ))}
          </ul>
        )}
      </section>
      <section className={styles.panel} aria-label={`기술 분석 점수 ${SCREEN_MIN_SCORE}점 이상`}>
        <div className={styles.heading}>
          <h2>기술 분석 점수 {SCREEN_MIN_SCORE}점 이상</h2>
          <Link href="/screen">기술 분석 보기 →</Link>
        </div>
        {screen?.status === 'ok' && (
          <SectionTime value={screen.generated_at} stale={isBatchStale(timestamp(screen.generated_at), now)} />
        )}
        {screen?.status === 'empty' ? (
          <p role="status">아직 배치가 실행되지 않았습니다</p>
        ) : !stocks.length ? (
          <p role="status">{screen ? `${SCREEN_MIN_SCORE}점 이상 종목 없음` : '기술 분석을 불러오지 못했습니다'}</p>
        ) : (
          <ul>
            {stocks.map(stock => (
              <li key={stock.code}>
                <div className={styles.title}>
                  <strong>{stock.name} · {stock.score}점</strong>
                  {stock.exclusions.length > 0 && <span className={styles.badge}>제외 사유 있음</span>}
                  {badges(stock.code, 'screen')}
                </div>
                <p>{[stock.verdict, stock.stage_name].filter(Boolean).join(' · ')}</p>
              </li>
            ))}
          </ul>
        )}
      </section>
    </>
  );
}
