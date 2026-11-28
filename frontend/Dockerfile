# 智筛 (HireJudge) 前端多阶段生产构建镜像（Vite 构建 + Nginx 安全反代）
FROM node:22-alpine AS builder

WORKDIR /web
COPY package.json package-lock.json ./
RUN npm ci

COPY . .
RUN npm run build

FROM nginx:1.27-alpine

COPY --from=builder /web/dist /usr/share/nginx/html

EXPOSE 80
CMD ["nginx", "-g", "daemon off;"]
