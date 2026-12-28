import { ts } from '@/lib/typography';

export default function MenuRow({ children }: { children?: React.ReactNode }) {
  return (
    <nav aria-label="추천 및 탐색" className="scroll-x-hidden" style={{
      borderBottom: '1px solid var(--hairline)',
      padding: '0 clamp(4px, 3vw, 40px)',
      display: 'flex',
      alignItems: 'center',
      flexWrap: 'nowrap',
    }}>
      <a href="/judge" style={{
        ...ts('nav-link', 'var(--link)'), textDecoration: 'none',
        padding: '16px', whiteSpace: 'nowrap',
      }}>AI 추천</a>
      <a href="/screen" style={{
        ...ts("nav-link", "var(--link)"), textDecoration: "none",
        padding: "16px", whiteSpace: "nowrap",
      }}>스크리너</a>
      {children && <span style={{ borderLeft: '1px solid var(--hairline)', height: 24, margin: '0 16px' }} />}
      {children}
    </nav>
  );
}
