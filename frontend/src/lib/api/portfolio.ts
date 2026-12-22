import { openapiClient } from "../openapiClient";
import { pageResult, type DefaultedExcept, type PageResult, type Replace, type Schema, type WithDefaults } from "./types";

export type V2PortfolioBookSummary = DefaultedExcept<"V2PortfolioBookSummary", "accounts_count" | "sessions_count">;

export type V2PortfolioBooksResponse = Replace<WithDefaults<
  "V2PortfolioBooksResponse",
  "cross_book_aggregation_forbidden" | "live_execution_locked_off"
>, {
  books: Record<string, V2PortfolioBookSummary>;
}>;

export type V2PortfolioBookDetailResponse = Replace<WithDefaults<"V2PortfolioBookDetailResponse">, {
  accounts: Schema<"V2PortfolioAccountMeta">[];
  positions: WithDefaults<"V2PortfolioPositionItem", "weight">[];
  concentration_warnings: Schema<"V2ConcentrationWarning">[];
}>;

export type V2ManualCsvImportResponse = Replace<WithDefaults<"V2ManualCsvImportResponse">, {
  errors: Schema<"V2CsvImportRowError">[];
}>;

export type AllocatePortfolioRequest = {
  method?: "equal_weight" | "inverse_vol" | "risk_parity" | "hrp" | "min_variance" | "cvar_min" | string;
  symbols?: string[];
  returns?: Record<string, number[]> | number[][];
  current_weights?: Record<string, number>;
  min_weight?: number;
  max_weight?: number;
  target_vol?: number | null;
  max_turnover?: number | null;
  notional?: number;
  cost_multiplier?: number;
  prices?: Record<string, number>;
  cvar_beta?: number;
};

export type V2PortfolioAllocateResponse = DefaultedExcept<
  "V2PortfolioAllocateResponse",
  "total_allocation" | "expected_annual_vol" | "expected_cvar_95" | "one_way_turnover"
  | "gross_turnover" | "buy_turnover" | "sell_turnover" | "infeasibility_reason"
>;

export type V2TradeJournalNote = WithDefaults<"V2TradeJournalNote", "tags">;

export type V2TradeJournalEntry = Replace<WithDefaults<
  "V2TradeJournalEntry",
  "filled_avg_price" | "fee" | "currency"
>, {
  post_trade_note?: V2TradeJournalNote | null;
}>;

export type V2PortfolioJournalResponse = Replace<WithDefaults<"V2PortfolioJournalResponse">, {
  entries: V2TradeJournalEntry[];
}>;

export type UpdateJournalNoteRequest = {
  reason_note?: string | null;
  deviation_note?: string | null;
  next_rule_to_test?: string | null;
  tags?: string[];
};

export type V2TradeJournalNoteUpdateResponse = Replace<WithDefaults<
  "V2TradeJournalNoteUpdateResponse",
  "live_execution_locked_off"
>, {
  post_trade_note?: V2TradeJournalNote | null;
}>;

export function fetchPortfolioBooks(signal?: AbortSignal): PageResult<V2PortfolioBooksResponse> {
  return pageResult(openapiClient.GET("/api/v2/portfolio/books", { signal }));
}

export function fetchPortfolioBookDetail(
  bookType: string,
  signal?: AbortSignal,
): PageResult<V2PortfolioBookDetailResponse> {
  return pageResult(openapiClient.GET("/api/v2/portfolio/books/{book_type}", {
    path: { book_type: bookType },
    signal,
  }));
}

export function importManualCsv(
  csvText: string,
  options?: { currency?: string; account_name?: string; initial_cash?: number },
): PageResult<V2ManualCsvImportResponse> {
  return pageResult(openapiClient.POST("/api/v2/portfolio/books/manual/import-csv", {
    body: { csv_text: csvText, ...options },
  }));
}

export function allocatePortfolio(body: AllocatePortfolioRequest): PageResult<V2PortfolioAllocateResponse> {
  return pageResult(openapiClient.POST("/api/v2/portfolio/allocate", { body }));
}

export function fetchPortfolioJournal(
  params?: { book_type?: string; symbol?: string; limit?: number },
  signal?: AbortSignal,
): PageResult<V2PortfolioJournalResponse> {
  return pageResult(openapiClient.GET("/api/v2/portfolio/journal", {
    query: { book_type: params?.book_type, symbol: params?.symbol, limit: params?.limit ?? 100 },
    signal,
  }));
}

export function updateJournalNote(
  id: number | string,
  note: UpdateJournalNoteRequest | string,
): PageResult<V2TradeJournalNoteUpdateResponse> {
  return pageResult(openapiClient.PATCH("/api/v2/portfolio/journal/{entry_id}/note", {
    // The page also accepts string IDs. Keep their original text in the URL.
    path: { entry_id: id as number },
    body: typeof note === "string" ? { reason_note: note } : note,
  }));
}
