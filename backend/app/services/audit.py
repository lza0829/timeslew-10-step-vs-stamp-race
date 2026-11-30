from __future__ import annotations

# 读侧口径复核：拨戳格把一笔写戳的 stamp_ms 与拨表轨的 before/after 重新对一遍。
# 结论只认落库时冻结的 capture_arm；期望值优先用「同屏那张拨表回执」的水位，
# 戳内冻结快照只作对照——避免设备在「写戳」与「拨表」之间漂了之后还自证一致。

ARM_AFTER = "拨后"
ARM_BEFORE = "拨前"
ARM_SIDE = "旁读"


def stamp_verdict(stamp: dict, step: dict | None = None) -> dict:
    """返回该写戳的口径复核结论（供 /写戳/{id}、/校时单/{id}、/对读 拨戳格共用）。

    step 为同屏要对照的拨表回执行（可缺省）。给了就用它的 before/after 当期望，
    没给才退回审计行里冻结的 before_ms/after_ms。
    """
    arm = stamp.get("capture_arm")
    stamp_ms = stamp.get("stamp_ms")
    frozen_before = stamp.get("before_ms")
    frozen_after = stamp.get("after_ms")
    step_id = stamp.get("step_run_id")

    if arm == ARM_SIDE:
        return {
            "口径": "旁读（不属拨戳闸）",
            "捕获臂": arm,
            "结论": "旁读",
            "期望": None,
            "实测": stamp_ms,
            "拨表": step_id,
            "拨前": frozen_before,
            "拨后": frozen_after,
            "可复核": True,
            "说明": "显式旁读本地钟，不参与拨前/拨后判定",
        }

    if arm not in (ARM_AFTER, ARM_BEFORE):
        return {
            "口径": "未标口径",
            "捕获臂": arm,
            "结论": "缺口径",
            "期望": None,
            "实测": stamp_ms,
            "拨表": step_id,
            "拨前": frozen_before,
            "拨后": frozen_after,
            "可复核": False,
            "说明": "审计行缺 capture_arm，无法复核",
        }

    if arm == ARM_AFTER:
        frozen = frozen_after
        name = "拨后 after_ms"
    else:
        frozen = frozen_before
        name = "拨前 before_ms"

    step_before = step.get("before_ms") if step else None
    step_after = step.get("after_ms") if step else None
    expected = (step_after if arm == ARM_AFTER else step_before) if step else frozen
    expected_src = "拨表回执" if step else "戳内水位"

    drift = None
    if step and frozen is not None and expected is not None and frozen != expected:
        drift = f"戳内冻结水位 {frozen} 与同屏拨表水位 {expected} 不一致"

    if expected is None:
        verdict = "缺水位"
    elif stamp_ms == expected:
        verdict = "一致"
    else:
        verdict = "冲突"

    if verdict == "一致":
        note = drift
    elif verdict == "冲突":
        note = "stamp_ms 与所选捕获臂不符，属错账" + (f"；{drift}" if drift else "")
    else:
        note = "无可对照的拨表水位"

    return {
        "口径": f"捕获{name}",
        "捕获臂": arm,
        "结论": verdict,
        "期望": expected,
        "期望来源": expected_src,
        "实测": stamp_ms,
        "漂差ms": None if expected is None else stamp_ms - expected,
        "冻结水位": frozen,
        "拨表": step_id,
        "拨前": step_before if step else frozen_before,
        "拨后": step_after if step else frozen_after,
        "可复核": verdict == "一致",
        "说明": note,
    }
