#!/bin/bash
# ============================================================
# GitHub Pages 部署脚本（绕开 hexo-deployer-git 的 .deploy_git bug）
#
# 背景（2026-12-27 事故）：
#   hexo-deployer-git 在 deploy 阶段会先 emptyDir(.deploy_git)，
#   而 hexo-fs 的 emptyDir 忽略隐藏文件语义不稳，导致 .deploy_git/.git
#   被删除 → git 命令向上解析到父仓库 ~/MyCode/博客 →
#   站点产物被提交进 source 分支并推到 master 根目录下的 public/ 子目录
#   → Jekyll 发布源错位 → Pages 构建失败 → 线上 404
#
# 本脚本采用 git worktree + rsync --exclude '.git' 方案（2026-11-30 已验证）：
#   1. 从 origin/master 建临时 worktree（detached HEAD）
#   2. rsync -a --delete --exclude '.git' public/ → worktree
#   3. commit + push HEAD:master
#   4. 清理 worktree
#
# 用法：bash tools/deploy_pages.sh "提交信息"
# ============================================================
set -euo pipefail

BLOG_DIR="/Users/leoyip/MyCode/博客"
WT_DIR="/tmp/ghpages-deploy"
REMOTE="git@github.com:leoyip/leoyip.github.io.git"
MSG="${1:-Site updated: $(date '+%Y-%m-%d %H:%M:%S')}"

cd "$BLOG_DIR"

# SSH 加固：绕过本机 DNS 对 github.com 的黑洞解析（8.8.8.8 会解析到不可达 IP）
export GIT_SSH_COMMAND="ssh -o ServerAliveInterval=15 -o ServerAliveCountMax=6 -o ConnectTimeout=20"

echo "▶ 清理旧 worktree"
git worktree remove "$WT_DIR" --force 2>/dev/null || true
git worktree prune

echo "▶ 拉取远端 master"
git fetch origin master

echo "▶ 创建 worktree"
git worktree add "$WT_DIR" origin/master

echo "▶ 同步站点产物（排除 .git）"
rsync -a --delete --exclude '.git' public/ "$WT_DIR/"

# 安全阀：确认 .git 仍在，否则中止（避免再次污染父仓库）
if [ ! -e "$WT_DIR/.git" ]; then
  echo "✗ 致命：worktree 的 .git 丢失，中止推送以免污染父仓库" >&2
  git worktree remove "$WT_DIR" --force 2>/dev/null || true
  git worktree prune
  exit 1
fi

echo "▶ 提交并推送"
cd "$WT_DIR"
git add -A
git commit -m "$MSG" || echo "  （无内容变更，跳过提交）"
git push origin HEAD:master

echo "▶ 清理"
cd "$BLOG_DIR"
git worktree remove "$WT_DIR" --force
git worktree prune

echo "✅ 部署完成：$MSG"
echo "   校验远端：git ls-remote $REMOTE master"
