#!/usr/bin/env bash
# 拨戳交错半截脚本：拨表中途失败（注入故障），核对
#   * 设备 local 退回冲突前水位；
#   * 拨表轨落一条「失败」行，不冒充拨后；
#   * 写戳详情与设备册旁读同时翻到回退后的读数；
#   * 已写下的拨前口径戳不被回改。
#
# 须对「注入了故障的 API」运行：以 TIMESLEW_FAULT_STEP=1 起服务。
# 用法: scripts/verify_half_step.sh [BASE_URL]
set -euo pipefail
BASE="${1:-http://127.0.0.1:12400}"
pass=0; fail=0
chk() { if [[ "$2" == "$3" ]]; then echo "  ✓ $1 ($3)"; pass=$((pass+1)); else echo "  ✗ $1 期望=$2 实得=$3"; fail=$((fail+1)); fi; }
settle() { # 让该设备的在途单收口，脚本可重复跑
  for id in $(curl -s "$BASE/api/校时单" | jq -r '.[] | select(.device_id=='"$1"' and .status=="在途") | .id'); do
    curl -s -XPOST "$BASE/api/校时单/$id/收口" >/dev/null || true
  done
}


echo "== 夹具：设备 1 开步进单 =="
settle 1
curl -s -XPATCH "$BASE/api/源钟/2" -H 'Content-Type: application/json' -d '{"offset_ms":1250}' >/dev/null
BEFORE=$(curl -s "$BASE/api/设备/1" | jq -r .local_ms)
TID=$(curl -s -XPOST "$BASE/api/校时单" -H 'Content-Type: application/json' \
  -d '{"device_id":1,"source_id":2,"mode":"步进"}' | jq -r .id)
echo "  before=$BEFORE ticket=#$TID"

echo "== 拨前口径先落一戳 =="
SID=$(curl -s -XPOST "$BASE/api/写戳" -H 'Content-Type: application/json' \
  -d '{"device_id":1,"capture":"拨前","payload":"半截前"}' | jq -r .id)
chk "戳取 before local" "$BEFORE" "$(curl -s "$BASE/api/写戳/$SID" | jq -r '.["写戳"].stamp_ms')"

echo "== 半截拨表（注入故障） =="
CODE=$(curl -s -o /tmp/half_step_body.$$ -w '%{http_code}' -XPOST "$BASE/api/拨表/$TID")
chk "拨表被拒/回退 (409)" "409" "$CODE"
echo "  回执: $(cat /tmp/half_step_body.$$ | jq -c . 2>/dev/null || cat /tmp/half_step_body.$$)"; rm -f /tmp/half_step_body.$$

echo "== 回退后读数 =="
chk "设备 local 回到冲突前水位" "$BEFORE" "$(curl -s "$BASE/api/设备/1" | jq -r .local_ms)"
chk "设备旁读 local"            "$BEFORE" "$(curl -s "$BASE/api/对读" | jq -r '.["设备旁读"][] | select(.["设备"]==1) | .["本地钟"]')"
chk "拨表轨最近行为失败"        "true"   "$(curl -s "$BASE/api/拨表" | jq -r '.[0].result | startswith("失败")')"
chk "写戳详情设备现读"          "$BEFORE" "$(curl -s "$BASE/api/写戳/$SID" | jq -r '.["设备"].local_ms')"
chk "写戳详情拨表为失败"        "true"   "$(curl -s "$BASE/api/写戳/$SID" | jq -r '.["拨表"].result | startswith("失败")')"
chk "拨前戳未被回改"            "$BEFORE" "$(curl -s "$BASE/api/写戳/$SID" | jq -r '.["写戳"].stamp_ms')"
chk "拨戳格：读数对齐 不一致"   "不一致" "$(curl -s "$BASE/api/对读" | jq -r '.["设备旁读"][] | select(.["设备"]==1) | .["读数对齐"]')"

echo
echo "结果: 通过 $pass，失败 $fail"
[[ $fail -eq 0 ]]
