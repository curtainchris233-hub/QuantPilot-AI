import { drizzle, type PostgresJsDatabase } from "drizzle-orm/postgres-js";
import postgres, { type Sql } from "postgres";
import * as schema from "./schema";

export type AppDatabase = PostgresJsDatabase<typeof schema>;

type DbGlobal = typeof globalThis & {
  __qpSqlClient?: Sql;
  __qpDrizzleDb?: AppDatabase;
};

function isPostgresConnectionString(url?: string): url is string {
  const trimmed = url?.trim();
  if (!trimmed) return false;
  if (trimmed.includes("<") || trimmed.includes("placeholder")) return false;
  return /^postgres(ql)?:\/\//i.test(trimmed);
}

export function isDbConfigured(): boolean {
  return isPostgresConnectionString(process.env.DATABASE_URL);
}

/**
 * Lazy PostgreSQL / Drizzle handle configured for Supabase Transaction Pooler
 * (`prepare: false`). Never opens a connection at import/build time, and
 * rejects non-Postgres URLs (such as local SQLite `sqlite:///...`), so
 * `next build` and local SQLite runs succeed cleanly.
 */
export function getDb(): AppDatabase | null {
  const rawUrl = process.env.DATABASE_URL;
  if (!isPostgresConnectionString(rawUrl)) {
    return null;
  }
  const url = rawUrl.trim();

  const g = globalThis as DbGlobal;
  if (g.__qpDrizzleDb) {
    return g.__qpDrizzleDb;
  }

  const client = postgres(url, {
    prepare: false,
    max: 5,
    idle_timeout: 20,
    connect_timeout: 10,
  });

  const db = drizzle(client, { schema });
  g.__qpSqlClient = client;
  g.__qpDrizzleDb = db;
  return db;
}

export { schema };
