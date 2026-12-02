# QuantPilot AI 云端部署

先用独立的空数据库验证上线。网页服务与 Python 服务可以使用同一个 PostgreSQL 实例。网页使用 `quantpilot_web`，后端使用另外的数据库或模式，避免两套同名表互相覆盖。使用 Supabase 时，将两套表所在的模式保留在 Data API 的暴露范围之外。

1. 部署后端。在 Python 3.12 环境安装 `backend/requirements.txt`，从 `backend` 目录运行 `uvicorn main:app --host 0.0.0.0 --port "${PORT:-8000}"`。设置 `ENVIRONMENT=production`、`DEBUG=false`、`DATABASE_URL` 和随机生成的 `INTERNAL_SERVICE_SECRET`。如果使用 Supabase 会话连接池，为后端数据库角色设置独立的默认 `search_path`。服务启动时初始化后端表。健康检查使用 `GET /healthz`。
2. 初始化网页数据库。从 `frontend` 运行 `npm ci` 和 `npx drizzle-kit push`。通过机密环境提供具有建表权限的 `DIRECT_DATABASE_URL`。网页运行时的 `DATABASE_URL` 可以使用权限受限的账号，仅赋予 `quantpilot_web` 内业务所需的访问权限。
3. 部署 Next.js 网页。设置 `BACKEND_URL`、`DATABASE_URL`、`BETTER_AUTH_URL`、至少 32 字符的随机 `BETTER_AUTH_SECRET`，以及与后端一致的 `INTERNAL_SERVICE_SECRET`。让浏览器通过网页域名访问，保持 `NEXT_PUBLIC_API_URL` 为空。
4. 开通管理员。从 `frontend` 运行 `node scripts/create-admin.mjs`，通过受保护的环境变量提供 `DATABASE_URL`、`ADMIN_EMAIL` 和 16 至 128 字符的 `ADMIN_PASSWORD`。同一邮箱已经存在时，脚本会保留现有账号。打开 `/login` 登录。
5. 验证访客可以查看首页和策略列表，确认访客访问券商账户或写入交易设置会被拒绝。登录后验证私有模拟账户能正常读取。若启用 GitHub 定时任务，将同一个后端数据库连接放入仓库的 `DATABASE_URL` 机密，避免定时任务把产出写在临时磁盘上。

早期试用环境若已在 `public` 建过网页表，请先备份并确认表归属，再按需迁移到 `quantpilot_web`。部署脚本不会自动搬移或覆盖原有表。

## GitHub 自动发布到 Vercel

Vercel 网页项目的根目录设为 `frontend`。PR 的预览由 Vercel 的 GitHub 集成构建，正式版由 GitHub Actions 发布。两者都使用 [网页部署配置](../frontend/vercel.json)，并由 `frontend/package.json` 中的 `engines.node = "22.x"` 锁定与 CI 一致的 Node 22 运行时。

若遇到报错 `Command "cd frontend && npm ci" exited with 1`，通常只有以下两个原因：
1. 分支尚未合入 `main`（旧分支仓库根目录仍残留历史 `vercel.json`，在已设置 Root Directory 为 `frontend` 的项目里重复执行 `cd frontend` 会直接找不到目录）——合入最新 `main` 即可恢复，仓库已通过自动测试禁止根目录重新引入 `vercel.json`。
2. Vercel 控制台 `Settings → Build & Development Settings` 中手工开启了 `Install Command` 的 Override（覆盖值仍为 `cd frontend && npm ci`）——确认 `Root Directory` 为 `frontend` 并关闭 `Install Command` / `Build Command` 的手工覆盖，让 Vercel 自动读取 `frontend/vercel.json` 即可。

本仓库只在 `main` 的三项检查全部通过后发布正式版。发布任务先构建并检查网页和后端，再切换线上入口。切换后会核对网站能读取策略列表。若检查失败，任务会尝试恢复上一版，并在 GitHub Actions 显示结果。

仓库所有者需将能管理现有两个 Vercel 项目的团队访问令牌保存为 GitHub Actions 仓库机密 `VERCEL_TOKEN`。请在网页设置直接保存。缺少机密时，测试照常运行，发布步骤会显示提示。保存后可以在 GitHub Actions 的「CI」里选择 `main` 并手动运行一次，后续合并会自动触发。后端项目需开启对较大 Python 应用包的支持，设置 `VERCEL_SUPPORT_LARGE_FUNCTIONS=1`。
