import { betterAuth } from "better-auth";
import { drizzleAdapter } from "better-auth/adapters/drizzle";
import { nextCookies } from "better-auth/next-js";
import { admin } from "better-auth/plugins";
import { headers } from "next/headers";
import { getDb, isDbConfigured, schema } from "@/db";

export { isDbConfigured };

function buildAuthInstance() {
  const db = getDb();
  if (!db) return null;

  const secret = process.env.BETTER_AUTH_SECRET?.trim();
  if (!secret || secret.length < 32) return null;

  return betterAuth({
    appName: "QuantPilot AI",
    baseURL: process.env.BETTER_AUTH_URL?.trim() || undefined,
    secret,
    database: drizzleAdapter(db, {
      provider: "pg",
      schema,
    }),
    emailAndPassword: {
      enabled: true,
      disableSignUp: true,
    },
    plugins: [
      admin({
        defaultRole: "user",
        adminRoles: ["admin"],
      }),
      nextCookies(),
    ],
  });
}

type AuthInstance = NonNullable<ReturnType<typeof buildAuthInstance>>;

const globalAuth = globalThis as typeof globalThis & {
  __qpAuthInstance?: AuthInstance | null;
};

export function getAuth(): AuthInstance | null {
  if (!isDbConfigured()) return null;
  if (globalAuth.__qpAuthInstance !== undefined) {
    return globalAuth.__qpAuthInstance;
  }
  const instance = buildAuthInstance();
  globalAuth.__qpAuthInstance = instance;
  return instance;
}

export type ServerSession = {
  user: {
    id: string;
    email: string;
    name: string;
    role?: string | null;
  };
  session: {
    id: string;
    userId: string;
    expiresAt: Date;
  };
};

export async function getServerSession(requestHeaders?: Headers): Promise<ServerSession | null> {
  const auth = getAuth();
  if (!auth) return null;
  try {
    const hdrs = requestHeaders ?? (await headers());
    const result = await auth.api.getSession({ headers: hdrs });
    if (!result || !result.user || !result.session) return null;
    return result as unknown as ServerSession;
  } catch {
    return null;
  }
}

export function isAdminSession(session: ServerSession | null): boolean {
  return session?.user.role === "admin";
}
