import { randomUUID } from "node:crypto";
import { hashPassword } from "better-auth/crypto";
import postgres from "postgres";

const url = process.env.DIRECT_DATABASE_URL || process.env.DATABASE_URL;
const email = process.env.ADMIN_EMAIL?.trim().toLowerCase();
const password = process.env.ADMIN_PASSWORD;

if (!url || !email || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email) ||
    !password || password.length < 16 || password.length > 128) {
  process.stderr.write(
    "配置 PostgreSQL 连接、ADMIN_EMAIL 和长度为 16–128 的 ADMIN_PASSWORD 后再运行。\n",
  );
  process.exit(1);
}

const db = postgres(url, { prepare: false, max: 1 });
try {
  const id = randomUUID();
  const hash = await hashPassword(password);
  const created = await db.begin(async (tx) => {
    const [user] = await tx`
      INSERT INTO quantpilot_web."user" (id, name, email, role)
      VALUES (${id}, 'QuantPilot Admin', ${email}, 'admin')
      ON CONFLICT (email) DO NOTHING
      RETURNING id
    `;
    if (!user) return false;

    await tx`
      INSERT INTO quantpilot_web.account (id, account_id, user_id, provider_id, password)
      VALUES (${randomUUID()}, ${id}, ${id}, 'credential', ${hash})
    `;
    return true;
  });
  if (!created) {
    process.stderr.write("该邮箱已存在，现有账户未被修改。\n");
    process.exitCode = 1;
  } else {
    process.stdout.write("管理员账户已创建。\n");
  }
} catch (error) {
  process.stderr.write(`创建管理员失败（${error.code || "DATABASE_ERROR"}）。\n`);
  process.exitCode = 1;
} finally {
  await db.end();
}
