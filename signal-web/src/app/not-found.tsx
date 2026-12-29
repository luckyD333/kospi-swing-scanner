import { ts } from '@/lib/typography';

export default function NotFound() {
  return (
    <main style={{ padding: '20vh 16px', textAlign: 'center' }}>
      <h1 style={ts('display-md')}>페이지를 찾을 수 없습니다</h1>
      <a href="/" style={{ ...ts('body-sm', 'var(--link)'), display: 'inline-block', marginTop: 16 }}>첫 화면으로</a>
    </main>
  );
}
