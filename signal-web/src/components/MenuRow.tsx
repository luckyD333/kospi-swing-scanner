import { ts } from '@/lib/typography';

const LINKS = [
  { href: '/', label: '홈' },
  { href: '/judge', label: 'AI 추천' },
  { href: '/candidates', label: '신호 대기' },
  { href: '/market', label: '시황' },
  { href: '/screen', label: '스크리너' },
  { href: '/performance', label: '성과' },
];

export default function MenuRow({ current, children }: { current?: string; children?: React.ReactNode }) {
  return (
    <div className="menu-bar">
      <nav aria-label="추천 및 탐색" className="scroll-x-hidden">
        {LINKS.map(({ href, label }) => (
          <a key={href} href={href} aria-current={current === href ? 'page' : undefined} style={{
            ...ts('nav-link', current === href ? 'var(--ink)' : 'var(--link)'), textDecoration: 'none',
            padding: '16px', whiteSpace: 'nowrap',
            borderBottom: `1px solid ${current === href ? 'var(--ink)' : 'transparent'}`,
          }}>{label}</a>
        ))}
      </nav>
      {children}
    </div>
  );
}
