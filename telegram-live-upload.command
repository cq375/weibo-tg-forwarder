#!/bin/bash

set -u
cd "$(dirname "$0")" || exit 1

CLI="./.venv/bin/telegram-live-upload"

pause() {
  printf "\n按回车键返回菜单..."
  read -r _
}

if [ ! -x "$CLI" ]; then
  printf "没有找到上传程序：%s\n" "$CLI"
  printf "请先让 Codex 检查本机安装。\n"
  pause
  exit 1
fi

while true; do
  clear
  printf "========================================\n"
  printf " Telegram 直播回放大文件上传\n"
  printf "========================================\n"
  printf "1. 配置 Telegram API（第一次使用）\n"
  printf "2. 扫码登录 Telegram（第一次使用）\n"
  printf "3. 检查账号、频道和文件\n"
  printf "4. 查看待上传清单\n"
  printf "5. 上传最新 1 条（保留原片）\n"
  printf "6. 查看已上传和待上传清单\n"
  printf "0. 退出\n"
  printf "========================================\n"
  printf "请选择："
  read -r choice

  case "$choice" in
    1)
      "$CLI" configure
      pause
      ;;
    2)
      "$CLI" login
      pause
      ;;
    3)
      "$CLI" doctor
      pause
      ;;
    4)
      "$CLI" list --limit 20
      pause
      ;;
    5)
      "$CLI" upload --limit 1
      pause
      ;;
    6)
      "$CLI" list --all --limit 0
      pause
      ;;
    0)
      exit 0
      ;;
    *)
      printf "请输入 0 到 6 之间的数字。\n"
      pause
      ;;
  esac
done
