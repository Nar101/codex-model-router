#!/bin/bash
# Required parameters:
# @raycast.schemaVersion 1
# @raycast.title 切换 Codex 模式
# @raycast.mode compact
#
# Optional parameters:
# @raycast.icon 🔀
# @raycast.packageName Codex
# @raycast.description 在官方订阅与混合模型间切换，只同步轻量任务索引，不扫描历史会话文件。

exec "$HOME/.codex/bin/codex-mode-toggle" toggle
