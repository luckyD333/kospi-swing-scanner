import { renderToStaticMarkup } from 'react-dom/server';
import { expect, it } from 'vitest';
import PriceRange from '@/components/PriceRange';

const render = (price: number | null, entry: number | null, stop: number | null, target: number | null) =>
  renderToStaticMarkup(<PriceRange price={price} entry={entry} stop={stop} target={target} />);

it('손절가와 목표가 사이에서 진입가와 현재가의 위치를 표시한다', () => {
  const html = render(9750, 9450, 9130, 11650);
  expect(html).toContain('aria-label="손절 9,130원, 진입 9,450원, 현재 9,750원, 목표 11,650원"');
  expect(html).toContain('left:12.70%');
  expect(html).toContain('left:24.60%');
  expect(html).toContain('진입가보다 +3.17%');
});

it.each([
  [53300, 48050, 45800, 53200, '목표가 도달'],
  [9000, 9450, 9130, 11650, '손절가 이하'],
  [9300, 9450, 9130, 11650, '진입가 아래'],
])('현재가 %s의 상태를 알린다', (price, entry, stop, target, text) => {
  expect(render(price, entry, stop, target)).toContain(text);
});

it('가격이 하나라도 없으면 막대 없이 있는 가격만 표시한다', () => {
  const html = render(9750, null, 9130, 11650);
  expect(html).not.toContain('role="img"');
  expect(html).toContain('9,130원');
  expect(html).toContain('—');
});
