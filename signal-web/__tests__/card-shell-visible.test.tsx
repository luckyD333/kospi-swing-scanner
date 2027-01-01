// @vitest-environment jsdom
import { renderToStaticMarkup } from 'react-dom/server';
import { expect, it } from 'vitest';
import CardShell from '@/components/CardShell';

it('카드는 JS 효과 없이도 서버 렌더링에서 보인다', () => {
  const html = renderToStaticMarkup(
    <CardShell name="제주항공" ticker="089590" priceDisplay="9,750" changeDisplay="+2.74%"
      direction="up" badges={[]} index={3}>
      <p>AI 매매 신뢰도 46%</p>
    </CardShell>,
  );
  expect(html).toContain('제주항공');
  expect(html).toContain('class="ticker-card" style="opacity:1');
  expect(html).not.toContain('class="ticker-card" style="opacity:0');
});
