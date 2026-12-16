# 智筛 HireJudge — 方案 1 零信用卡永久免费部署手册

架构：**Cloudflare Workers（Static Assets + `/api/*` 边缘反代） + Hugging Face Spaces（Docker 2 vCPU / 16 GB RAM） + Neon Free（PostgreSQL 16 + `pgvector`）**

---

## 第一步：创建 Neon 数据库（约 1 分钟）

1. 访问 <https://console.neon.tech> 使用 GitHub 登录，新建项目 `hirejudge`（区域建议选离新加坡/美国西海岸较近的 `AWS Asia Pacific (Singapore)` 或 `US West`）。
2. 在左侧 **SQL Editor** 执行一次：
   ```sql
   CREATE EXTENSION IF NOT EXISTS "pgcrypto";
   CREATE EXTENSION IF NOT EXISTS "vector";
   ```
3. 复制 **Connection string**（`postgresql://neondb_owner:...@ep-xxx-pooler.../neondb?sslmode=require`），备用。
   - 后端首次启动时会自动检测空库并执行 `schema.sql`、全量 `migrations/*.sql` 及初始化 4 个企业角色账号，无需手工导 SQL。

---

## 第二步：创建并推送 Hugging Face Docker Space（约 3 分钟）

1. 访问 <https://huggingface.co/new-space>：
   - **Space name**：`hirejudge-api`
   - **SDK**：选择 **Docker**（Blank 模板）
   - **Hardware**：保持免费 **CPU basic (2 vCPU · 16 GB RAM)**
   - **Visibility**：选择 **Public**（免费档运行必备）
2. 进入新建 Space 的 **Settings -> Variables and secrets**，新增以下 **Secrets**：
   - `DATABASE_URL`：第一步复制的 Neon 连接串
   - `JWT_SECRET_KEY`：32 位以上随机字符串
   - `PII_VAULT_AES_KEY`：**严格 32 字节** UTF-8 字符串（例如 32 位大小写字母+数字）
   - `ADMIN_PASSWORD`：预置四类账号的初始登录密码
   - `TELEAI_API_KEY`（及可选 `DASHSCOPE_API_KEY`）：大模型 API Key
   - 可选 `REDIS_URL`：若使用 Upstash Redis 可填入 `rediss://...`，留空则自动使用内存缓存降级
3. 在 <https://huggingface.co/settings/tokens> 新建一枚 **Write** 权限 Token，并在本仓库根目录执行一键安全推送脚本（自动排除 `.env`）：
   ```powershell
   .\deploy\huggingface\sync_to_space.ps1 -SpaceRepo "<你的HF用户名>/hirejudge-api" -HfToken "<你的HF_WRITE_TOKEN>"
   ```
4. 等待约 3~5 分钟构建完成，浏览器打开 `https://<你的HF用户名>-hirejudge-api.hf.space/api/v1/health`，返回 `"status": "ok"` 且 `"pgvector": true` 即后端上线成功。

---

## 第三步：部署前端到 Cloudflare Workers（约 1 分钟）

1. 打开 [frontend/wrangler.jsonc](../frontend/wrangler.jsonc)，将 `vars.BACKEND_ORIGIN` 填入第二步得到的后端地址：
   ```jsonc
   "vars": {
     "BACKEND_ORIGIN": "https://<你的HF用户名>-hirejudge-api.hf.space"
   }
   ```
2. 在 `frontend/` 目录构建并发布至 Cloudflare Workers（免费额度每日 10 万次 Worker 请求 + 静态资源无限请求，且自带 `/api/*` 边缘反代免跨域）：
   ```powershell
   cd frontend
   npm run build
   npx wrangler deploy
   ```
3. 发布成功后会获得 `https://hirejudge-web.<你的子域>.workers.dev`，同时支持直接访问 `/`（官网）、`/login`、`/workbench` 与 SSE 流式对话。
4. 建议回到 Hugging Face Space 的 Secrets 补充 `CORS_ALLOW_ORIGINS=https://hirejudge-web.<你的子域>.workers.dev`（即便直连后端也安全放行）。
