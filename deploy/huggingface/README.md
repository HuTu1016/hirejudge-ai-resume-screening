---
title: HireJudge API
colorFrom: gray
colorTo: red
sdk: docker
app_port: 7860
pinned: false
short_description: HireJudge AI Recruiting & Resume Screening Backend API
---

# HireJudge Backend API (Hugging Face Spaces)

FastAPI + LangGraph Multi-Agent Runtime + FastEmbed (`BAAI/bge-small-zh-v1.5`) + RapidOCR + Neon PostgreSQL (`pgvector`).

## Health Check

- `GET /api/v1/health`

## Required Space Secrets

Configure the following keys under **Settings -> Variables and secrets** (never commit `.env`):

| Secret Name | Required | Description |
| --- | --- | --- |
| `DATABASE_URL` | Yes | Neon PostgreSQL connection string (`postgresql://...?sslmode=require`) |
| `JWT_SECRET_KEY` | Yes | Random 32+ char HS256 signing secret |
| `PII_VAULT_AES_KEY` | Yes | Exact 32-byte UTF-8 AES-256-GCM key |
| `ADMIN_PASSWORD` | Yes | Initial password for starter accounts (`hr_admin`, `hr_recruiter`, `interviewer_tech`, `approver_lead`) |
| `TELEAI_API_KEY` | Recommended | TeleAI API key (`Xing4.1-Preview`) |
| `DASHSCOPE_API_KEY` | Optional | Alibaba DashScope API key (fallback pool) |
| `CORS_ALLOW_ORIGINS` | Optional | Comma-separated frontend origins (e.g. `https://hirejudge.your-subdomain.workers.dev`) |
| `REDIS_URL` | Optional | Upstash TLS Redis URL (`rediss://...`); leave empty to use built-in memory fallback |
