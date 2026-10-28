# tmpfs 快照問題與待確認修訂

狀態：只完成根因診斷，尚未變更快照蒐集的安全流程。

## 已確認的事實

本輪真 HTTPS E2E 已完成 owner／另一 owner、文字及 v1 二進位 kernel buffer roundtrip、Python、檔案寫讀、登出／改密碼／generation／到期撤銷與實際停止，但最後 ZIP 缺檔，整體保留 FAIL。

新的 `network=none` 診斷容器證實：

- 容器程序在 tmpfs `/workspace` 內寫入測試檔，前後 SHA256 相同，檔案確實存在。
- 同一容器的 Docker archive 能讀到 rootfs 的 `/opt/runtime/probe.py`，證明 API 正常。
- Docker `get_archive('/workspace')` 在 running、paused 兩種狀態都只回傳空的 `workspace` 目錄。
- 這個 Engine／容器配置下，既有 Agent 的 archive 路徑無法捕捉 tmpfs 內容。單純延長等待、不檢查 ZIP、降低 readiness 或改普通 Volume 都不能算修復。

原始診斷證據仍保留於本次工作區 `work/ingress-implementation/tmpfs-archive-diagnosis.json`。
本次測試 Rental 已 ended，Docker 已確認停止；其測試 policy 已停用。原 GPU_RENT 資料庫未修改。

## 為何先停在這裡

既有流程用 Docker pause 取得一致狀態，再由 daemon archive、驗證、加密與上傳。
如果改成從執行中容器讀取，資料一致性與對不可信程序／路徑的防護要重新設計；這屬於快照安全流程變更，超出本輪已核准的 TCP 入口修訂。

## 建議的下一個方案：先做隔離原型與安全設計

沿用 tmpfs 硬配額、固定 UID、read-only rootfs、drop ALL、既有 seccomp、無 Host bind/socket、隔離網路。
研究以 Image 內固定、唯讀的 snapshot helper，透過既有 Docker exec 控制通道輸出有界封存。
helper 不接受任意路徑或命令、不取得 Host 權限；Host 不解開使用者 tar。

要先驗證的關鍵是「一致性」：Docker pause 也會暫停 exec helper，不能假裝 helper 能在整個容器 paused 時工作。
候選做法是 helper 在容器內以相同 UID 暫停其他使用者程序，取得穩定檔案視圖後立即恢復；
必須處理 PID 重用、fork、惡意 symlink、變更中檔案、helper 被殺、取消、timeout、資源上限與失敗後的實際停止。
這些只在全新 `network=none` 容器做原型，不直接加入租借路徑。

如果無法在現有權限下證明安全和一致性，回報阻擋；不增加 capability／Host mount、不取消隔離，也不把「盡力複製」說成一致快照。

原型通過後，另交付具體設計與測試，再整合：

| 預計涉及 | 目的 |
|---|---|
| Jupyter Image 內新的固定 helper | 有界、固定路徑、可證明一致性的蒐集 |
| Agent／watchdog 的快照呼叫 | 保留作業鎖、失敗拒絕、最後保存與物理停止順序 |
| archive validator／加密儲存／上傳 | 優先沿用；只有必要時改動並另加回歸 |
| Image／來源 Hash／審查／資格工具 | 新 helper 必須固定來源、重建、掃描、審查 |
| Docker live 與完整平台 E2E | tmpfs 真檔案必須出現在加密快照與最終 ZIP，不能只有容器內讀回 |

## 目前交付的保護

入口維持 loopback-only，Web／Jupyter 隔離保持。已知快照前置條件不合格，policy 不可開通；啟用檢查會要求可追溯的真 tmpfs 蒐集／ZIP roundtrip 證據，缺席時回 BLOCKED。

請確認下一步是：

1. 核准先進行上述「固定 helper 的隔離原型與安全設計」，維持現有所有權限限制，原型後再確認整合設計；或
2. 本輪先交付入口修訂、驗證報告與這個阻擋點，快照修訂另行處理。
