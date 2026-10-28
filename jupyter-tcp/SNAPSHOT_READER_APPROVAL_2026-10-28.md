# 跨容器 reader 原型授權紀錄

2026-10-28（Asia/Taipei），使用者對具體提案 [SNAPSHOT_NEXT_DESIGN_2026-10-28.md](SNAPSHOT_NEXT_DESIGN_2026-10-28.md) 明確回覆：**「核准下一個隔離原型」**。

本次授權僅新增診斷 reader 的 `pid_mode=container:<精確診斷runtime ID>`；network none、UID65532、drop ALL、原seccomp、read-only rootfs、無Host mount／Volume／Docker socket／Port，以及固定資源限制繼續。若需root或額外capability才可讀，回BLOCKED，不自行追加權限。

不授權正式collector／Image整合、不產生snapshot qualification、不解除guard或啟用policy、不改原DB或入口網路、不刪任何Docker資源／證據。所有本次診斷容器最終須核對身分後停止並保留。

原提案的「未核准、NOT RUN」描述提出時的狀態；本紀錄是其後的新核准，不把核准當作實驗已成功。實際結果另出新報告，第一輪同UID原型及其反例保留不動。
