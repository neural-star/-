/** Core projections reuse generated OpenAPI types. Legacy model/operation extensions remain explicit UI contracts. */
import type { components } from "./generated-api";
export type Workspace = "real" | "demo";
export interface News extends Pick<
  components["schemas"]["NewsResponse"],
  | "id"
  | "title"
  | "body"
  | "source"
  | "url"
  | "published_at"
  | "occurred_at"
  | "country"
  | "sector"
  | "category"
  | "symbols"
> {
  article_id?: string | null;
  observed_at?: string | null;
  created_at?: string | null;
  feature_at?: string | null;
  provenance_status?: string | null;
}
export interface Stock {
  symbol: string;
  name: string;
  market: components["schemas"]["StockIn"]["market"];
  country: string;
  currency: string;
  sector: string;
  status: "confirmed" | "unverified" | "unavailable" | "expired";
  benchmark: string;
  price_provider_symbol?: string | null;
  verification_source: string;
  verified_at: string | null;
  verification_expires_at?: string | null;
}
export interface Page<T> {
  items: T[];
  total: number;
  limit?: number;
  offset?: number;
}
export interface SourceStatus {
  provider: string;
  checked_at?: string;
  count?: number;
  new_count?: number;
  valid_count?: number;
  duplicate_count?: number;
  skipped_count?: number;
  reason_counts?: Record<string, number>;
  status?: string;
  freshness?: string;
  latest_published_at?: string | null;
  age_hours?: number | null;
  error_type?: string;
  error?: string;
  message?: string;
}
export interface FactEvidence {
  text: string;
  quote: string | null;
  field: "title" | "body" | null;
  status: "quote_matched" | "unverified";
  start: number | null;
  end: number | null;
}
export interface GroqAnalysis {
  stock_universe_count?: number;
  stock_candidate_count?: number;
  stock_candidates_limited?: boolean;
  source?: string;
  published_at?: string;
  model?: string;
  analyzed_at?: string;
  schema_version?: number;
  result: {
    summary: string;
    facts: string[];
    fact_evidence?: FactEvidence[];
    importance: string;
    economy: string;
    related_stocks: { symbol: string; reason: string; direction: string; horizon: string }[];
    counter_factors: string[];
    uncertainties: string[];
  };
}
export interface IndexMetadata {
  symbol: string;
  name: string;
  market: string;
  currency: string;
  source: string;
  kind: "index" | "etf";
}
export interface PriceObservation {
  close: number;
  session: string;
  available_at: string;
  source: string;
}
export interface MarketIndex extends IndexMetadata {
  latest_price?: PriceObservation | null;
  previous_price?: PriceObservation | null;
  change?: number | null;
  change_percent?: number | null;
  market_status?: string;
}
export interface DailySummary {
  date_jst: string;
  items: News[];
  total: number;
  category_counts: Record<string, number>;
  country_counts: Record<string, number>;
  top_items?: News[];
  ranking_method?: string;
  economy_notes?: {
    news_id: string;
    title: string;
    text: string;
    source: string;
    published_at: string;
  }[];
}
export const CATEGORIES = [
  "金融政策",
  "半導体・AI",
  "企業決算",
  "エネルギー",
  "地政学",
  "M&A",
  "規制・法律",
  "その他",
] as const;

export interface Settings {
  minimum: number;
  category_minimum: number;
  quality: number;
  improvement: number;
  interval_days: number;
}
export interface Watch {
  id: string;
  kind: "news" | "stock";
  target: string;
}
export interface Notification {
  id: string;
  title: string;
  link: string;
  created_at: string;
  read: boolean;
}
export interface Metrics {
  count: number;
  observations?: number;
  mae: number;
  mse: number;
  rmse: number;
  direction_accuracy: number;
  coverage: number | null;
  interval_count?: number;
}
export interface EventSchedule {
  condition: string;
  baseline: string;
  reaction_session: string;
  target_closes: Record<string, string>;
}
export interface Outcome {
  horizon: number;
  raw_return: number | null;
  benchmark_return: number | null;
  abnormal_return: number | null;
  status: string;
}
export interface EventStudy {
  schedule: EventSchedule;
  outcomes: Outcome[];
}
export interface Forecast {
  horizon: number;
  value: number | null;
  lower: number | null;
  upper: number | null;
  status: string;
}
export interface SimilarNews extends News {
  similarity: number;
}
export interface ReferencePeriod {
  horizon: number;
  count: number;
  mean?: number | null;
  median?: number | null;
  p10?: number | null;
  p90?: number | null;
  positive_fraction?: number | null;
  ci_lower?: number | null;
  ci_upper?: number | null;
  status?: string;
  article_count?: number;
  event_count?: number;
  block_count?: number;
  mean_ci?: { lower_bound: number; upper_bound: number } | null;
}
export interface HistoricalReference {
  items: ReferencePeriod[];
  note?: string;
  category?: string;
  market?: string;
  count?: number;
  method?: string;
}
export interface LocalAnalysis {
  symbol: string;
  category: string;
  model_version: string | null;
  reference_count: number;
  reason?: string;
  forecasts: Forecast[];
  explanation: string;
  interval_label?: string;
  schedule: EventSchedule;
  data_range?: string[] | null;
  similar: { method: string; items: SimilarNews[] };
  historical_reference?: HistoricalReference;
}
export interface HistoryResult {
  method: string;
  current: EventStudy;
  items: (SimilarNews & { event: EventStudy })[];
}
export interface PredictionComparison extends Forecast, Outcome {
  error: number | null;
  direction_match: boolean | null;
  in_interval: boolean | null;
}
export interface Prediction extends LocalAnalysis {
  id: string;
  news: News;
  stock: Stock;
  created_at: string;
  comparison: PredictionComparison[];
}
export interface PredictionReport {
  items: Prediction[];
  metrics: Metrics | null;
  unit: string;
}
export interface TimelinePeriod extends ReferencePeriod {
  median: number | null;
  std: number | null;
  article_count?: number;
  event_count?: number;
  block_count?: number;
  confidence_interval?: [number, number] | null;
}
export interface TimelineResult {
  items: TimelinePeriod[];
  note: string;
  cluster_rule?: string;
}
export interface NewsDetail extends News {
  classification?: {
    symbol_evidence?: { symbol: string; reason: string }[];
  };
  revisions: News[];
  related: string[];
  groq: GroqAnalysis | null;
  groq_error: { message: string; code?: string; at?: string } | null;
}
export interface StockDetail extends Stock {
  prices: (PriceObservation & { adjusted: boolean })[];
  news: News[];
}
export interface WorkspaceState extends Pick<
  components["schemas"]["DashboardResponse"],
  | "news_count"
  | "news_counts_by_category"
  | "learning_counts_by_category"
  | "learning_count"
  | "model_count"
  | "learning_counts_by_symbol"
  | "price_count"
  | "asof"
  | "active"
> {
  mode: Workspace;
  news: News[];
  news_count: number;
  stocks: Stock[];
  watch: Watch[];
  watched_news: News[];
  news_counts_by_category: Record<string, number>;
  learning_counts_by_category: Record<string, number>;
  learning_counts_by_symbol: Record<string, number>;
  learning_count: number;
  model_count: number;
  summary: DailySummary;
  source_status: SourceStatus[];
  notifications: Notification[];
  settings: Settings;
  active: Record<string, string | null>;
  price_count: number;
  asof: string;
  providers: { groq: boolean; prices: boolean; semantic_configured: boolean; feeds: string[] };
}
