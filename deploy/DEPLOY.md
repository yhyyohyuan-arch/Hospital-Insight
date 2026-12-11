# Hospital Insight 云服务器生产部署指南（1 页速查）

本文档适用于 Linux 云服务器（Ubuntu 22.04+ / Debian 12+ / CentOS Stream 9）使用 Docker Compose + PostgreSQL + Nginx HTTPS 部署 **Hospital Insight**。

---

## 1. 服务器前置条件

- 最低配置：2 vCPU / 4 GB 内存 / 40 GB SSD（推荐 4 vCPU / 8 GB 内存）。
- 已安装 Docker 与 Docker Compose 插件：
  ```bash
  curl -fsSL https://get.docker.com | sh
  docker compose version
  ```
- 已解析域名至服务器公网 IP，并放行安全组端口 `80`、`443`（无需暴露 `8001` 或 `5432`）。

---

## 2. 准备环境变量

```bash
git clone https://github.com/yhyyohyuan-arch/Hospital-Insight.git /opt/hospital-insight
cd /opt/hospital-insight
cp .env.example .env
```

编辑 `.env`，重点配置以下字段：

```dotenv
# 1) 数据库（生产强烈推荐 PostgreSQL；单机小规模亦可使用 SQLite WAL）
DATABASE_URL=postgresql+psycopg://hi_user:<强密码>@postgres:5432/hospital_insight

# 2) 安全与运行模式
AUTO_SEED_DEMO=false
SECRET_KEY=<执行 openssl rand -hex 32 生成>

# 3) Qwen 大模型（用于顶部智能导航与 Excel 多表头智能映射，可选）
QWEN_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
QWEN_API_KEY=<你的 DashScope Key>
QWEN_MODEL=qwen-plus

# 4) TraceLens 外部情报自动回流鉴权密钥（可选）
TRACE_INGEST_API_KEY=<与 TraceLens 的 HI_TRACE_INGEST_KEY 保持一致>
```

---

## 3. 启动服务（Docker Compose）

仓库根目录已提供 `docker-compose.yml` 与多阶段构建文件，直接拉起：

```bash
docker compose up -d --build
docker compose ps
curl -s http://127.0.0.1:8001/health
```

> **单进程模式（免独立前端容器）**：前端执行 `npm run build` 后，后端 `uvicorn app.main:app` 会自动以 GZip + 长缓存静态托管 `frontend/dist/`，单端口即可同时提供页面与 API。

---

## 4. 配置 Nginx 反向代理与 HTTPS

安装 Nginx 与 Certbot：

```bash
sudo apt update && sudo apt install -y nginx certbot python3-certbot-nginx
```

新建 `/etc/nginx/sites-available/hospital-insight`：

```nginx
server {
    listen 80;
    server_name your-domain.example.com;

    client_max_body_size 100M;

    location / {
        proxy_pass http://127.0.0.1:8001;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 180s;
    }
}
```

启用站点并自动签发 Let's Encrypt HTTPS 证书：

```bash
sudo ln -sf /etc/nginx/sites-available/hospital-insight /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx
sudo certbot --nginx -d your-domain.example.com
```

---

## 5. 自动备份与恢复

- **SQLite 部署**：系统已在「数据中心 → 数据批次与质检报告」内置快照备份与一键恢复，并在删除/清空操作前自动备份（保留最近 10 份于 `data/backups/`）。
- **PostgreSQL 部署**：添加每日凌晨 02:30 `crontab -e` 定时任务，保留最近 14 天压缩备份：

```cron
30 2 * * * mkdir -p /var/backups/hospital-insight && docker exec hospital-insight-postgres-1 pg_dump -U hi_user hospital_insight | gzip > /var/backups/hospital-insight/hi_$(date +\%F).sql.gz && find /var/backups/hospital-insight -name "hi_*.sql.gz" -mtime +14 -delete
```

恢复示例：

```bash
gunzip -c /var/backups/hospital-insight/hi_2026-12-12.sql.gz | docker exec -i hospital-insight-postgres-1 psql -U hi_user -d hospital_insight
```
