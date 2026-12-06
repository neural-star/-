import type { Dispatch, SetStateAction, ReactNode } from "react";
import type {
  WorkspaceState,
  News,
  Stock,
  NewsDetail,
  LocalAnalysis,
  HistoryResult,
  PredictionReport,
  TimelineResult,
  StockDetail,
} from "./contracts";
import type { Run } from "./components";

export interface ScreenContext {
  state: WorkspaceState;
  run: Run;
  refresh: () => Promise<WorkspaceState>;
  news: News[];
  stocks: Stock[];
  confirmed: Stock[];
  query: string;
  setQuery: Dispatch<SetStateAction<string>>;
  detail: NewsDetail | null;
  setDetail: Dispatch<SetStateAction<NewsDetail | null>>;
  newsId: string;
  setNewsId: Dispatch<SetStateAction<string>>;
  symbol: string;
  setSymbol: Dispatch<SetStateAction<string>>;
  analysis: LocalAnalysis | null;
  setAnalysis: Dispatch<SetStateAction<LocalAnalysis | null>>;
  history: HistoryResult | null;
  setHistory: Dispatch<SetStateAction<HistoryResult | null>>;
  compare: PredictionReport | null;
  setCompare: Dispatch<SetStateAction<PredictionReport | null>>;
  timeline: TimelineResult | null;
  setTimeline: Dispatch<SetStateAction<TimelineResult | null>>;
  stock: StockDetail | null;
  setStock: Dispatch<SetStateAction<StockDetail | null>>;
  category: string;
  setCategory: Dispatch<SetStateAction<string>>;
  reaction: string;
  setReaction: Dispatch<SetStateAction<string>>;
  setMessage: Dispatch<SetStateAction<string>>;
  card: (news: News) => ReactNode;
  choose: () => ReactNode;
  forecastTable: (analysis: LocalAnalysis) => ReactNode;
  today: string;
  todayNews: News[];
  watchedNews: News[];
  categoryCount: (category: string) => number;
  watch: (kind: string, target: string) => Promise<void>;
  watched: (kind: string, id: string) => boolean;
}
