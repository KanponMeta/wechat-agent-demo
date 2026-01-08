#!/bin/bash

#############################################
# 部署脚本模板
# 用法: ./deploy.sh <版本号>
# 示例: ./deploy.sh v1.2.0
#############################################

set -e  # 遇到错误立即退出

# 颜色定义
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

# 日志函数
log_info() {
    echo -e "${GREEN}[INFO]${NC} $(date '+%Y-%m-%d %H:%M:%S') $1"
}

log_warn() {
    echo -e "${YELLOW}[WARN]${NC} $(date '+%Y-%m-%d %H:%M:%S') $1"
}

log_error() {
    echo -e "${RED}[ERROR]${NC} $(date '+%Y-%m-%d %H:%M:%S') $1"
}

# 检查参数
if [ -z "$1" ]; then
    log_error "请提供版本号参数"
    echo "用法: $0 <版本号>"
    echo "示例: $0 v1.2.0"
    exit 1
fi

VERSION=$1
DEPLOY_DIR=$(dirname "$(readlink -f "$0")")
TIMESTAMP=$(date '+%Y%m%d_%H%M%S')

log_info "=========================================="
log_info "开始部署版本: $VERSION"
log_info "部署目录: $DEPLOY_DIR"
log_info "时间戳: $TIMESTAMP"
log_info "=========================================="

#############################################
# 1. 从 Gitee 拉取最新代码
#############################################
log_info "开始从 Gitee 拉取最新代码..."

curl --request POST \
  --header "PRIVATE-TOKEN: glpat-MYCUCA9vYn6bcD4N93SuHW86MQp1OnoH.01.0w0msk9n3" \
  --url "http://192.168.50.229:8929/api/v4/projects/2/mirror/pull"

log_info "=========================================="
log_info "部署完成！"
log_info "版本: $VERSION"
log_info "时间: $(date '+%Y-%m-%d %H:%M:%S')"
log_info "=========================================="

exit 0

