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
