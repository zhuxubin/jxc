#!/usr/bin/env bash
# 每天凌晨重建近 60 天演示数据（会清空线上库全部数据）
set -euo pipefail

APP_DIR="/www/wwwroot/jxc"
LOG_DIR="/www/wwwlogs/jxc"
LOG_FILE="${LOG_DIR}/demo_data.log"
LOCK_FILE="${LOG_DIR}/demo_data.lock"
DAYS=60

# cron 环境变量精简，显式补全 PATH
export PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:${PATH:-}"

mkdir -p "$LOG_DIR"
exec >>"$LOG_FILE" 2>&1

log() {
  echo "[$(date '+%F %T')] $*"
}

log "===== 开始重建演示数据（days=${DAYS}） ====="

cd "$APP_DIR" || { log "目录不存在：$APP_DIR"; exit 1; }

# 防止上一次任务未结束时重复执行
exec 9>"$LOCK_FILE"
if ! flock -n 9; then
  log "已有任务在运行，本次跳过"
  exit 0
fi

if docker compose -f docker-compose.prod.yml run --rm backend \
  python -m app.scripts.demo_data --yes --days "$DAYS"; then
  log "===== 重建完成 ====="
else
  log "===== 重建失败，退出码 $? ====="
  exit 1
fi
