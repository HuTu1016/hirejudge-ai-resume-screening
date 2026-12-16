# 智筛 HireJudge — 魔搭创空间部署与新电脑无缝接续指南

## 1. 线上生产架构（国内免代理直连、$0/月、免信用卡）

- **应用托管**：魔搭社区创空间 `ruijiegao/hirejudge`（阿里云北京 `cn-beijing`，免费 `platform/2v-cpu-8g-mem` 2 核 8 GB Docker 容器，统一监听 `0.0.0.0:7860`）
  - 全屏访问地址：https://www.modelscope.cn/studios/ruijiegao/hirejudge?mode=full
  - 独立运行域名：https://ruijiegao-hirejudge.ms.show
  - 接口文档：https://ruijiegao-hirejudge.ms.show/doc.html
- **数据库**：Neon Free PostgreSQL 16 + `pgvector`（新加坡 `ap-southeast-1`）
- **自动化发布（CI/CD）**：GitHub Actions（`.github/workflows/deploy-modelscope.yml`）+ 本地兜底脚本（`deploy/deploy-modelscope.ps1`）

---

## 2. 换新电脑后如何快速恢复开发

### 2.1 安装基础环境
- Git
- Python 3.12 + `uv`（`pip install uv` 或官方安装包）
- Node.js 20+（推荐 22 LTS）
- Docker Desktop（仅本地启动 PostgreSQL + Redis 时需要；若本地直连 Neon 云库可不启本地容器）

### 2.2 拉取代码与配置本地密钥
```powershell
git clone https://github.com/HuTu1016/hirejudge-ai-resume-screening.git
cd hirejudge-ai-resume-screening
Copy-Item backend\.env.example backend\.env
```

编辑 `backend\.env`（该文件已被 `.gitignore` 忽略，**严禁提交到 Git**），填入你的真实值：
- `DATABASE_URL`：本地开发可用默认 `docker-compose.yml` 地址，或直接填入 Neon 连接串
- `PII_VAULT_AES_KEY`：32 字节 UTF-8 密钥
- `JWT_SECRET_KEY`：高强度随机字符串
- `ADMIN_PASSWORD`：管理员初始密码
- `TELEAI_API_KEY` / `DASHSCOPE_API_KEY`：大模型 API Key

### 2.3 一键启动本地前后端
```powershell
powershell -ExecutionPolicy Bypass -File .\start.ps1
```
脚本会自动：
1. 启动本地 PostgreSQL 16 (`pgvector`, 端口 `5433`) 与 Redis 7 (端口 `6379`)；
2. 首次自动执行 `frontend` 的 `npm ci`；
3. 分别拉起后端 `http://127.0.0.1:8000` 与前端 `http://127.0.0.1:5173`。

停止本地服务：
```powershell
powershell -ExecutionPolicy Bypass -File .\stop.ps1
```

---

## 3. 新电脑如何发布到线上

### 方式一：GitHub Actions 自动发布（推荐主力）
仓库已配置 `.github/workflows/deploy-modelscope.yml` 与 Repository Secret `MODELSCOPE_API_KEY`。

新电脑上无需配置任何魔搭 Token，只要修改代码后正常推送到 GitHub `main`：
```powershell
git add .
git commit -m "feat: 你的改动说明"
git push origin main
```
当 `Dockerfile`、`.dockerignore`、`backend/**` 或 `frontend/**` 有变更时，GitHub Actions 会自动执行：
1. 前端 `npm ci && npm run build` 门禁检查；
2. 后端 `python3 -m compileall` 语法检查；
3. 通过 `git archive` 纯净同步源码至魔搭 `master`（自动拦截 `.env`）；
4. 调用魔搭 OpenAPI 触发云端构建，等待 `Running` 并探活 `/api/v1/health`。

也可随时在 GitHub 仓库 `Actions -> Deploy to ModelScope Studio` 页面点击 **`Run workflow`** 手动触发。

### 方式二：本地一键部署脚本（应急兜底）
```powershell
$env:MODELSCOPE_API_KEY = "你的魔搭AccessToken"
.\deploy\deploy-modelscope.ps1
```
常用参数：
- `-SkipFrontendBuild`：跳过本地前端构建校验
- `-NoWait`：触发魔搭云端构建后立即返回，不在终端等待

---

## 4. 平台密文配置清单（仅列变量名，不含密钥值）

### 魔搭创空间「设置 -> 密文变量」
以下 6 项均已在云端加密保存（换电脑无需重配）：
- `DATABASE_URL`
- `PII_VAULT_AES_KEY`
- `JWT_SECRET_KEY`
- `ADMIN_PASSWORD`
- `TELEAI_API_KEY`
- `DASHSCOPE_API_KEY`

### GitHub 仓库「Settings -> Secrets -> Actions」
- `MODELSCOPE_API_KEY`（已在云端加密保存，换电脑无需重配）
