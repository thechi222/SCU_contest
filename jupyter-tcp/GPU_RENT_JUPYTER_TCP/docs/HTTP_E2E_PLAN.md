# 真實 HTTP CPU Docker 驗證計畫（2026-10-23）

既有 Scheduler、HTTPAgentTransport、AgentWorker、DockerExecutor、services.py 與 ready 閘均沿用。只新增隔離設定、驗證工具、隔離安全測試及文件，發現缺陷才改正式程式。

- [x] 隔離安全測試先失敗，再新增獨立設定：新 run directory、固定測試 DB 檔名、marker 驗證，禁止退回原 db.sqlite3。
- [x] 啟動獨立 Django runserver（loopback、noreload），Scheduler / Agent 子程序共用測試 DB，登入與建立 Rental 亦使用真正 HTTP。
- [x] 正常 smoke + ready 被拒：健康、名稱、labels、限制；停止後 failed；重跑 No job。
- [x] 真實啟動期間 kill 自己的新容器，使健康啟動失敗，確認停止後才 failed。
- [x] 停止失敗：初輪 pause 假設不成立（Engine 接受 stop），改於測試程序在 SDK HTTP 邊界將 stop query 的 t 設為無效字串，取得 Engine 真正的錯誤（此機 27.2.0 回 HTTP 500 integer parsing error）。確認 stopping、後續租借 queued、重試無重複，再以未修改 Agent 指令完成正常 stop。這是故障注入，不宣稱自然 daemon 故障。
- [x] 重複 Agent：第一個 Agent 在已透過 HTTP claim 後暫停，其他程序輪詢拿到 204，不建容器、不釋放資源；恢復後僅建一個容器。
- [x] 完整測試、獨立檢查、原 DB hash 與既有 Docker inventories 保留核對；提供初學者說明和 PowerShell 重現步驟。

不開 Jupyter、公網、不刪容器/Image/Volume/DB；測試容器只停止並保留。故障工具只作用於本次全新 namespace，正式 Agent 不新增任意執行參數。HTTP log 不記錄 Authorization 或測試密碼。

## 驗證與決策

- 最終 HTTP 6/6，完整 Django suite 76/76；11 個新增隔離／終止觀察測試皆先有失敗證據再通過。
- 初輪 pause→stop 失敗的假設被實測否定；改用測試程序的 SDK HTTP 邊界故障，正式程式不改。
- 審查提出的清理前獨立終止觀察屬本任務「停止後才釋放」的必要證據，因此補成獨立斷言、增加4個回歸測試並重跑全流程，而非只相信 Agent 自己的成功報告。
- 沒有修改核心功能、放寬安全閘或自動刪除資源。自然 daemon 故障、跨遠端網路及 GPU/Jupyter 仍明確列為未測範圍。
