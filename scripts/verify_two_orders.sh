#!/usr/bin/env bash
# 拨戳两序对照：同一「拨表与写戳时间窗重叠」夹具，分别跑
#   A 拨先戳后（capture=拨后）  B 戳先拨后（capture=拨前）
# 两侧读数必须相反：A 的戳 == after_ms，B 的戳 == before local 且拨成后不回改。
#
# 用法: scripts/verify_two_orders.sh [BASE_URL]
set -euo pipefail
BASE="${1:-http://127.0.0.1:12400}"
pass=0; fail=0
chk() { if [[ "$2" == "$3" ]]; then echo "  ✓ $1 ($3)"; pass=$((pass+1)); else echo "  ✗ $1 期望=$2 实得=$3"; fail=$((fail+1)); fi; }
settle() { # 让该设备的在途单收口，脚本可重复跑
  for id in $(curl -s "$BASE/api/校时单" | jq -r '.[] | select(.device_id=='"$1"' and .status=="在途") | .id'); do
    curl -s -XPOST "$BASE/api/校时单/$id/收口" >/dev/null || true
  done
}


echo "== 夹具：设备 1 开步进单（源 2 偏移 +1250） =="
settle 1; settle 2
curl -s -XPATCH "$BASE/api/源钟/2" -H 'Content-Type: application/json' -d '{"offset_ms":1250}' >/dev/null
BEFORE=$(curl -s "$BASE/api/设备/1" | jq -r .local_ms)
TID=$(curl -s -XPOST "$BASE/api/校时单" -H 'Content-Type: application/json' \
  -d '{"device_id":1,"source_id":2,"mode":"步进"}' | jq -r .id)
AFTER=$(curl -s "$BASE/api/校时单" | jq -r '.[] | select(.id=='"$TID"') | .target_ms')
echo "  before=$BEFORE after=$AFTER ticket=#$TID"

echo "== A 拨先戳后 · 捕获拨后 =="
RECEIPT=$(curl -s -XPOST "$BASE/api/拨表/$TID")
r_after=$(echo "$RECEIPT" | jq -r .after_ms); r_before=$(echo "$RECEIPT" | jq -r .before_ms)
chk "拨表回执 before" "$BEFORE" "$r_before"
chk "拨表回执 after"  "$AFTER"  "$r_after"
SA=$(curl -s -XPOST "$BASE/api/写戳" -H 'Content-Type: application/json' \
  -d '{"device_id":1,"capture":"拨后","payload":"A-拨先戳后"}')
a_stamp=$(echo "$SA" | jq -r .stamp_ms); a_arm=$(echo "$SA" | jq -r .capture_arm)
chk "A 捕获臂" "拨后" "$a_arm"
chk "A stamp_ms == after_ms" "$AFTER" "$a_stamp"
AID=$(echo "$SA" | jq -r .id)

echo "== B 戳先拨后 · 捕获拨前（另起一单，设备 2） =="
curl -s -XPATCH "$BASE/api/源钟/2" -H 'Content-Type: application/json' -d '{"offset_ms":-640}' >/dev/null
B_BEFORE=$(curl -s "$BASE/api/设备/2" | jq -r .local_ms)
TID2=$(curl -s -XPOST "$BASE/api/校时单" -H 'Content-Type: application/json' \
  -d '{"device_id":2,"source_id":2,"mode":"步进"}' | jq -r .id)
SB=$(curl -s -XPOST "$BASE/api/写戳" -H 'Content-Type: application/json' \
  -d '{"device_id":2,"capture":"拨前","payload":"B-戳先拨后"}')
b_stamp=$(echo "$SB" | jq -r .stamp_ms); b_arm=$(echo "$SB" | jq -r .capture_arm)
BID=$(echo "$SB" | jq -r .id)
chk "B 捕获臂" "拨前" "$b_arm"
chk "B stamp_ms == before local" "$B_BEFORE" "$b_stamp"
REC2=$(curl -s -XPOST "$BASE/api/拨表/$TID2")
chk "B 拨表回执 before" "$B_BEFORE" "$(echo "$REC2" | jq -r .before_ms)"

echo "== B 拨成后旧戳不得回写 =="
b_after=$(curl -s "$BASE/api/写戳/$BID" | jq -r '.["写戳"].stamp_ms')
chk "B 戳仍为 before local" "$B_BEFORE" "$b_after"
chk "B 详情口径" "一致" "$(curl -s "$BASE/api/写戳/$BID" | jq -r '.["口径复核"]["结论"]')"

echo "== 两侧读数相反 =="
if [[ "$a_stamp" != "$b_stamp" ]]; then
  echo "  ✓ A($a_stamp) != B($b_stamp)"; pass=$((pass+1))
else
  echo "  ✗ 两侧读数相同，捕获臂串了口径"; fail=$((fail+1))
fi

echo "== 对读拨戳格互证 =="
for id in "$AID" "$BID"; do
  chk "拨戳格 #$id 结论" "一致" \
    "$(curl -s "$BASE/api/对读" | jq -r '.["拨戳格"][] | select(.["写戳"]=='"$id"') | .["结论"]')"
done

echo
echo "结果: 通过 $pass，失败 $fail"
[[ $fail -eq 0 ]]
