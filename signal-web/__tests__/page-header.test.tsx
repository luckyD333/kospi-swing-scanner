import { renderToStaticMarkup } from 'react-dom/server';
import { expect, it } from 'vitest';
import PageHeader from '@/components/PageHeader';

it('화면 제목, 갱신 정보, 동작을 순서대로 표시하고 없는 항목은 만들지 않는다', () => {
  const html = renderToStaticMarkup(<PageHeader title="후보" meta="생성 15:56" action={<a href="/screen">조건으로 찾기</a>} />);
  expect(html.match(/<h1/g)).toHaveLength(1);
  expect(html).toMatch(/후보<\/h1>.*생성 15:56.*조건으로 찾기/);
  expect(renderToStaticMarkup(<PageHeader title="후보" />)).not.toMatch(/<p|<a/);
});
