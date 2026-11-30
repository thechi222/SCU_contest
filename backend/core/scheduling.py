from django.conf import settings
from django.utils import timezone

from core import rentals, retention, services, usage

_last_rollup = None   # 排程器為單一行程,用量彙整不需每秒重算
_last_purge = None


def sweep() -> dict:
    """由 run_scheduler 每秒呼叫一次,可重複執行:

      - 租約逾時的 attempt:結束該次執行,工作重新排隊或標記失敗
      - 心跳中斷的節點:視為未開放接單
      - 逾時或到期的互動式租借:退回佇列、標記失敗或結束
      - 每 USAGE_ROLLUP_SECONDS 一次:重算當日用量彙整並清除逾期取樣
      - 每 FILE_PURGE_SECONDS 一次:清除超過保存期限的上傳檔與成果
    """
    global _last_rollup, _last_purge
    result = {
        "expired_attempts": services.expire_leases(),
        "offline_nodes": services.mark_offline_nodes(),
        "expired_rentals": rentals.expire_rentals(),
    }

    now = timezone.now()
    if _last_rollup is None or (now - _last_rollup).total_seconds() >= settings.USAGE_ROLLUP_SECONDS:
        _last_rollup = now
        result["usage_rows"] = usage.roll_up()
        result["pruned_samples"] = usage.prune_samples(now=now)
    if _last_purge is None or (now - _last_purge).total_seconds() >= settings.FILE_PURGE_SECONDS:
        _last_purge = now
        result["purged_files"] = retention.purge_expired_files(now=now)
    return result
