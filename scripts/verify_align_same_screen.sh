#!/usr/bin/env bash
# 对读拨戳格同屏脚本：把「拨表轨 after 回执 / 写戳 stamp_ms / 设备册现读 / 对读拨戳格」
# 四路读数摊在同一屏上，逐格断言它们指向同一个捕获口径。
# 用法: scripts/verify_align_same_screen.sh [BASE_URL]
set -euo pipefail
BASE="${1:-http://127.0.0.1:12400}"
pass=0; fail=0
chk() { if [[ "$2" == "$3" ]]; then echo "  ✓ $1 ($3)"; pass=$((pass+1)); else echo "  ✗ $1 期望=$2 实得=$3"; fail=$((fail+1)); fi; }
settle() { # 让该设备的在途单收口，脚本可重复跑
  for id in $(curl -s "$BASE/api/校时单" | jq -r '.[] | select(.device_id=='"$1"' and .status=="在途") | .id'); do
    curl -s -XPOST "$BASE/api/校时单/$id/收口" >/dev/null || true
  done
}


echo "== 夹具：设备 1 步进单，拨后臂写戳 =="
settle 1
curl -s -XPATCH "$BASE/api/源钟/2" -H 'Content-Type: application/json' -d '{"offset_ms":1250}' >/dev/null
TID=$(curl -s -XPOST "$BASE/api/校时单" -H 'Content-Type: application/json' \
  -d '{"device_id":1,"source_id":2,"mode":"步进"}' | jq -r .id)
REC=$(curl -s -XPOST "$BASE/api/拨表/$TID")
BEFORE=$(echo "$REC" | jq -r .before_ms)
AFTER=$(echo "$REC" | jq -r .after_ms)
SID=$(curl -s -XPOST "$BASE/api/写戳" -H 'Content-Type: application/json' \
  -d '{"device_id":1,"capture":"拨后","payload":"同屏"}' | jq -r .id)

echo "-- 同屏读数（写戳 #$SID / 拨表 #$TID） --"
curl -s "$BASE/api/写戳/$SID" | jq '{"写戳":.["写戳"], "拨表":.["拨表"], "设备现读":.["设备"].local_ms, "口径复核":.["口径复核"]}'
curl -s "$BASE/api/对读" | jq '[.["拨戳格"][] | select(.["写戳"]=='"$SID"')][0]'

STAMP=$(curl -s "$BASE/api/写戳/$SID" | jq -r '.["写戳"].stamp_ms')
DEV=$(curl -s "$BASE/api/设备/1" | jq -r .local_ms)
CELL=$(curl -s "$BASE/api/对读" | jq -c '[.["拨戳格"][] | select(.["写戳"]=='"$SID"')][0]')

echo "-- 断言 --"
chk "拨表回执 after"  "$AFTER"  "$(echo "$REC" | jq -r .after_ms)"
chk "写戳 stamp_ms"   "$AFTER"  "$STAMP"
chk "设备现读"        "$AFTER"  "$DEV"
chk "拨戳格 stamp_ms" "$AFTER"  "$(echo "$CELL" | jq -r .stamp_ms)"
chk "拨戳格 拨后after" "$AFTER" "$(echo "$CELL" | jq -r '.["拨后after"]')"
chk "拨戳格 拨前before" "$BEFORE" "$(echo "$CELL" | jq -r '.["拨前before"]')"
chk "拨戳格 结论"     "一致"    "$(echo "$CELL" | jq -r '.["结论"]')"
chk "详情 口径复核"   "一致"    "$(curl -s "$BASE/api/写戳/$SID" | jq -r '.["口径复核"]["结论"]')"

echo
echo "结果: 通过 $pass，失败 $fail"
[[ $fail -eq 0 ]]
