import MenuRow from '@/components/MenuRow';
import fetchMarketNav from '@/components/MarketNav';
import { fetchMuseMarket } from '@/lib/api';
import { formatKST } from '@/lib/judge';
import { ts } from '@/lib/typography';
import type { MarketSummary } from '@/types/muse-market';
import Markdown from './Markdown';
import styles from './market.module.css';

const kinds = { premarket: '장전', intraday: '장중', close: '마감' };

function Metadata({ item }: { item: MarketSummary }) {
  return (
    <div className={styles.meta} style={ts('caption', 'var(--muted)')}>
      <span>{kinds[item.kind]}</span><span>{item.source}</span>
      <time dateTime={item.generated_at}>{formatKST(item.generated_at)}</time>
    </div>
  );
}

function History({ history, current }: { history: MarketSummary[]; current?: string }) {
  const groups = new Map<string, MarketSummary[]>();
  for (const item of history) {
    // API의 generated_at은 항상 +09:00이다.
    const day = item.generated_at.slice(0, 10);
    if (!groups.has(day)) groups.set(day, []);
    groups.get(day)!.push(item);
  }
  return (
    <aside>
      <h2 style={ts('title-md')}>브리핑 이력</h2>
      {Array.from(groups, ([day, items]) => (
        <section key={day}>
          <h3 style={ts('button')}>{day}</h3>
          {items.map(item => (
            <a key={item.id} href={item === history[0] ? '/market' : '/market?id=' + encodeURIComponent(item.id)}
              aria-current={item.id === current ? 'page' : undefined}>
              <Metadata item={item} />
              {item.title}
            </a>
          ))}
        </section>
      ))}
    </aside>
  );
}

type Props = { searchParams: Promise<{ id?: string }> };

export default async function MarketPage({ searchParams }: Props) {
  const { id } = await searchParams;
  const [data, nav] = await Promise.all([
    fetchMuseMarket(id).catch(() => null),
    fetchMarketNav(),
  ]);
  const item = id ? data?.selected : data?.latest;
  return (
    <>
      {nav}
      <MenuRow current="/market" />
      <main className={styles.market} style={ts('body-md')}>
        <h1 style={ts('display-md')}>시황·뉴스</h1>
        {!data ? <p role="alert">시황을 불러오지 못했습니다. <a href={id ? "/market?id=" + encodeURIComponent(id) : "/market"}>다시 시도</a></p>
          : data.status === 'empty' ? <p>등록된 시황이 없습니다.</p>
          : (
            <div className={styles.layout}>
              {item ? (
                <article>
                  <Metadata item={item} />
                  <h2>{item.title}</h2>
                  {!!item.duplicate_news?.length && (
                    <p style={ts('caption', 'var(--quality-warn)')}>중복 뉴스 {item.duplicate_news.length}건</p>
                  )}
                  <div className={styles.body}><Markdown source={item.body_markdown} /></div>
                </article>
              ) : <p role="alert">선택한 브리핑을 찾을 수 없습니다. <a href="/market">최신 시황 보기</a></p>}
              <History history={data.history} current={item?.id} />
            </div>
          )}
      </main>
    </>
  );
}
