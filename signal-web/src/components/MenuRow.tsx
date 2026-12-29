import { ts } from '@/lib/typography';

const LINKS = [
  { href: '/', label: '홈' },
  { href: '/judge', label: 'AI 추천' },
  { href: '/candidates', label: '후보' },
  { href: '/market', label: '시황' },
  { href: '/screen', label: '스크리너' },
  { href: '/performance', label: '성과' },
];

export default function MenuRow({ current, children }: { current?: string; children?: React.ReactNode }) {
  return (
    <nav aria-label="추천 및 탐색" className="scroll-x-hidden" style={{
      borderBottom: '1px solid var(--hairline)',
      padding: '0 clamp(4px, 3vw, 40px)',
      display: 'flex',
      alignItems: 'center',
      flexWrap: 'nowrap',
    }}>
      {LINKS.map(({ href, label }) => (
        <a key={href} href={href} aria-current={current === href ? 'page' : undefined} style={{
          ...ts('nav-link', current === href ? 'var(--ink)' : 'var(--link)'), textDecoration: 'none',
          padding: '16px', whiteSpace: 'nowrap',
          borderBottom: `1px solid ${current === href ? 'var(--ink)' : 'transparent'}`,
        }}>{label}</a>
      ))}
      {children && <span style={{ borderLeft: '1px solid var(--hairline)', height: 24, margin: '0 16px', flexShrink: 0 }} />}
      {children}
    </nav>
  );
}
