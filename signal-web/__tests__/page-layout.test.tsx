import { readFileSync } from 'node:fs';
import { expect, it } from 'vitest';

const css = readFileSync('src/app/globals.css', 'utf8');

function luminance(token: string) {
  const hex = css.match(new RegExp('--' + token + ':\\s*#([a-f0-9]{6})', 'i'))![1];
  const [r, g, b] = hex.match(/../g)!.map(pair => {
    const c = parseInt(pair, 16) / 255;
    return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

it('라벨 글자색은 배경과 4.5 대 1 이상 대비된다', () => {
  expect((luminance('muted-soft') + 0.05) / (luminance('canvas') + 0.05)).toBeGreaterThanOrEqual(4.5);
});
