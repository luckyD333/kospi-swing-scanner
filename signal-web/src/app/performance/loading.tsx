import page from '@/components/Page.module.css';
import styles from './performance.module.css';

export default function Loading() {
  return <main className={`${page.page} ${styles.main}`} role="status">매매 성과를 불러오는 중입니다…</main>;
}
