import MenuRow from '@/components/MenuRow';
import fetchMarketNav from '@/components/MarketNav';
import { fetchInformation, fetchMuseMarket } from '@/lib/api';
import ExternalInformation from '@/components/ExternalInformation';
import { ts } from '@/lib/typography';
import type { Briefing } from '@/types/muse-market';
import Markdown, { coloredText } from './Markdown';
import Refresh from './Refresh';
import { merge } from './briefing';
import styles from './market.module.css';

const kinds = { premarket: '장전', intraday: '장중', close: '마감' };

function Stamp({ item }: { item: Briefing }) {
  return <time dateTime={item.generated_at}>{item.generated_at.slice(11, 16)} · {kinds[item.kind]}</time>;
}

function Daily({ items }: { items: Briefing[] }) {
  const { analysis, news, events, other } = merge(items);
  return <>
    <div className={styles.meta}>브리핑 {items.length}건 · {items[0].generated_at.slice(11, 16)} KST 생성 · 2분마다 조회</div>
    {!!analysis.length && <section>
      <h2 className={styles.analysis}>시장 해석</h2>
      {analysis.map(({ item, body, open }) => (
        <details key={item.id} open={open}>
          <summary><Stamp item={item} />{!open && ' · 이전 해석'}</summary>
          <Markdown source={body} />
        </details>
      ))}
    </section>}
    <div className={styles.columns}>
      {!!news.length && <section>
        <h2 className={styles.headlines}>주요 뉴스 <small>{news.length}</small></h2>
        <ul className={styles.news}>
          {news.map(({ time, title, href, summary, kind }) => (
            <li key={title}>
              <div className={styles.meta}><time dateTime={time}>{time.slice(11, 16)}</time>
                {href && <> <span className={styles.source}>{new URL(href).hostname.replace(/^www\./, '')}</span></>}
                {' '}<span className={styles[kind]}>{kinds[kind]}</span></div>
              {href ? <a href={href} target="_blank" rel="noopener noreferrer">{coloredText(title)} ↗</a> : coloredText(title)}
              {summary && <Markdown source={summary} />}
            </li>
          ))}
        </ul>
      </section>}
      {!!events.length && <section>
        <h2 className={styles.calendar}>다가오는 일정 <small>{events.length}</small></h2>
        <ol className={styles.events}>
          {events.map(({ text, highlight }, i) => <li key={i}><Markdown source={text} highlight={highlight} /></li>)}
        </ol>
      </section>}
    </div>
    {!!other.length && <section>
      <h2 className={styles.other}>기타</h2>
      {other.map(({ item, body }) => <article key={item.id}><Markdown source={body} /></article>)}
    </section>}
    <section>
      <h2>브리핑 원문</h2>
      {items.map(item => <details key={item.id}>
        <summary><Stamp item={item} /> · {item.title}</summary>
        <a href={'/market?id=' + encodeURIComponent(item.id)}>원문 따로 보기 ↗</a>
        <pre>{item.body_markdown}</pre>
      </details>)}
    </section>
  </>;
}

type Props = { searchParams: Promise<{ id?: string; date?: string }> };

export default async function MarketPage({ searchParams }: Props) {
  const { id, date } = await searchParams;
  const [data, nav, external] = await Promise.all([
    fetchMuseMarket(id, undefined, date || 'latest').catch(() => null),
    fetchMarketNav(),
    id ? Promise.resolve([]) : fetchInformation({ kind: 'market_commentary' }),
  ]);
  const day = date || data?.latest?.generated_at.slice(0, 10);
  const days = new Set(data?.history.map(row => row.generated_at.slice(0, 10)));
  const selected = data?.selected;
  const items = data?.briefings ?? (data?.latest && !date ? [data.latest] : []);
  // 기존 시황과 같은 제목·본문이면 중복 표시하지 않는다.
  const externalItems = external.filter(item => !items.some(briefing =>
    briefing.title === item.payload.title || briefing.body_markdown === item.payload.body));
  return <>
    {nav}
    <MenuRow current="/market" />
    <Refresh />
    <main className={styles.market} style={ts('body-md')}>
      <h1 style={ts('display-md')}>시황·뉴스</h1>
      {!data ? <p role="alert">시황을 불러오지 못했습니다. <a href="">다시 시도</a></p>
        : id ? selected ? <article>
          <a href={'/market?date=' + selected.generated_at.slice(0, 10)}>{selected.generated_at.slice(0, 10)} 시황 보기</a>
          <h2><Stamp item={selected} /> · {selected.title} · 원문</h2>
          <Markdown source={selected.body_markdown} />
        </article> : <p role="alert">선택한 브리핑을 찾을 수 없습니다. 오늘 시황만 보관합니다. <a href="/market">최신 시황 보기</a></p>
        : data.status === 'empty' && !externalItems.length ? <p>등록된 시황이 없습니다.</p>
        : <>
          <nav aria-label="시황 날짜">
            <a href="/market" aria-current={!date ? 'page' : undefined}>최신</a>
            {Array.from(days, d => <a key={d} href={'/market?date=' + d}
              aria-current={d === day ? 'date' : undefined}>{d}</a>)}
          </nav>
          {items.length ? <Daily key={day} items={items} /> : <p>이 날짜에 등록된 시황이 없습니다.</p>}
        </>}
      {!id && <ExternalInformation items={externalItems} />}
    </main>
  </>;
}
