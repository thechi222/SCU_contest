# Phase 4：真實 HTTP CPU Docker 端到端報告

日期：2026-10-23，Asia/Taipei。

**最終真實 HTTP 驗證 6／6 通過；完整 Django suite 76／76 通過，沒有 skip。**正式 Agent、Scheduler、DockerExecutor、中央服務、模型、migration 與正式設定未修改；新增的是隔離設定、驗證工具、測試及說明。

本階段仍為 CPU smoke，不是 PyTorch、GPU 或 JupyterLab 工作環境。`GPU_ENABLE_DOCKER_REPORTS=False` 全程保持不變。測試不把預期的 ready 拒絕當成工作環境已開通。

## 真正執行過的驗證

| 情境 | 結果 | 真正執行的部分 |
|---|---|---|
| 認證、heartbeat、空 claim | 通過 | 真 HTTP：錯 token=403、正確 heartbeat=200、無工作 claim=204 |
| HTTP 登入／Rental → Scheduler → Docker → ready 拒絕 | 通過 | Cookie、CSRF、表單 POST、SQLite、Scheduler 子程序、Agent 子程序、Docker Engine、report HTTP 400→200 |
| 未修改的 `run_docker_agent` 指令 | 通過 | 真正 CLI 子程序完整啟動 Docker；指令 exit=1 且 Report returned 400 為預期安全拒絕；Rental=failed |
| 啟動期間容器程序退出 | 通過 | 真正 start 後對自己的新容器 kill，健康啟動失敗，攜帶 ID 並確認停止後回報；重跑不重建 |
| 停止錯誤、保留資源、重試與恢復 | 通過 | 注入無效 stop query，Engine 真回 500；Django Rental 留 stopping；下一筆 queued；再注入一次重試仍不放行；未修改 Agent 最後正常 stop |
| 重複 Agent 程序 | 通過 | 第一個 Agent 已透過 HTTP claim 後暫停；另外兩個 CLI 程序各拿 204；Scheduler 重跑不釋放設備；恢復後僅建一個容器 |
| 清理前獨立終止觀察 | 通過 | 共 7 次獨立 reload/inspect，6 個 Rental 容器皆 Running=False、exited；包含下一筆分配前的檢查 |
| 新增隔離與觀察單元測試 | 11／11 | 缺設定／marker／錯 namespace／相對路徑拒絕、不重用 DB、不建立正式 DB、不把 unhealthy-running 當終止、重新 inspect |
| 最終完整 Django suite | **76／76，63.642 秒** | 包含既有 3 個真實 Docker 整合測試、舊有 Fake/API/Scheduler 測試、新增 11 項測試 |
| `check --settings=config.http_e2e_settings` | 通過 | 0 issues |
| `makemigrations --check --dry-run --settings=config.http_e2e_settings` | 通過 | No changes detected |

最終 HTTP server 是另一個 OS 程序：PID `10796`、網址 `http://127.0.0.1:62923`，已在測試結束後關閉。該臨時網址現在不是服務入口。Scheduler 與未修改 Agent CLI 也透過 subprocess 啟動，並非在測試程序內直接呼叫分配函式。

最終 server 日誌實際記錄 62 個 HTTP 請求：200×44、302×7、204×5、403×1、400×5。沒有使用 Django test client 來代替這批請求；既有 3 個舊 Docker 整合測試仍使用 test client，兩者沒有混稱。

## 初輪失敗與未執行項目

初輪嘗試用 pause 製造 stop 失敗，**測試假設失敗**：Engine 27.2.0 接受了 stop，容器確實停止、Rental 正確 failed，故 runner 的「必須 stop 失敗」斷言失敗。該輪 4 組已通過、1 組測試假設失敗、重複 Agent 組尚未執行。沒有因此修改正式程式或放寬 ready 閘。

第二輪改用限定於測試 Agent 的 SDK HTTP 故障注入，6 組通過。獨立審查再指出，應在清理前另行 inspect，避免清理步驟遮蔽不完整的停止證據；已加 4 個先失敗再通過的測試與該觀察，最後完整重跑，6 組再度通過。

**停止故障的精確範圍：**正式 DockerExecutor 仍傳 timeout=10；只有測試 Agent 在 SDK 發出請求前，對已驗證所有權的容器把 stop query `t` 改為無效字串。Docker Engine 實際回 HTTP **500**、`strconv.Atoi ... invalid syntax`，由真實 SDK 產生 APIError。這是人工故障注入，不是 Engine 自然故障。Django ready 閘的 HTTP **400** 是不同的回應。

未執行：Docker Desktop 自然 crash／斷電、真實網路斷線或遺失回覆、長時間／大量並發壓測、OOM/PID 耗盡壓測、遠端 HTTPS、公網、GPU、CUDA、PyTorch、Jupyter。這次兩個重複 Agent 的真實並發是在 claim 層測試，不是繞過 claim 協定的直接 Docker create 壓力測試。

## 隔離、資料與容器保留

最終 DB：

```text
C:\Users\user\Documents\Codex\2026-10-22\gpu-rent-readme-simulation-md-gpu\work\http-phase4\runs\http-e2e-f4de652709fc4212a68c3df7904b53e4\http-e2e.sqlite3
```

只在這個新 DB 建立 `http-e2e-user`、Host ID 1、CPU placeholder GPUDevice ID 1 與 Rental 1～6。16 GB VRAM 欄位只是讓既有排程器接受 placeholder，沒有宣稱偵測到實體 GPU。

最終 namespace：`http-f4de652709fc4212a68c3df7904b53e4`。容器名為 `gpu-rent-<namespace>-<Rental ID>`，managed=true、namespace、rental-id、profile=cpu-smoke-v1 標籤均經檢查。容器健康、UID、CPU/記憶體/swap/PID、唯讀、capability、security options、network=none、無主機 port/mount/device 均有 inspect／容器內 HTTP probe 證據。

本次 3 輪 HTTP 測試共保留 16 個停止容器（初輪4＋第二輪6＋最終6），兩次完整 Django suite 另保留6個，合計22個。沒有 remove/prune/pull/build/retag，也沒有建立或刪除 Volume。每輪先記錄既有 Containers／Images／Volumes 清單，再確認原清單仍全部存在。完整 IDs 在 JSON 與 suite 日誌內。

正式 `C:\Users\user\Desktop\GPU_RENT\db.sqlite3` 的前後 SHA256：

```text
db18bbc225da11cccb6cd2e468e3b19c7e5bf60abde8bc69e4e7018d83256125
```

兩次數值一致；沒有對正式 DB 執行 migrate、flush 或 seed。測試 DB 及資料均保留在 work 供查核，交付 ZIP 不包含 DB、.venv、測試密碼或 token。

## Rental 完整狀態變化

| 最終測試 Rental | 狀態序列 | 關鍵證據 |
|---|---|---|
| 1：觀察完整流程 | queued → starting → failed | 真 healthy；Docker ready 400；stop＋failure report 200；清理前已 exited；重跑 No job |
| 2：原有 CLI | queued → starting → failed | 未修改指令 Report returned 400；清理前已 exited |
| 3：啟動期間退出 | queued → starting → failed | 真實 kill 後健康失敗；stopped=True；清理前已 exited；重跑不建立第二個 |
| 4：停止失敗 | queued → starting → stopping → stopping → failed | 兩次 Engine error 時均保留 GPU 與 ID；正常停止後獨立 inspect 已 exited |
| 5：等待下一筆 | queued → queued → starting → failed | Rental 4 stopping 時仍 queued；確認 4 停止後才獲分配；最後安全拒絕並停止 |
| 6：重複 Agent | queued → starting → starting → failed | claim ID 不變，其他兩個 Agent 都204；暫停領取階段0個容器，恢復後1個容器 |

因為沒有 ready，所有開始計時欄位 `started_at` 都是 None。停止成功後有 `ended_at`，狀態依既有服務規則為 failed；沒有錯改為 ended，也沒有刪除 assigned_gpu 外鍵。

## 修改的檔案

| 檔案 | 用途 |
|---|---|
| `config/http_e2e_settings.py` | 額外、明確 opt-in 的測試設定；只用 marker 內固定名稱的新 DB，ready 閘仍 False |
| `tools/http_e2e_support.py` | 新目錄、marker、DB 路徑保護、只讀 hash、獨立終止觀察 |
| `tools/run_http_e2e.py` | 啟動 server／子程序、真 HTTP 表單、流程斷言、狀態與日誌、自己的資源清理 |
| `tools/http_e2e_agent.py` | 沿用真 AgentWorker/HTTPAgentTransport/DockerExecutor 的觀察與故障 fixture；不提供正式 API 任意參數 |
| `tools/__init__.py` | 驗證工具 package |
| `gpu_hosts/test_http_e2e_safety.py` | 11 個隔離與獨立停止判斷的回歸測試 |
| `README_HTTP_E2E.md` | 初學者技術與函式說明、完整自動／手動 PowerShell 步驟 |
| `README_SIMULATION.md`、`README_DOCKER_CPU.md` | 連結新的 HTTP 階段，保留原有模擬／CPU 教學 |
| `docs/HTTP_E2E_PLAN.md`、本報告、`validation/http-e2e/*` | 計畫、審查決策、實際通過與失敗證據 |

正式 `config/settings.py`、`gpu_hosts/agent_worker.py`、`executors.py`、`services.py`、`run_docker_agent.py`、scheduler、models 與 migrations 都沒有修改。沒有重複開發既有執行器或工作協定。

## 技術與函式、手動重現

請依 [README_HTTP_E2E.md](README_HTTP_E2E.md) 操作。該文件逐一解釋 Django、SQLite、migration、Scheduler、Agent、heartbeat/claim/report、Docker Image/Container/Engine、namespace、ready 閘，以及正式與新增的主要函式；並提供：

1. 一行執行 `python tools/run_http_e2e.py` 的可重現驗證。
2. 用兩個 PowerShell 終端分開啟動 server、建立測試 Rental、執行 Scheduler 和 Agent 的逐步操作。
3. 如何讀 summary、HTTP 日誌、健康 inspect 及狀態序列。

## 進入 JupyterLab 自動部署前

- 固定、經審查的 CPU/GPU 工作映像與版本；包含真正 PyTorch/Jupyter，而非 smoke。
- 區分容器 running、HTTP healthy、工作環境可用；建立符合實際服務的 readiness 與逾時規則，再決定中央可接受的 runtime。
- 每租借 Jupyter 認證與密碼／token 管理、所有者授權、到期撤銷，不可開放未認證 notebook。
- 反向代理、WebSocket、路徑前綴、TLS 與本機到公開入口的安全設計。
- 工作檔案儲存、Volume 所有權、配額、保存／備份／清除政策；不可讓容器結束就丟失使用者資料。
- Agent 中斷、report 回覆遺失、逾時 claim、孤兒容器的對帳與操作規程；目前保守保留資源，不自動猜測釋放。
- NVIDIA 主機的 driver、Container Toolkit、GPU UUID/index/device_requests、CUDA、顯存隔離及釋放驗證。
- 惡意多租戶／容器逃逸、資源耗盡與長時間並發的安全與負載測試。

不要把 `GPU_ENABLE_DOCKER_REPORTS` 改 True 當成以上工作的替代方案。

## 證據連結與審查

- [最終摘要／狀態／清理前 inspect](validation/http-e2e/final/summary.json)
- [最終真實 Django HTTP 日誌](validation/http-e2e/final/django-http-server.log)
- [healthy 當下容器 inspect 與 HTTP report](validation/http-e2e/final/normal-agent.json)
- [停止故障的真實 Engine 500 與 Django report](validation/http-e2e/final/stop-agent.json)
- [最終完整 Django suite](validation/http-e2e/django-suite-final.log)
- [初輪 pause 假設失敗](validation/http-e2e/initial/failure.log)

獨立唯讀審查未發現 Critical/Important 正式程式缺陷。其停止證據建議經核對後提升為本次驗證必要條件，已補上 RED→GREEN 測試與最後全流程重跑；Engine 狀態碼用實際記錄校正。沒有尚未處理的審查阻擋項目。
