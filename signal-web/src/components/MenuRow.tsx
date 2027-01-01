import { ts } from '@/lib/typography';

const LINKS = [
  { href: '/market', label: '시황' },
  { href: '/judge', label: 'AI 분석' },
  { href: '/screen', label: '기술 분석' },
  { href: '/candidates', label: '신호 대기' },
  { href: '/performance', label: '성과' },
];

export default function MenuRow({ current }: { current?: string }) {
  return (
    <div className="menu-bar">
      <nav aria-label="추천 및 탐색" className="scroll-x-hidden">
        {LINKS.map(({ href, label }) => (
          <a key={href} href={href} aria-current={current === href ? 'page' : undefined} style={{
            ...ts('nav-link', current === href ? 'var(--ink)' : 'var(--link)'), textDecoration: 'none',
            whiteSpace: 'nowrap',
            borderBottom: `1px solid ${current === href ? 'var(--ink)' : 'transparent'}`,
          }}>{label}</a>
        ))}
      </nav>
    </div>
  );
}
