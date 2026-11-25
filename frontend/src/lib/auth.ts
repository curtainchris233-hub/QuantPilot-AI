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

  const secret =
    process.env.BETTER_AUTH_SECRET?.trim() || "quantpilot-dev-only-secret-change-in-production";

  const adminEmails = new Set(
    (process.env.ADMIN_EMAIL || "")
      .split(",")
      .map((s) => s.trim().toLowerCase())
      .filter(Boolean),
  );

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
      autoSignIn: true,
    },
    databaseHooks: {
      user: {
        create: {
          before: async (user) => {
            const email = typeof user.email === "string" ? user.email.trim().toLowerCase() : "";
            if (email && adminEmails.has(email)) {
              return { data: { ...user, role: "admin" } };
            }
            return { data: { ...user, role: (user as { role?: string }).role || "user" } };
          },
        },
      },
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
  if (!session?.user) return false;
  if (session.user.role === "admin") return true;
  const adminEmails = (process.env.ADMIN_EMAIL || "")
    .split(",")
    .map((s) => s.trim().toLowerCase())
    .filter(Boolean);
  return adminEmails.includes(session.user.email.trim().toLowerCase());
}
