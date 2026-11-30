#!/usr/bin/env bash
# 一把跑齐六关（对应需求逐条）：
#   拨先戳后 / 戳先拨后 / 两侧同时落 / 半截拨表回滚 / 拨成后旧戳禁回写 / 缓变误走本闸须拒
#
# 需要：
#   BASE       普通 API（不注入故障）
#   FAULT_BASE 以 TIMESLEW_FAULT_STEP=1 起的 API（用于半截回滚）
#
# 用法: scripts/verify_all.sh [BASE] [FAULT_BASE]
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
BASE="${1:-http://127.0.0.1:12400}"
FAULT_BASE="${2:-http://127.0.0.1:12401}"
rc=0
run() { echo; echo "################ $1 ################"; shift; "$@"; local r=$?; [[ $r -ne 0 ]] && rc=1; return $r; }

run "两序对照（拨先戳后 / 戳先拨后 / 两侧读数相反 / 成功后不回写）" \
  "$HERE/verify_two_orders.sh" "$BASE"
run "对读同屏（回执 / 写戳 / 设备现读 / 拨戳格四路互证）" \
  "$HERE/verify_align_same_screen.sh" "$BASE"
run "拨成后旧戳禁回写（含直接 UPDATE 被触发器拒）" \
  "$HERE/verify_no_rewrite.sh" "$BASE"
run "半截拨表回滚（读数回到冲突前水位）" \
  "$HERE/verify_half_step.sh" "$FAULT_BASE"

echo
echo "############ 缓变误走本闸须拒 ############"
BODY='{"device_id":%s,"capture":"%s"}'
ok=0
arm_check() { # dev capture expect
  local code; code=$(curl -s -o /dev/null -w '%{http_code}' -XPOST "$BASE/api/写戳" \
    -H 'Content-Type: application/json' -d "$(printf "$BODY" "$1" "$2")")
  if [[ "$code" == "$3" ]]; then echo "  ✓ 缓变 捕获$2 -> $code"; ok=$((ok+1));
  else echo "  ✗ 缓变 捕获$2 期望$3 实得$code"; rc=1; fi
}
# 在设备 2 上开一张缓变单（若已有别的在途单先收口）
for id in $(curl -s "$BASE/api/校时单" | jq -r '.[] | select(.device_id==2 and .status=="在途") | .id'); do
  curl -s -XPOST "$BASE/api/校时单/$id/收口" >/dev/null
done
curl -s -XPOST "$BASE/api/校时单" -H 'Content-Type: application/json' \
  -d '{"device_id":2,"source_id":2,"mode":"缓变"}' >/dev/null
arm_check 2 "拨后" 409
arm_check 2 "拨前" 409
arm_check 2 "旁读" 200
echo "  （旁读 200 为唯一逃生口，不计入闸内）"

echo
if [[ $rc -eq 0 ]]; then echo "总结果: 全部通过"; else echo "总结果: 有失败"; fi
exit $rc
