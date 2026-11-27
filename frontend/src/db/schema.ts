import {
  boolean,
  doublePrecision,
  index,
  integer,
  jsonb,
  pgSchema,
  serial,
  text,
  timestamp,
  uniqueIndex,
} from "drizzle-orm/pg-core";

export const webSchema = pgSchema("quantpilot_web");

/* -------------------------------------------------------------------------- */
/* Better Auth Core + Admin Tables                                            */
/* -------------------------------------------------------------------------- */

export const user = webSchema.table("user", {
  id: text("id").primaryKey(),
  name: text("name").notNull(),
  email: text("email").notNull().unique(),
  emailVerified: boolean("email_verified").notNull().default(false),
  image: text("image"),
  role: text("role").notNull().default("user"),
  banned: boolean("banned").default(false),
  banReason: text("ban_reason"),
  banExpires: timestamp("ban_expires", { withTimezone: true }),
  createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
  updatedAt: timestamp("updated_at", { withTimezone: true }).notNull().defaultNow(),
});

export const session = webSchema.table(
  "session",
  {
    id: text("id").primaryKey(),
    expiresAt: timestamp("expires_at", { withTimezone: true }).notNull(),
    token: text("token").notNull().unique(),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
    updatedAt: timestamp("updated_at", { withTimezone: true }).notNull().defaultNow(),
    ipAddress: text("ip_address"),
    userAgent: text("user_agent"),
    userId: text("user_id")
      .notNull()
      .references(() => user.id, { onDelete: "cascade" }),
    impersonatedBy: text("impersonated_by"),
  },
  (table) => [index("session_user_id_idx").on(table.userId)],
);

export const account = webSchema.table(
  "account",
  {
    id: text("id").primaryKey(),
    accountId: text("account_id").notNull(),
    providerId: text("provider_id").notNull(),
    userId: text("user_id")
      .notNull()
      .references(() => user.id, { onDelete: "cascade" }),
    accessToken: text("access_token"),
    refreshToken: text("refresh_token"),
    idToken: text("id_token"),
    accessTokenExpiresAt: timestamp("access_token_expires_at", { withTimezone: true }),
    refreshTokenExpiresAt: timestamp("refresh_token_expires_at", { withTimezone: true }),
    scope: text("scope"),
    password: text("password"),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
    updatedAt: timestamp("updated_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (table) => [index("account_user_id_idx").on(table.userId)],
);

export const verification = webSchema.table(
  "verification",
  {
    id: text("id").primaryKey(),
    identifier: text("identifier").notNull(),
    value: text("value").notNull(),
    expiresAt: timestamp("expires_at", { withTimezone: true }).notNull(),
    createdAt: timestamp("created_at", { withTimezone: true }).defaultNow(),
    updatedAt: timestamp("updated_at", { withTimezone: true }).defaultNow(),
  },
  (table) => [index("verification_identifier_idx").on(table.identifier)],
);

/* -------------------------------------------------------------------------- */
/* QuantPilot AI Application Tables                                           */
/* -------------------------------------------------------------------------- */

export const appConfigs = webSchema.table("app_configs", {
  id: serial("id").primaryKey(),
  configKey: text("config_key").notNull().unique(),
  configJson: jsonb("config_json").$type<Record<string, unknown>>().notNull(),
  updatedBy: text("updated_by"),
  createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
  updatedAt: timestamp("updated_at", { withTimezone: true }).notNull().defaultNow(),
});

export const simulatedAccount = webSchema.table("simulated_account", {
  id: serial("id").primaryKey(),
  accountScope: text("account_scope").notNull().default("PUBLIC_DEMO"),
  baseCurrency: text("base_currency").notNull().default("USD"),
  startingCash: doublePrecision("starting_cash").notNull().default(100000),
  cash: doublePrecision("cash").notNull().default(100000),
  createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
  updatedAt: timestamp("updated_at", { withTimezone: true }).notNull().defaultNow(),
});

export const simulatedOrders = webSchema.table(
  "simulated_orders",
  {
    id: serial("id").primaryKey(),
    accountScope: text("account_scope").notNull().default("PUBLIC_DEMO"),
    planId: integer("plan_id"),
    symbol: text("symbol").notNull(),
    side: text("side").notNull(),
    orderType: text("order_type").notNull().default("LIMIT"),
    quantity: doublePrecision("quantity").notNull(),
    price: doublePrecision("price").notNull(),
    filledPrice: doublePrecision("filled_price"),
    status: text("status").notNull().default("FILLED"),
    commission: doublePrecision("commission").notNull().default(0),
    slippage: doublePrecision("slippage").notNull().default(0),
    notional: doublePrecision("notional").notNull().default(0),
    cashAfter: doublePrecision("cash_after"),
    idempotencyKey: text("idempotency_key").unique(),
    note: text("note"),
    executedAt: timestamp("executed_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (table) => [index("sim_orders_symbol_idx").on(table.symbol)],
);

export const portfolioHoldings = webSchema.table(
  "portfolio_holdings",
  {
    id: serial("id").primaryKey(),
    accountScope: text("account_scope").notNull().default("PUBLIC_DEMO"),
    symbol: text("symbol").notNull(),
    quantity: doublePrecision("quantity").notNull(),
    avgCost: doublePrecision("avg_cost").notNull(),
    currentPrice: doublePrecision("current_price").notNull().default(0),
    marketValue: doublePrecision("market_value").notNull().default(0),
    unrealizedPnl: doublePrecision("unrealized_pnl").notNull().default(0),
    pnlPercent: doublePrecision("pnl_percent").notNull().default(0),
    priceUpdatedAt: timestamp("price_updated_at", { withTimezone: true }),
    updatedAt: timestamp("updated_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (table) => [uniqueIndex("holdings_scope_symbol_idx").on(table.accountScope, table.symbol)],
);

export const alertLedger = webSchema.table(
  "alert_ledger",
  {
    id: serial("id").primaryKey(),
    dedupeKey: text("dedupe_key").notNull().unique(),
    marketDate: text("market_date").notNull(),
    symbol: text("symbol").notNull(),
    alertType: text("alert_type").notNull(),
    channel: text("channel").notNull(),
    status: text("status").notNull().default("PENDING"),
    title: text("title"),
    payloadSummary: text("payload_summary"),
    errorMessage: text("error_message"),
    severity: text("severity").default("L2"),
    payloadJson: jsonb("payload_json").$type<Record<string, unknown>>(),
    sentAt: timestamp("sent_at", { withTimezone: true }),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (table) => [
    index("alert_ledger_market_date_idx").on(table.marketDate),
    index("alert_ledger_symbol_idx").on(table.symbol),
  ],
);

export const researchReports = webSchema.table(
  "research_reports",
  {
    id: serial("id").primaryKey(),
    symbol: text("symbol").notNull(),
    market: text("market").notNull().default("US"),
    stance: text("stance").notNull().default("NEUTRAL"),
    confidence: doublePrecision("confidence"),
    factsJson: jsonb("facts_json").$type<Record<string, unknown>>().notNull(),
    interpretationsJson: jsonb("interpretations_json").$type<Record<string, unknown>>().notNull(),
    risksJson: jsonb("risks_json").$type<Record<string, unknown>>().notNull(),
    bullThesis: text("bull_thesis").notNull(),
    bearThesis: text("bear_thesis").notNull(),
    riskVerdict: text("risk_verdict").notNull(),
    synthesisMarkdown: text("synthesis_markdown").notNull(),
    r2ObjectKey: text("r2_object_key"),
    modelName: text("model_name").notNull(),
    createdBy: text("created_by"),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (table) => [index("research_reports_symbol_idx").on(table.symbol, table.createdAt)],
);

export const mlPredictions = webSchema.table(
  "ml_predictions",
  {
    id: serial("id").primaryKey(),
    symbol: text("symbol").notNull(),
    market: text("market").notNull().default("US"),
    horizonDays: integer("horizon_days").notNull().default(20),
    predictedDirection: text("predicted_direction").notNull(),
    probUp: doublePrecision("prob_up").notNull(),
    expectedReturnLow: doublePrecision("expected_return_low"),
    expectedReturnHigh: doublePrecision("expected_return_high"),
    modelVersion: text("model_version").notNull(),
    featuresJson: jsonb("features_json").$type<Record<string, unknown>>(),
    asOfDate: text("as_of_date").notNull(),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (table) => [index("ml_predictions_symbol_idx").on(table.symbol, table.asOfDate)],
);

export const circuitBreakerStates = webSchema.table("circuit_breaker_states", {
  id: serial("id").primaryKey(),
  scopeKey: text("scope_key").notNull().unique(),
  state: text("state").notNull().default("NORMAL"),
  triggerReason: text("trigger_reason"),
  vixLevel: doublePrecision("vix_level"),
  drawdownPct: doublePrecision("drawdown_pct"),
  metadataJson: jsonb("metadata_json").$type<Record<string, unknown>>(),
  updatedAt: timestamp("updated_at", { withTimezone: true }).notNull().defaultNow(),
});

export const dailyBriefs = webSchema.table("daily_briefs", {
  id: serial("id").primaryKey(),
  dateStr: text("date_str").notNull().unique(),
  marketOverviewJson: jsonb("market_overview_json").$type<Record<string, unknown>>(),
  l1Count: integer("l1_count").notNull().default(0),
  l2Count: integer("l2_count").notNull().default(0),
  l3Count: integer("l3_count").notNull().default(0),
  fullMarkdown: text("full_markdown").notNull(),
  reportJson: text("report_json"),
  htmlBody: text("html_body"),
  textBody: text("text_body"),
  calendarMode: text("calendar_mode"),
  generatedAt: timestamp("generated_at", { withTimezone: true }),
  createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
});

export const adminAuditLogs = webSchema.table(
  "admin_audit_logs",
  {
    id: serial("id").primaryKey(),
    actorUserId: text("actor_user_id"),
    actorEmail: text("actor_email"),
    action: text("action").notNull(),
    target: text("target"),
    status: text("status").notNull().default("OK"),
    detailsJson: jsonb("details_json").$type<Record<string, unknown>>(),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (table) => [index("admin_audit_logs_created_idx").on(table.createdAt)],
);
