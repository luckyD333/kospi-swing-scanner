import { expect, it, vi } from 'vitest';
import { fetchJudgeScreen } from '@/lib/api';

it('매번 ETag를 재검증하고 304일 때만 이전 데이터를 사용한다', async () => {
  const mock = vi.fn()
    .mockResolvedValueOnce(Response.json({ stocks: [1] }, { headers: { ETag: '"a"' } }))
    .mockResolvedValueOnce(new Response(null, { status: 304 }))
    .mockResolvedValueOnce(Response.json({ stocks: [2] }))
    .mockResolvedValueOnce(new Response(null, { status: 503 }));
  vi.stubGlobal('fetch', mock);
  try {
    const first = await fetchJudgeScreen();
    expect(await fetchJudgeScreen()).toBe(first);
    expect(mock.mock.calls[1][1]).toMatchObject({ cache: 'no-store', headers: { 'If-None-Match': '"a"' } });
    expect((await fetchJudgeScreen()).stocks).toEqual([2]);
    await expect(fetchJudgeScreen()).rejects.toThrow('503');
  } finally {
    vi.unstubAllGlobals();
  }
});
