# 真實 HTTP → Scheduler → Agent → CPU Docker 驗證

這份說明接續 CPU DockerExecutor 階段。驗證工具會啟動**獨立的 Django HTTP Server 程序**，透過真正 TCP/HTTP 登入、建立 Rental，並使用 Scheduler 與 Host Agent 子程序。不是 Django test client。

正式的 Agent、Scheduler、DockerExecutor、`services.py`、models、migration 和 `config/settings.py` 全部沿用。`GPU_ENABLE_DOCKER_REPORTS=False` 固定不變；本階段預期 Docker ready 回報被拒絕，安全停止後 Rental 為 `failed`，不是 `ready`。

## 先理解各部分

| 技術 | 初學者可以這樣理解 | 這次做什麼 |
|---|---|---|
| Django HTTP Server | 接收網站和 Agent 請求的櫃台 | 只監聽 `127.0.0.1` 的臨時連接埠 |
| SQLite 資料庫 | 保存帳號、主機、訂單的檔案 | 每輪建立全新 `http-e2e.sqlite3`，不使用原 DB |
| migration | 建立／更新資料表的設計圖 | 只對新的測試 DB 建表 |
| Rental | 一筆租借訂單 | 保存 queued、starting、stopping、failed 等狀態 |
| Scheduler | 分配可用設備的派工員 | 沿用 `schedule_rentals` 指令分配 CPU placeholder |
| CPU placeholder GPUDevice | 為現有 GPU 排程介面準備的測試名牌 | 沒有實體 GPU，也沒有假裝 CUDA 可用 |
| Host Agent | 在主機端領工作、執行、回報的工作者 | 使用原有 AgentWorker／HTTPAgentTransport |
| heartbeat | 告訴中央「我還在線上」 | POST heartbeat 成功後主機才可被排程 |
| claim / claim UUID | 領取工作及防止重複領取的工作票 | 中央將工作交給一個 Agent；不重發 start |
| report | 工作結果回報 | 中央驗證 Host、工作票、操作及健康狀態 |
| Docker Image | 製作容器的固定模板 | 沿用 `gpu-rent/cpu-smoke:1`，不 pull/build/retag |
| Docker Container | 由模板建立的一個受限制程序環境 | 真正執行 CPU health server；沒有 PyTorch/Jupyter |
| DockerExecutor | 將平台工作翻譯成 Docker API 的轉接器 | 設定 allowlist、限制、標籤、健康與停止確認 |
| Docker Engine | 真正建立和執行容器的服務 | Windows 透過 Docker Desktop 的本機 named pipe 存取 |
| namespace / labels | 測試批次與租借的識別標籤 | 防止 Rental ID 相同時誤操作其他資料庫的容器 |
| ready 安全閘 | 尚未完成正式工作環境驗證前的限制 | Docker 的 healthy 回報仍回 HTTP 400 |
| 故障注入 | 主動製造可控制的錯誤，檢查保護流程 | 只作用本次測試程序及全新容器，不影響正式 Agent |

CPU 容器維持 0.5 CPU、256 MiB memory/swap、64 PIDs、非 root、唯讀 rootfs、drop ALL、no-new-privileges、runc、network=none，完全不發布主機 port。

## 一次跑完：Windows PowerShell

1. 啟動 Docker Desktop，確認是 Linux containers，進入桌面專案：

   ```powershell
   Set-Location C:\Users\user\Desktop\GPU_RENT
   .\.venv\Scripts\Activate.ps1
   docker version
   python -m pip install -r requirements-docker.txt
   docker image inspect gpu-rent/cpu-smoke:1 --format '{{.Id}}'
   ```

   已完成 CPU 階段的機器應有該映像；本工具不建置或替換映像。不存在時先依 `README_DOCKER_CPU.md` 建置自己確認過的 CPU smoke image，再回來執行。若 Activate 被執行原則阻擋，可使用 `.\.venv\Scripts\python.exe` 取代 `python`。

2. 明確執行跨程序 HTTP 驗證：

   ```powershell
   python tools/run_http_e2e.py
   ```

   工具會依序：

   - 在專案 `work/http-e2e-隨機UUID/` 建立新目錄與標記；已存在的資料庫不重用、不清空。
   - 對新 `http-e2e.sqlite3` migration，建立測試帳號、GPUHost 和一個 CPU placeholder GPUDevice。
   - 啟動 loopback、臨時 port、`--noreload` 的 Django server。
   - 經 HTTP 登入及提交 Rental 表單，呼叫獨立 Scheduler／Agent 程序，檢查 Docker。
   - 結束時只終止自己啟動的程序、停止自己新建的容器，保留 DB、日誌、JSON 與停止容器。

   全部通過時 exit code 是 0，最後會印出 `Evidence retained: ...`。測試耗時約數分鐘，依機器效能而異。

3. 查看證據，不需要重啟停止的容器：

   ```powershell
   # 換成剛才輸出的完整路徑
   $runDir = 'C:\Users\user\Desktop\GPU_RENT\work\http-e2e-請換成實際UUID'
   Get-Content -LiteralPath (Join-Path $runDir 'summary.json') -Raw
   Get-Content -LiteralPath (Join-Path $runDir 'django-http-server.log') -Tail 40
   $summary = Get-Content -LiteralPath (Join-Path $runDir 'summary.json') -Raw | ConvertFrom-Json
   docker ps -a --filter "label=gpu-rent.namespace=$($summary.namespace)"
   ```

   `summary.json` 記錄結果、狀態、container IDs、清理前的獨立終止檢查，以及原 DB 前後 hash。`normal-agent.json` 記錄 healthy 當下的 inspect 與容器內 HTTP probe；`stop-agent.json` 記錄故障注入及真正 Engine 錯誤。日誌不保存 Bearer token 或測試密碼。

4. 執行一般回歸測試：

   ```powershell
   python manage.py test --noinput
   ```

   這不會自動跑跨程序 HTTP 工具；原有 3 個 Docker 整合測試仍需設定 `GPU_RUN_DOCKER_TESTS=1` 才執行。Django 單元測試有自己的測試 DB，不會清除原 `db.sqlite3`。

如需把測試資料放在另一個目錄，可指定 `--runs-dir C:\某個專用測試目錄`。如從交付副本執行、仍要核對桌面 DB，使用 `--protected-db C:\Users\user\Desktop\GPU_RENT\db.sqlite3`；此參數只讀取 hash。

## 想分開手動操作各個程序

先跑過上述工具，取得保留的 **測試 run directory**。以下只重用這個測試 DB，不使用正式 DB。已結束的測試租借會保留。

在終端 A 設定：

```powershell
Set-Location C:\Users\user\Desktop\GPU_RENT
.\.venv\Scripts\Activate.ps1
$env:GPU_HTTP_E2E_RUN_DIR = '請貼上剛才保留的完整run directory'
$env:DJANGO_SETTINGS_MODULE = 'config.http_e2e_settings'
$env:DJANGO_SECRET_KEY = 'local-http-test-only-use-the-same-value-in-both-terminals'
$env:GPU_AGENT_TOKEN = '請自行產生一個長隨機測試token並在兩個終端使用相同值'
$env:GPU_AGENT_TOKENS = @{ '1' = $env:GPU_AGENT_TOKEN } | ConvertTo-Json -Compress
python manage.py runserver 127.0.0.1:8108 --noreload --settings=config.http_e2e_settings
```

在終端 B **設定相同的上述環境變數**，啟用相同 `.venv`，依序執行：

```powershell
# 心跳及無工作輪詢：預期 No job
python manage.py run_docker_agent --host-id 1 --base-url http://127.0.0.1:8108 --settings=config.http_e2e_settings

# 只在已指定的測試 DB 建立一筆 queued Rental；不修改正式租借
python manage.py shell --settings=config.http_e2e_settings -c "from django.contrib.auth import get_user_model; from rentals.models import Rental; u=get_user_model().objects.get(username='http-e2e-user'); r=Rental.objects.create(user=u); print(r.pk,r.status)"

python manage.py schedule_rentals --settings=config.http_e2e_settings
python manage.py run_docker_agent --host-id 1 --base-url http://127.0.0.1:8108 --settings=config.http_e2e_settings
```

最後一個指令預期顯示 `Report returned 400`：Docker 已健康啟動，但中央安全閘仍拒絕 ready；停止成功則 Rental 是 failed。這個 CommandError 是預期的拒絕結果，不能用修改安全閘來消除。再次執行 Agent 應是 `No job`。若停止失敗，Rental 應保持 stopping，後續 Agent 優先重試停止工作。

此手動小流程用 shell 建立訂單；完整自動驗證工具則真的經 HTTP 登入、CSRF cookie 與 Rental 表單建立訂單。若要手動用瀏覽器建立，請用測試設定執行 `python manage.py changepassword http-e2e-user --settings=config.http_e2e_settings`，自行設定測試密碼後登入 `http://127.0.0.1:8108/accounts/login/`。

操作結束後在終端 A 按 Ctrl+C。容器、Images、Volumes 與資料庫都不用刪除。請勿對既有資料執行 prune、flush 或刪除指令。

## 完整狀態變化與 HTTP 通訊

| 情境 | Rental 狀態 | 重點 |
|---|---|---|
| Docker healthy，但 ready 閘拒絕 | queued → starting → failed | report HTTP 400 後確認停止，補送 failure report HTTP 200 |
| 啟動期間程序退出 | queued → starting → failed | Docker 健康啟動失敗；攜帶 ID，確認已終止後才回報 stopped=True |
| 停止失敗及重試 | queued → starting → stopping → stopping → failed | 失敗與重試期間不釋放設備；正常 stop 且獨立 inspect 成功才重新分配 |
| 等待中的下一筆 | queued → queued → starting → failed | 前一筆 stopping 時仍 queued；只有確認前一容器停止才 starting |
| 重複 Agent | queued → starting → starting → failed | 第一個 claim 保持有效，其他 Agent 的 claim 回 204，最後只建立一個容器 |

這些 CPU 測試沒有 ready，因此結束狀態是 failed；`ended` 留給已真正 ready、開始計時的租借，不能把 CPU smoke 的 failed 改成 ended 來美化結果。GPU 釋放是 Scheduler 不再視為占用，並不是刪除 assigned_gpu 外鍵或設備資料。

Agent 每輪向 `/agent/hosts/1/heartbeat/`、`claim/`、`report/` POST JSON，帶 `Authorization: Bearer ...`。heartbeat=200、沒工作 claim=204、有工作 claim=200；成功報告仍須符合 runtime 安全限制。只有 loopback 可以 HTTP，遠端必須 HTTPS；本次沒有測遠端。

DockerExecutor 先查固定名稱與 managed/namespace/rental 標籤，再以固定本機 image ID 建立容器，start 並輪詢 health。重複呼叫沿用同一容器，不重新 start 已終止容器。stop 前驗證所有權，呼叫 Docker stop，再 inspect 確認終止。工具另在清理前獨立 inspect，防止測試清理掩蓋停止錯誤。

## 本次新增函式／工具

| 函式／工具 | 用途 |
|---|---|
| `create_run_directory` | 產生全新 UUID 目錄及標記；不重用或刪除舊 DB |
| `read_run_marker` | 驗證標記、run ID 與 namespace 對應，避免誤用已有部署 |
| `isolated_database` | 必須有絕對測試目錄，固定使用其內的 http-e2e.sqlite3；不退回正式 DB |
| `file_hash` | 只讀檔案，核對正式 DB 未變；不存在時不建立檔案 |
| `require_terminated` | 重新 inspect，獨立判斷 Running=False 與終止狀態 |
| `Verification.form/rental` | 透過 Cookie、CSRF、真 HTTP 登入及建立 Rental |
| `Verification.command/schedule` | 啟動實際 management command 子程序、檢查 exit code 與 DB 分配結果 |
| `Verification.agent/finish_agent` | 啟動獨立測試 Agent 程序並讀取其 HTTP／Docker 證據 |
| `Verification.state` | 從測試 DB 保存各階段 Rental 狀態 |
| `check_snapshot/check_rejection/observe_terminated` | 分別檢查健康與限制、中央拒絕，以及清理前停止證據 |
| `normal_trace/vanilla_command/startup_exit/stop_failure/duplicate_agents` | 五個流程情境；另有 HTTP 認證／心跳／空 claim 檢查，共六組 |
| `Verification.cleanup` | 只結束自己 Agent 程序，依所有權停止自己的新容器；沒有刪除 API |
| `TraceTransport.post` | 呼叫原有真 HTTP transport，同時記錄結果；hold claim 僅用於測試並發 |
| `http_e2e_agent.main` | 在獨立測試程序組合原有 AgentWorker 與 DockerExecutor，觀察或注入限定的故障 |
| `run_http_e2e.main` | 配置新 DB、啟動 server、執行情境、保留證據、核對既有資源 |

原有 `record_heartbeat`、`claim_next_job`、`report_job`、`allocate_gpu`、`AgentWorker.run_once/_start/_stop/_confirm_stop` 與 `DockerExecutor.start/status/stop/_lookup/_wait_healthy` 的說明見 `README_DOCKER_CPU.md`；這次沒有重新實作它們。

## 故障注入和驗證界線

- 啟動失敗：先真正啟動本次新容器，再對確認所有權的容器 kill，讓啟動健康檢查看到真實 exited；不等於測過 daemon 自己的 start API 故障。
- 停止失敗：測試 Agent 在 SDK HTTP 邊界將 stop query 的 timeout 設成無效字串。Engine 27.2.0 實際回 HTTP **500**（整數解析錯誤）；正式 Executor 仍使用 timeout=10。中央 ready 拒絕是另一個 HTTP **400**。這是人工故障注入，不是宣稱 Engine 自然故障。
- 初輪嘗試 pause 容器以製造停止失敗，但 Engine 接受 stop，因此該測試假設失敗；已保留初輪失敗日誌，沒有放寬正式安全條件。
- 沒有測 Docker Desktop crash、斷電、網路中斷、惡意多租戶隔離、OOM/PID 耗盡、長時間壓測、公網 TLS 或真實 NVIDIA GPU。
- CPU smoke 仍沒有 PyTorch/JupyterLab。進入 Jupyter 部署前，須定義固定工作映像及服務 readiness、每租借認證、使用者授權、代理/WebSocket/TLS、資料保存與清理政策、斷線／失聯對帳，以及 GPU 硬體驗證。不能直接把 ready 閘改 True。

實測數字、初輪失敗與最終證據見 `PHASE4_HTTP_E2E_REPORT.md`。
