export type ExternalInformationKind =
  | 'trade_plan' | 'price' | 'recommendation' | 'news' | 'market_commentary';

export interface ExternalInformation {
  service_id: string;
  source: string | null;
  external_id: string;
  version: number;
  ticker: string | null;
  kind: ExternalInformationKind;
  as_of: string;
  expires_at: string | null;
  received_at: string;
  payload: Record<string, unknown>;
}

export interface CatalogItem {
  ticker: string;
  source: string;
  sources: string[];
}

export interface CatalogResponse {
  generated_at: string | null;
  total: number;
  filtered: number;
  sort: string;
  available_sources: string[];
  available_assets: string[];
  available_sorts: string[];
  passed_available: boolean;
  hidden_count: number;
  counted_signals: number;
  items: CatalogItem[];
}

export interface CandidatesResponse {
  status: string;
  generated_at: string | null;
  total: number;
  filtered: number;
  stages: Record<string, Array<{ stock: { code: string } }>>;
}
