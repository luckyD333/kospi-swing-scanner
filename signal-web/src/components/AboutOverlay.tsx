'use client';

import { useEffect, useState } from 'react';
import { ts } from '@/lib/typography';

interface Props {
  open: boolean;
  onClose: () => void;
}

const STEPS = [
  { num: '01', title: '후보 확인', desc: '일봉 후보는 평일 장 마감 후 스캔으로 전날 확정 종가를 기준 삼아 뽑습니다. 현재가와 신호 상태는 장중 2분마다, 1시간봉 신호는 30분마다 갱신돼요.', accent: 'var(--accent)' },
  { num: '02', title: '주문 라벨대로 진입', desc: '일봉 신호는 뜬 다음 거래일 진입을 기준으로 설계했습니다. 진입가 아래 라벨이 주문 방법이에요. 역지정가는 진입가를 넘어설 때 체결되는 주문, 지정가는 눌림을 기다리는 주문, 상한 지정가는 표시된 금액까지만 따라가라는 뜻입니다.', accent: 'var(--quality-good)' },
  { num: '03', title: '유효기간 안에 정리', desc: '일봉 신호는 뜬 날과 다음 거래일까지만 유효합니다. 목표가에 닿거나 손절가를 이탈하면 그날 목록에서 빠져요.', accent: 'var(--warning)' },
] as const;

const STRATEGIES = [
  {
    title: '과매도 반등', focus: '평균 회귀', tf: '일봉 · 주봉 · 1시간봉',
    principle: '과매도 구간에서 가격이 평균으로 되돌아오는 성질을 노려요. 네 가지 신호가 동시에 맞을 때만 진입해 오탐을 줄입니다. 추세를 거스르는 전략이에요.',
    entry: '최근 10봉 내 14일 상대강도지수(RSI) 32 이하 · 볼린저 밴드(BB) 하단 이탈 또는 연속 음봉 · 최근 3봉 내 쌍바닥 · 장악형 양봉 + 당일 양봉',
    caution: '목표가가 고정 수익률이 아니라 20일 이동평균선까지의 복귀예요. 이미 평균 가까이 올라온 종목은 남은 폭이 짧습니다. 2차 바닥이 최근 3봉 안에 있어야 하므로 하루만 늦어도 근거가 약해져요.',
  },
  {
    title: '돌파 후 지지 확인', focus: '추세선·채널 격자', tf: '일봉 · 주봉',
    principle: '뚫린 저항선이 지지선으로 역할을 바꾸는 성질을 씁니다. 하락 추세선을 거래량을 동반해 넘은 뒤, 그 선이나 위쪽 격자선까지 되밀렸다가 지지되면 매수해요.',
    entry: '고점 두 개를 이은 기준선을 평균 실제 변동폭(ATR) 0.5배 이상 + 거래량을 동반해 돌파(최근 30봉 내) · 이후 기준선 아래 종가 마감이 한 번도 없음 · 선 위에서 저가가 선에 닿고 종가는 선 위 유지',
    caution: '목표가가 수익률이 아니라 차트상 바로 위의 선이라 종목마다 거리가 크게 다릅니다. 1차·2차 목표가 같아 부분 익절 구간이 없어요. 돌파한 선을 종가로 다시 깨면 근거가 사라집니다.',
  },
  {
    title: '추세 전환', focus: '하이킨아시', tf: '일봉',
    principle: '평활 캔들인 하이킨아시의 방향이 하락에서 상승으로 바뀌는 첫 봉을 잡아요. 전환 자리가 매물대 위이거나 직전 파동의 되돌림 지점 근처일 때만 인정합니다.',
    entry: '하이킨아시 종가가 직전 5봉 채널 상단을 상향 돌파 · 최대 거래량 가격대(POC) 위 또는 피보나치 61.8%에서 평균 실제 변동폭(ATR) 0.5배 이내 중 하나 충족',
    caution: '전환 첫 봉이라 되돌림이 잦아요. 추적 손절선이 손절가 후보로 들어가는데 이 선을 이탈하면 지표상 전환이 취소된 것이니 바로 정리하세요. 하이킨아시 값은 실제 종가와 달라서 일반 차트와 눈으로 비교하면 어긋나 보입니다.',
  },
  {
    title: '저점 급락 반전', focus: '핵심 조합', tf: '일봉',
    principle: '60일 저점 부근에서 급락한 종목이 되돌아서는 자리를 노려요.',
    entry: '60일 최저가 +10% 이내 · 당일 또는 3일 -5% 이상 급락 · 14일 상대강도지수(RSI) 35 이하 · 긴 아래꼬리 또는 거래량 1.5배 이상',
    caution: '백테스트에서 비용을 빼면 손실이라 수익이 검증된 조합이 아니에요. 손절 -4%, 목표 +8%, 만기 10거래일이 기준입니다.',
  },
  {
    title: '신저가 반등', focus: '핵심 조합', tf: '일봉',
    principle: '60일 신저가 부근에서 거래량이 붙은 반등 양봉을 잡아요.',
    entry: '최근 5일 최저가가 60일 최저가의 2% 이내 · 반등 양봉 · 거래량 2배 이상 · 최근 3일 내 14일 상대강도지수(RSI) 30 이하',
    caution: '백테스트에서 비용을 빼면 손실이라 수익이 검증된 조합이 아니에요. 손절 -4%, 목표 +8%, 만기 10거래일이 기준입니다.',
  },
  {
    title: '수렴 돌파+수급 확인', focus: '핵심 조합', tf: '일봉',
    principle: '저점을 높이며 수렴하던 가격이 거래량과 함께 위로 뚫는 자리를 잡아요.',
    entry: '고점 평평·저점 상승 수렴 · 20일 고가 종가 돌파 · 거래량 1.5배 이상 · 14일 상대강도지수(RSI) 55 이상 · 외국인·기관 5일 합산 순매수',
    caution: '백테스트에서 비용을 빼면 손실이라 수익이 검증된 조합이 아니에요. 손절 -4%, 목표 +8%, 만기 10거래일이 기준이고, 돌파선의 97% 아래로 내려가도 손절합니다.',
  },
  {
    title: '3일 하락 후 첫 상승+수급 확인', focus: '핵심 조합', tf: '일봉',
    principle: '많이 빠진 종목이 사흘 연속 하락을 멈추고 처음 오르는 날을 잡아요.',
    entry: '20일선 -5% 이하 또는 14일 상대강도지수(RSI) 40 이하 · 3연속 음봉 뒤 첫 양봉 · 외국인·기관 합산 순매수',
    caution: '수급 필터 효과는 33건만으로 본 값이라 아직 검증되지 않았어요. 손절 -4%, 목표 +8%, 만기 10거래일이 기준입니다.',
  },
] as const;

const TERMS = [
  { term: '상대강도지수(RSI)', def: '14일 기준 과매수·과매도를 재는 값. 30 아래면 과매도, 70 위면 과매수' },
  { term: '평균 실제 변동폭(ATR)', def: '최근 14일 동안 하루에 움직인 폭의 평균. 손절 거리와 돌파 강도의 기준 단위로 쓰여요' },
  { term: '5일·20일 이동평균선(MA5·MA20)', def: '최근 5일·20일 종가의 평균을 이은 선. 단기 흐름과 추세선 역할' },
  { term: '볼린저 밴드(BB)', def: '20일 평균 ±2 표준편차로 그린 변동 범위' },
  { term: '최대 거래량 가격대(POC)', def: '매물대에서 거래가 가장 많이 몰린 가격' },
  { term: '이동평균수렴·확산지수(MACD)', def: '단기와 장기 이동평균의 차이로 추세 변화를 보는 값' },
  { term: '누적 거래량 지표(OBV)', def: '오른 날 거래량은 더하고 내린 날 거래량은 빼서 매집 여부를 보는 값' },
  { term: '하이킨아시', def: '연속된 봉을 평활해 추세 방향을 또렷하게 만든 캔들' },
  { term: '봉',    def: '캔들 하나. 일봉 1개가 1거래일, 주봉 1개가 1주' },
  { term: '주가수익비율(PER)', def: '주가를 주당순이익으로 나눈 값. 낮을수록 이익에 비해 주가가 낮아요' },
  { term: '자기자본이익률(ROE)', def: '자기자본에 대한 순이익의 비율' },
  { term: '주가순자산비율(PBR)', def: '주가를 주당순자산으로 나눈 값. 1배 아래면 장부상 순자산보다 주가가 낮아요' },
  { term: '최대 낙폭(MDD)', def: '자산이 이전 최고점에서 가장 크게 줄어든 비율' },
  { term: 'ETF', def: '상장지수펀드. 지수나 자산의 가격을 따라가도록 만들어 주식처럼 거래하는 펀드' },
  { term: 'ETN', def: '상장지수증권. 증권사가 지수에 연동된 수익을 지급하기로 약속하고 발행한 증권' },
  { term: 'D+N',   def: '신호가 뜬 날로부터 N거래일 뒤' },
  { term: '일봉·1시간봉·주봉', def: '신호를 만든 봉 단위. 봉 하나가 각각 하루·1시간·1주를 나타내요' },
  { term: '코스피 장세', def: '국면은 큰 흐름, 세부 장세는 단기 흐름이에요. 초입·중간·후반은 과거 지속 기간과 비교한 값이에요. 이번 주 매수 규칙은 지난주 확정 주봉을 기준으로 해요' },
  { term: '전략용 시장 국면', def: '상승·중립·하락 3단계. 점수 가중에 이미 반영되어 있어 따로 할 일은 없어요' },
  { term: '신호 등급', def: '강함·보통·약함 3단계. 진입 근거가 얼마나 겹쳐 있는지 나타내요' },
  { term: '신호 만료', def: '유효기간이 지난 신호. 목록에서는 자동으로 빠집니다' },
  { term: '공포·탐욕 지수', def: '국내 주식의 국면 점수, 시장 폭(최근 5거래일 평균 상승 종목 비율과 20일선 위 종목 비율의 평균), 실현변동성을 직전 90거래일과, 코스피가 125일 평균에서 떨어진 정도를 직전 250거래일과 비교해요. 변동성은 낮을수록 높은 점수를 줘요. 하락장에서도 네 점수 평균이 탐욕 구간에 들 수 있어요. 매수 판단에는 반영하지 않아요' },
  { term: '코스피 변동성 지수(VKOSPI)', def: '코스피200 옵션에서 산출한 변동성 지수. 참고용' },
] as const;

export default function AboutOverlay({ open, onClose }: Props) {
  const [visible, setVisible] = useState(false);
  const [mounted, setMounted] = useState(false);

  // mount/unmount 제어 — fade 완료 후 unmount
  useEffect(() => {
    if (open) {
      setMounted(true);
      requestAnimationFrame(() => requestAnimationFrame(() => setVisible(true)));
    } else {
      setVisible(false);
      const t = setTimeout(() => setMounted(false), 340);
      return () => clearTimeout(t);
    }
  }, [open]);

  // ESC 닫기
  useEffect(() => {
    if (!open) return;
    const handler = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose(); };
    window.addEventListener('keydown', handler);
    return () => window.removeEventListener('keydown', handler);
  }, [open, onClose]);

  // body scroll lock
  useEffect(() => {
    if (open) {
      document.body.style.overflow = 'hidden';
    } else {
      document.body.style.overflow = '';
    }
    return () => { document.body.style.overflow = ''; };
  }, [open]);

  if (!mounted) return null;

  return (
    <div
      onClick={onClose}
      style={{
        position: 'fixed',
        inset: 0,
        zIndex: 1000,
        background: 'rgba(0,0,0,0.92)',
        backdropFilter: 'blur(14px)',
        opacity: visible ? 1 : 0,
        transition: 'opacity 240ms ease',
        overflowY: 'auto',
        display: 'flex',
        justifyContent: 'center',
      }}
    >
      <div
        onClick={e => e.stopPropagation()}
        style={{
          maxWidth: '1080px',
          width: '100%',
          padding: '0 40px 80px',
          transform: visible ? 'translateY(0)' : 'translateY(-12px)',
          transition: 'transform 320ms cubic-bezier(0.22, 1, 0.36, 1)',
        }}
      >
        {/* 헤더 */}
        <div style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          height: '72px',
          borderBottom: '1px solid var(--hairline)',
          marginBottom: '80px',
        }}>
          <span style={{ ...ts('wordmark', 'var(--muted)'), letterSpacing: '0.12em' }}>
            SIG-BORA — 안내
          </span>
          <button
            onClick={onClose}
            style={{
              ...ts('caption', 'var(--muted)'),
              background: 'none',
              border: '1px solid var(--hairline)',
              borderRadius: 'var(--radius-sm)',
              padding: '6px 14px',
              cursor: 'pointer',
              display: 'flex',
              alignItems: 'center',
              gap: '6px',
              transition: 'color 150ms, border-color 150ms',
            }}
          >
            ✕ 닫기 <span style={{ ...ts('caption-sm', 'var(--muted-soft)') }}>[ESC]</span>
          </button>
        </div>

        {/* HERO */}
        <div style={{ marginBottom: '80px' }}>
          <p style={{
            ...ts('body-md', 'var(--body)'),
            margin: 0,
            lineHeight: 1.7,
          }}>
            매일 장 마감 후 코스피·코스닥에서 거래량과 시가총액이 모두 상위 500위 안에 드는 종목을 중심으로 다음 날 주목할 만한 종목 후보를 정리합니다. 3가지 전략과 4가지 핵심 조합이 각자의 기준으로 신호를 포착해 추천순으로 정렬합니다. 정렬 기준은 목록 위에서 바꿀 수 있어요. 매수 추천이 아닌 관찰 명세서입니다. 최종 판단은 직접 하세요.
          </p>
        </div>

        {/* 3-스텝 그리드 */}
        <div style={{ marginBottom: '80px' }}>
          <p style={{ ...ts('caption', 'var(--muted)'), letterSpacing: '0.1em', marginBottom: '32px' }}>
            어떻게 사용하나요
          </p>
          <div style={{
            display: 'grid',
            gridTemplateColumns: 'repeat(auto-fill, minmax(280px, 1fr))',
            gap: '1px',
            background: 'var(--hairline)',
            border: '1px solid var(--hairline)',
          }}>
            {STEPS.map(s => (
              <div key={s.num} style={{ background: 'var(--canvas)', padding: '40px 32px', borderTop: `3px solid ${s.accent}` }}>
                <div style={{
                  fontFamily: 'var(--f-mono-stack)',
                  fontSize: '11px',
                  color: s.accent,
                  letterSpacing: '0.1em',
                  marginBottom: '16px',
                }}>
                  {s.num}
                </div>
                <div style={{ ...ts('title-md', 'var(--ink)'), marginBottom: '12px' }}>
                  {s.title}
                </div>
                <div style={{ ...ts('body-md', 'var(--body)'), lineHeight: 1.6 }}>
                  {s.desc}
                </div>
              </div>
            ))}
          </div>
        </div>

        {/* 전략별 참고사항 */}
        <div style={{ marginBottom: '80px' }}>
          <p style={{ ...ts('caption', 'var(--muted)'), letterSpacing: '0.1em', marginBottom: '32px' }}>
            전략별 참고사항
          </p>
          <div style={{
            display: 'grid',
            gridTemplateColumns: 'repeat(auto-fill, minmax(280px, 1fr))',
            gap: '1px',
            background: 'var(--hairline)',
            border: '1px solid var(--hairline)',
          }}>
            {STRATEGIES.map(s => (
              <div key={s.title} style={{ background: 'var(--canvas)', padding: '40px 32px' }}>
                <div style={{ ...ts('title-md', 'var(--ink)'), marginBottom: '8px' }}>
                  {s.title}
                </div>
                <div style={{ ...ts('caption', 'var(--warning)'), marginBottom: '4px' }}>
                  {s.focus}
                </div>
                <div style={{ ...ts('caption-sm', 'var(--muted-soft)'), marginBottom: '16px' }}>
                  {s.tf}
                </div>
                <div style={{ ...ts('body-md', 'var(--body)'), lineHeight: 1.6, marginBottom: '16px' }}>
                  {s.principle}
                </div>
                <div style={{ ...ts('caption-sm', 'var(--muted)'), letterSpacing: '0.08em', marginBottom: '4px' }}>
                  진입 조건
                </div>
                <div style={{ ...ts('caption', 'var(--body)'), lineHeight: 1.55, marginBottom: '16px' }}>
                  {s.entry}
                </div>
                <div style={{ ...ts('caption-sm', 'var(--muted)'), letterSpacing: '0.08em', marginBottom: '4px' }}>
                  주의
                </div>
                <div style={{ ...ts('caption', 'var(--body)'), lineHeight: 1.55 }}>
                  {s.caution}
                </div>
              </div>
            ))}
          </div>
        </div>

        {/* 약어 사전 (full-width 2-column grid) */}
        <div style={{ marginBottom: '60px' }}>
          <p style={{ ...ts('caption', 'var(--muted)'), letterSpacing: '0.1em', marginBottom: '24px' }}>
            용어 사전
          </p>
          <div style={{
            display: 'grid',
            gridTemplateColumns: 'repeat(auto-fill, minmax(280px, 1fr))',
            gap: '14px 32px',
          }}>
            {TERMS.map(t => (
              <div key={t.term} style={{ display: 'flex', gap: '12px' }}>
                <span style={{
                  fontFamily: 'var(--f-mono-stack)',
                  fontSize: '11px',
                  color: 'var(--warning)',
                  letterSpacing: '0.08em',
                  width: '110px',
                  flexShrink: 0,
                  paddingTop: '1px',
                }}>
                  {t.term}
                </span>
                <span style={{ ...ts('caption', 'var(--body)'), lineHeight: 1.5 }}>
                  {t.def}
                </span>
              </div>
            ))}
          </div>
        </div>

        {/* 주의 박스 */}
        <div style={{
          border: '1px solid var(--hairline)',
          borderLeft: '3px solid var(--warning)',
          padding: '24px 28px',
          background: 'rgba(212,160,23,0.04)',
        }}>
          <p style={{ ...ts('caption', 'var(--warning)'), letterSpacing: '0.08em', marginBottom: '8px' }}>
            투자 위험 안내
          </p>
          <p style={{ ...ts('body-md', 'var(--muted)'), margin: 0, lineHeight: 1.7 }}>
            본 시그널은 알고리즘이 생성한 결과로 투자 권유가 아닙니다.
            주식 투자는 원금 손실의 위험이 있으며, 모든 투자 결정의 책임은 투자자 본인에게 있습니다.
          </p>
        </div>
      </div>
    </div>
  );
}
