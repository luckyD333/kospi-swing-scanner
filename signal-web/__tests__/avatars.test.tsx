// @vitest-environment jsdom
import { expect, it } from 'vitest';
import { createRoot } from 'react-dom/client';
import { flushSync } from 'react-dom';
import { isMasterSpeaker, speakerAvatar } from '@/lib/avatars';
import SpeakerAvatar from '@/components/SpeakerAvatar';

it('이름과 분야의 표기 차이를 처리한다', () => {
  expect(speakerAvatar('워렌 버핏')).toBe('/avatars/buffett.jpg');
  expect(speakerAvatar('니콜라스 다비스')).toBe('/avatars/darvas.jpg');
  expect(speakerAvatar('니콜라스다바스')).toBe('/avatars/darvas.jpg');
  expect(speakerAvatar('퀀트 · 기술적 분석')).toBe('/avatars/quant.svg');
  expect(speakerAvatar('내 계좌 비중 점검')).toBe(speakerAvatar('비중 점검'));
});

it('로드 실패 및 미등록 화자는 이니셜을 표시한다', () => {
  const el = document.createElement('div');
  const root = createRoot(el);
  flushSync(() => root.render(<SpeakerAvatar name="찰리 멍거" />));
  flushSync(() => el.querySelector('img')!.dispatchEvent(new Event('error')));
  expect(el.textContent).toBe('찰');
  flushSync(() => root.render(<SpeakerAvatar name="새 화자" />));
  expect(el.textContent).toBe('새');
  root.unmount();
});

it('목록에서는 24px 로 줄이고 분야 아이콘의 색을 뺀다', () => {
  const el = document.createElement('div');
  const root = createRoot(el);
  flushSync(() => root.render(<SpeakerAvatar name="트레이더" size={24} />));
  const img = el.querySelector('img')!;
  expect([img.width, img.height]).toEqual([24, 24]);
  expect(img.style.filter).toBe('grayscale(1)');
  root.unmount();
});

it('추가 거장을 인식하고 원형 아바타를 48px로 표시한다', () => {
  expect(isMasterSpeaker('폴 튜더 존스')).toBe(true);
  expect(isMasterSpeaker('린다 라쉬케')).toBe(true);
  expect(speakerAvatar('린다 라쉬케')).toBeDefined();
  const el = document.createElement('div');
  const root = createRoot(el);
  flushSync(() => root.render(<SpeakerAvatar name="폴 튜더 존스" />));
  const img = el.querySelector('img')!;
  expect(img.getAttribute('src')).toBe('/avatars/jones.jpg');
  expect([img.width, img.height]).toEqual([48, 48]);
  expect(img.parentElement!.style.borderRadius).toBe('50%');
  root.unmount();
});
