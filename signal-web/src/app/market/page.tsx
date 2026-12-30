import { Fragment } from 'react';
import MenuRow from '@/components/MenuRow';
import fetchMarketNav from '@/components/MarketNav';
import PageHeader from '@/components/PageHeader';
import page from '@/components/Page.module.css';
import { fetchMuseMarket } from '@/lib/api';
import { formatKST } from '@/lib/judge';
import type { Briefing } from '@/types/muse-market';
import Markdown, { coloredText } from './Markdown';
import Refresh from './Refresh';
import { groupEvents, merge } from './briefing';
import styles from './market.module.css';

const kinds = { premarket: '장전', intraday: '장중', close: '마감' };
const NEWS_SHOWN = 10;

function Stamp({ item }: { item: Briefing }) {
  return <time dateTime={item.generated_at}>{item.generated_at.slice(11, 16)} {kinds[item.kind]}</time>;
}

function Analysis({ rows }: { rows: ReturnType<typeof merge>['analysis'] }) {
  return rows.map(({ item, body }) => <article key={item.id}>
    <Stamp item={item} />
    <div className={styles.body}><Markdown source={body} /></div>
  </article>);
}

function News({ rows }: { rows: ReturnType<typeof merge>['news'] }) {
  return <ul className={styles.news}>
    {rows.map(({ time, title, href, summary }) => (
      <li key={title}>
        <time dateTime={time}>{time.slice(11, 16)}</time>
        <div>
          {href && <span className={styles.source}>{new URL(href).hostname.replace(/^www\./, '')}</span>}
          {href ? <a href={href} target="_blank" rel="noopener noreferrer">{coloredText(title)}</a> : coloredText(title)}
          {summary && <Markdown source={summary} />}
        </div>
      </li>
    ))}
  </ul>;
}

function Daily({ items }: { items: Briefing[] }) {
  const { analysis, news, events, other } = merge(items);
  const older = analysis.filter(row => !row.open);
  return <>
    <div className={events.length ? styles.columns : undefined}>
      {!!analysis.length && <section className={page.section}>
        <h2>시장 해석</h2>
        <Analysis rows={analysis.filter(row => row.open)} />
        {!!older.length && <details>
          <summary>이전 해석 {older.length}건</summary>
          <Analysis rows={older} />
        </details>}
      </section>}
      {!!news.length && <section className={page.section}>
        <h2>주요 뉴스 <small>{news.length}</small></h2>
        <News rows={news.slice(0, NEWS_SHOWN)} />
        {news.length > NEWS_SHOWN && <details>
          <summary>나머지 뉴스 {news.length - NEWS_SHOWN}건</summary>
          <News rows={news.slice(NEWS_SHOWN)} />
        </details>}
      </section>}
      {!!events.length && <section className={page.section + ' ' + styles.events}>
        <h2>다가오는 일정</h2>
        {groupEvents(events).map(({ label, tone, items }) => <Fragment key={label}>
          <h3 aria-current={tone === 'today' ? 'date' : undefined}>{label}{tone === 'today' && ' (오늘)'}</h3>
          <ul>{items.map((text, i) => <li key={i}><Markdown source={text} /></li>)}</ul>
        </Fragment>)}
      </section>}
    </div>
    {!!other.length && <section className={page.section}>
      <h2>기타</h2>
      {other.map(({ item, body }) => <article key={item.id}><Markdown source={body} /></article>)}
    </section>}
    <section className={page.section}>
      <details>
        <summary>브리핑 원문 {items.length}건</summary>
        {items.map(item => <details key={item.id}>
          <summary><Stamp item={item} /> · {item.title}</summary>
          <a href={'/market?id=' + encodeURIComponent(item.id)}>원문 따로 보기 ↗</a>
          <pre>{item.body_markdown}</pre>
        </details>)}
      </details>
    </section>
  </>;
}

type Props = { searchParams: Promise<{ id?: string; date?: string }> };

export default async function MarketPage({ searchParams }: Props) {
  const { id, date } = await searchParams;
  const [data, nav] = await Promise.all([
    fetchMuseMarket(id, undefined, date || 'latest').catch(() => null),
    fetchMarketNav(),
  ]);
  const day = date || data?.latest?.generated_at.slice(0, 10);
  const days = new Set(data?.history.map(row => row.generated_at.slice(0, 10)));
  const selected = data?.selected;
  const items = data?.briefings ?? (data?.latest && !date ? [data.latest] : []);
  const daily = data && !id && data.status !== 'empty';
  return <>
    {nav}
    <MenuRow current="/market" />
    <Refresh />
    <main className={page.page + ' ' + styles.market}>
      <PageHeader title="시황·뉴스"
        meta={daily && items.length ? `브리핑 ${items.length}건 · ${formatKST(items[0].generated_at)} 생성` : undefined}>
        {daily && days.size > 1 && <nav aria-label="시황 날짜" className={styles.dates}>
          <a className={page.button} href="/market" aria-current={!date ? 'page' : undefined}>최신</a>
          {Array.from(days, d => <a key={d} className={page.button} href={'/market?date=' + d}
            aria-current={d === day ? 'date' : undefined}>{d}</a>)}
        </nav>}
      </PageHeader>
      {!data ? <p role="alert">시황을 불러오지 못했습니다. <a href="">다시 시도</a></p>
        : id ? selected ? <article className={page.section}>
          <a href={'/market?date=' + selected.generated_at.slice(0, 10)}>{selected.generated_at.slice(0, 10)} 시황 보기</a>
          <h2><Stamp item={selected} /> · {selected.title} · 원문</h2>
          <Markdown source={selected.body_markdown} />
        </article> : <p role="alert">선택한 브리핑을 찾을 수 없습니다. 오늘 시황만 보관합니다. <a href="/market">최신 시황 보기</a></p>
        : data.status === 'empty' ? <p>등록된 시황이 없습니다.</p>
        : items.length ? <Daily key={day} items={items} /> : <p>이 날짜에 등록된 시황이 없습니다.</p>}
    </main>
  </>;
}
