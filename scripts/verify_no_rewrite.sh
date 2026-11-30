#!/usr/bin/env bash
# 拨成后旧戳禁回写脚本：拨前口径的戳在拨表落库后
#   * 写戳详情 stamp_ms 不变；
#   * 设备册/对读的现读已是 after；
#   * 拨戳格同屏对齐 before/after，结论仍「一致」；
#   * 审计行被直接 UPDATE 时被触发器拒绝。
# 用法: scripts/verify_no_rewrite.sh [BASE_URL] [DB_PATH]
set -euo pipefail
BASE="${1:-http://127.0.0.1:12400}"
DB="${2:-/data/timeslew.db}"
pass=0; fail=0
chk() { if [[ "$2" == "$3" ]]; then echo "  ✓ $1 ($3)"; pass=$((pass+1)); else echo "  ✗ $1 期望=$2 实得=$3"; fail=$((fail+1)); fi; }
settle() { # 让该设备的在途单收口，脚本可重复跑
  for id in $(curl -s "$BASE/api/校时单" | jq -r '.[] | select(.device_id=='"$1"' and .status=="在途") | .id'); do
    curl -s -XPOST "$BASE/api/校时单/$id/收口" >/dev/null || true
  done
}


echo "== 夹具：设备 2 开步进单并写拨前戳，再拨表 =="
settle 2
curl -s -XPATCH "$BASE/api/源钟/2" -H 'Content-Type: application/json' -d '{"offset_ms":700}' >/dev/null
BEFORE=$(curl -s "$BASE/api/设备/2" | jq -r .local_ms)
TID=$(curl -s -XPOST "$BASE/api/校时单" -H 'Content-Type: application/json' \
  -d '{"device_id":2,"source_id":2,"mode":"步进"}' | jq -r .id)
SID=$(curl -s -XPOST "$BASE/api/写戳" -H 'Content-Type: application/json' \
  -d '{"device_id":2,"capture":"拨前","payload":"拨成后查"}' | jq -r .id)
REC=$(curl -s -XPOST "$BASE/api/拨表/$TID")
AFTER=$(echo "$REC" | jq -r .after_ms)
echo "  before=$BEFORE after=$AFTER ticket=#$TID stamp=#$SID"

echo "== 拨成后：旧戳不回写 =="
D=$(curl -s "$BASE/api/写戳/$SID")
chk "戳 stamp_ms 仍为 before" "$BEFORE" "$(echo "$D" | jq -r '.["写戳"].stamp_ms')"
chk "戳捕获臂"                "拨前"   "$(echo "$D" | jq -r '.["写戳"].capture_arm')"
chk "同屏拨表 before"         "$BEFORE" "$(echo "$D" | jq -r '.["拨表"].before_ms')"
chk "同屏拨表 after"          "$AFTER"  "$(echo "$D" | jq -r '.["拨表"].after_ms')"
chk "口径复核"                "一致"   "$(echo "$D" | jq -r '.["口径复核"]["结论"]')"
chk "设备现读为 after"        "$AFTER"  "$(curl -s "$BASE/api/设备/2" | jq -r .local_ms)"
chk "对读拨戳格结论"          "一致"   "$(curl -s "$BASE/api/对读" | jq -r '.["拨戳格"][] | select(.["写戳"]=='"$SID"') | .["结论"]')"

echo "== 直接 UPDATE 审计行须被拒 =="
if command -v sqlite3 >/dev/null 2>&1 && [[ -f "$DB" ]]; then
  if sqlite3 "$DB" "UPDATE write_stamps SET stamp_ms=1 WHERE id=$SID;" 2>/tmp/norewrite.$$; then
    echo "  ✗ 触发器未拦住直接回写"; fail=$((fail+1))
  else
    if grep -q '禁回写' /tmp/norewrite.$$; then echo "  ✓ 触发器拒绝回写"; pass=$((pass+1)); else echo "  ✗ 回写被拒但原因不对: $(cat /tmp/norewrite.$$)"; fail=$((fail+1)); fi
  fi
  rm -f /tmp/norewrite.$$
else
  echo "  · 跳过直接 UPDATE 检查（无 sqlite3 或库路径不可见）"
fi
chk "事后戳仍为 before" "$BEFORE" "$(curl -s "$BASE/api/写戳/$SID" | jq -r '.["写戳"].stamp_ms')"

echo
echo "结果: 通过 $pass，失败 $fail"
[[ $fail -eq 0 ]]
