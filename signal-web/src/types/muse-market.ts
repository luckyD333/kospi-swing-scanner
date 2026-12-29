export interface MarketSummary {
  id: string;
  generated_at: string;
  received_at: string;
  kind: 'premarket' | 'intraday' | 'close';
  source: string;
  title: string;
}

type News = { title: string; url: string };

export interface Briefing extends MarketSummary {
  body_markdown: string;
  news_items: News[];
  duplicate_news: News[];
}

export interface MuseMarketResponse {
  status: 'ok' | 'empty';
  latest: Briefing | null;
  briefings?: Briefing[];
  selected?: Briefing | null;
  history: MarketSummary[];
}
