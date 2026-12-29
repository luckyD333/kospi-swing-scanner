// 여는 펜스 이상의 길이로 닫아야 내부의 짧은 펜스도 원문으로 남는다.
export function closingFence(line: string) {
  const marker = line.trim().match(/^`{3,}/)?.[0];
  if (marker) return new RegExp('^\\s*`{' + marker.length + ',}\\s*$');
}
