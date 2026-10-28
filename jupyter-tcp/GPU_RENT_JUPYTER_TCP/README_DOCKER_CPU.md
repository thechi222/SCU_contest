# Phase 4：CPU DockerExecutor

這階段實作真正的容器建立、查詢、健康確認與停止，供本機驗證 Docker 生命週期及租借安全流程。沒有啟動 JupyterLab，也沒有開放外部連線。

後續新增的「獨立 Django Server／Scheduler／Agent 程序、真 HTTP」驗證見 [README_HTTP_E2E.md](README_HTTP_E2E.md)。本文件後文的 test client 限制描述的是 CPU 初階測試；新增階段另保存跨程序 HTTP 證據，安全閘仍關閉。

`Rental.framework=pytorch` 沿用既有資料欄位，但 Docker 目前執行的是 **CPU smoke 健康檢查映像，不包含 PyTorch 或 Jupyter**。沒有把 smoke 成功視為 GPU 或使用者工作環境已就緒。

## 安全邊界與固定值

| 項目 | 行為 |
|---|---|
| 映像 allowlist | 程式碼固定 `pytorch → gpu-rent/cpu-smoke:1`；建立前解析本機 immutable image ID；不自動 pull |
| 可設定內容 | 管理員只設定穩定的 `GPU_DOCKER_NAMESPACE`，不接受租借者傳 image、command、環境變數、port、volume 或 Docker kwargs |
| CPU | `NanoCpus=500000000`，相當於 0.5 CPU |
| Memory / MemorySwap | 兩者皆 268435456 bytes（256 MiB），不額外允許 swap |
| PIDs | 64 |
| 身分/權限 | UID/GID `65532:65532`、非 privileged、drop ALL capabilities、no-new-privileges、runc、init |
| 檔案系統 | 唯讀 root filesystem；僅 `/tmp` 為 16 MiB、noexec/nosuid/nodev 的 tmpfs；沒有 host mount、Volume、Docker socket 或 device |
| 網路 | `network_mode=none`；服務僅綁容器內 `127.0.0.1:8080`；沒有任何 host port publishing，也沒有 host URL |
| 重啟/刪除 | restart=no、auto_remove=False；停止後保留容器；程式沒有 prune/remove 邏輯 |
| 日誌 | json-file，每檔 1 MiB、最多 2 檔 |
| Docker daemon | 僅本機 Unix socket / Windows named pipe，僅 Linux containers；拒絕遠端 TCP DOCKER_HOST |
| 中央端 | `GPU_ENABLE_DOCKER_REPORTS=False` 保持不變；Docker healthy 回報仍不能直接變 `ready` |

部署 namespace 必須針對「同一資料庫＋同一 Agent 主機」固定且唯一。不可讓兩份資料庫以相同 namespace 共用同一 daemon；也不要在同一 Host ID 混用 Fake Agent 與 Docker Agent。Docker socket 與本機 allowlist 映像由可信任的主機管理員管理；具有 Docker 管理權限的人可控制整台主機，標籤不是對抗該管理員的防護。

不發布 port 也避開本機現有 Docker Engine 27.2.0 的 localhost publishing 已知限制。這些限制不等於完整的惡意多租戶 sandbox；容器逃逸、映像供應鏈、額外網路隔離及生產部署仍須另行審查。

## 核心函式

| 檔案／函式 | 作用 |
|---|---|
| `executors.ContainerState` | 回傳 container ID、image 與 healthy；healthy 不等於 stopped |
| `executors.ContainerStartError` | 啟動失敗時攜帶已知、待停止的 container ID；沒有 ID 時保持結果不確定 |
| `FakeExecutor.start/status/stop/_check_owned` | 原有可重現的模擬實作，以 `fake-rental-ID` 辨識租借，不接觸 Docker |
| `DockerExecutor.__init__` | 檢查 namespace、本機 daemon endpoint、Linux containers；懶載入可選的 Docker SDK |
| `DockerExecutor._rental_id/_name/_labels` | 驗證正整數 Rental ID，產生固定名稱與部署＋Rental 所有權標籤 |
| `DockerExecutor._check_owned` | 比對 managed、namespace、Rental ID 標籤與固定名稱；拒絕其他租借的容器 |
| `DockerExecutor._lookup` | 使用完整 64 字元 ID；若啟動結果不確定且 ID 空白，依固定名稱復原；找不到時還要查同租借標籤，避免錯認已停止 |
| `DockerExecutor._state` | 從 inspect 的 Running/Status/Health 判斷健康；缺少健康資料不視為成功 |
| `DockerExecutor._wait_healthy` | 最多等待 15 秒，重查所有權及 Docker healthcheck；exited/dead/unhealthy 或 timeout 皆失敗 |
| `DockerExecutor.start` | 固定 allowlist→本機 image ID→既有容器檢查→受限 create→start→健康確認；409 衝突沿用勝出容器，timeout 嘗試復原 ID；已停止容器不重啟 |
| `DockerExecutor.status` | 僅讀取該租借容器；不存在必須有 daemon 的成功查詢作證，斷線不能當作不存在 |
| `DockerExecutor.stop` | 驗證所有權後停止，重新 inspect 確認 Running=False 且為 created/exited/dead；不以 unhealthy 取代停止確認、不刪除容器 |
| `DockerExecutor.close` | 只關閉自己建立的 SDK client；不停止／刪除容器 |
| `HTTPAgentTransport.post` | 呼叫具 Bearer token 的 API；HTTP 400/403/409 等回傳 status 交由 Worker 處理；網路錯誤維持不確定結果 |
| `AgentWorker.run_once` | heartbeat→claim→執行→report；明確的 4xx 啟動拒絕會停止並補送失敗回報；5xx／遺失回覆保留狀態待對帳 |
| `AgentWorker._start` | 啟動並再查健康；保留部分啟動失敗的 ID，嘗試確認停止後再回報 |
| `AgentWorker._confirm_stop` | 呼叫 Executor 的「停止必須已確認」合約，再查 status；任一錯誤均回傳停止未確認 |
| `AgentWorker._stop` | 執行停止工作；失敗回報不釋放租借資源 |
| `run_docker_agent.Command.handle` | 驗證 token/transport、建立 Executor、單次輪詢，最後關閉 SDK client |
| `HealthHandler.do_GET` | 只提供 `/health` JSON，其他路徑回 404，沒有 notebook、shell 或上傳功能 |

既有 `gpu_hosts/services.py` 沒有修改：`record_heartbeat` 更新主機；`host_is_available` 檢查共享與心跳；`claim_next_job` 用短交易、claim UUID 與停止優先策略領工作；`report_job` 驗證 Host/claim/status 並套用結果。`allocate_gpu` 與 `mark_expired_rentals` 也維持原有分配／到期流程與資料庫唯一限制。

## Fake 與 Docker 的差別

| | FakeExecutor | DockerExecutor |
|---|---|---|
| 資源 | 不建立程序 | 真正的 Linux CPU 容器 |
| 依賴 | Django 即可 | 可選 Docker SDK、本機 daemon、已建置 allowlist 映像 |
| ID／狀態 | 決定性模擬 ID／程序內停止紀錄 | Docker 全長 ID、固定名稱、持久標籤、即時 inspect |
| 映像 | `GPU_ALLOWED_IMAGES` 模擬設定 | 程式碼固定 allowlist，使用本機 image ID 建立 |
| 健康 | 模擬 | 容器內 HTTP probe，由 Docker HEALTHCHECK 確認 |
| 重試／停止 | 模擬正常或故意失敗 | create 名稱衝突保護、部分啟動 ID 復原、真實停止確認 |
| 中央 ready | 模擬健康可通過 | 仍預設拒絕；CPU smoke 不代表 GPU/Jupyter ready |

## Rental 到容器的資料流程

```mermaid
sequenceDiagram
    participant U as 已登入使用者
    participant D as Django / Rental DB
    participant S as Scheduler
    participant A as AgentWorker
    participant X as DockerExecutor
    participant C as 本機 Docker daemon
    U->>D: POST /rentals/ (framework, VRAM, duration)
    D->>D: 建立 queued
    S->>D: 配給可用 GPUDevice，轉 starting
    A->>D: heartbeat + claim
    D-->>A: rental_id, claim_id, framework, gpu_index
    A->>X: start(rental_id, framework, gpu_index)
    X->>C: 固定名稱/標籤查詢，受限 create + start
    C-->>X: ID + inspect / healthcheck
    X-->>A: ContainerState(healthy=True)
    A->>D: docker healthy success report
    D-->>A: 400（Docker ready 安全閘仍關閉）
    A->>X: stop + status 確認
    A->>D: failed start report + stopped 結果
    D->>D: 已確認停止→failed；未確認→stopping 保留資源
```

CPU 模式不使用 `gpu_index`，但保留介面參數並驗證格式。排程器仍需要既有 GPUHost/GPUDevice 記錄：可在**獨立測試資料庫**使用 CPU placeholder，這只是測試既有排程介面，不代表偵測到實體 GPU。沒有新增 CPU 租借資料模型。

失敗處理：create 回覆遺失時依固定名稱找回 ID，不重複 create；啟動失敗或明確回報拒絕後嘗試停止。只有停止確認才能釋放資源；否則 `stopping`，下輪 stop claim 重試。若 report 的網路結果未知或回 5xx，可能已提交，Agent 不猜測是否成功，也不擅自停止可能已 ready 的容器，保留 claim／資源給人工對帳。沒有自動重新發出 start claim。

## Windows 逐步驗證

1. 啟動 Docker Desktop，切換 **Linux containers**。在 PowerShell 進入桌面專案並啟用既有環境：

   ```powershell
   Set-Location C:\Users\user\Desktop\GPU_RENT
   .\.venv\Scripts\Activate.ps1
   docker version
   python --version
   python -m pip install -r requirements-docker.txt
   ```

   若執行原則阻止 Activate，直接使用 `.\.venv\Scripts\python.exe` 取代 `python`。Docker Desktop 的 CLI context 不由 SDK 自動套用；這裡使用本機預設 named pipe，或 `DOCKER_HOST=npipe:////./pipe/dockerDesktopLinuxEngine`。不要設定 TCP daemon。

2. 確認 allowlist tag 沒有指向自己的既有映像，再由專案提供的固定 Dockerfile 建置：

   ```powershell
   docker image inspect gpu-rent/cpu-smoke:1
   docker build --tag gpu-rent/cpu-smoke:1 docker/cpu-smoke
   ```

   第一次 inspect 顯示 `No such image` 是正常的。若已存在，先確認那是本專案的 smoke image；不要任意覆寫自己的其他映像。本次無需 migration，也不需刪除資料庫。

3. 執行既有與新增的無 daemon 單元測試、Django 檢查：

   ```powershell
   python manage.py check
   python manage.py test --noinput
   python manage.py makemigrations --check --dry-run
   ```

   沒有安裝 SDK 時，Fake 測試仍可執行，Docker SDK 單元測試會明確 skip。預設完整 suite 也會跳過 3 個需要明確 opt-in 的真實 Docker 測試。Django 測試使用獨立測試資料庫。

4. 明確開啟並執行真實 Docker 整合測試：

   ```powershell
   $env:GPU_RUN_DOCKER_TESTS = '1'
   python manage.py test gpu_hosts.test_docker_integration --noinput -v 2
   Remove-Item Env:GPU_RUN_DOCKER_TESTS
   ```

   這會建立 3 個全新、隨機 `it-...` namespace 的容器，測試後只停止自己建立的容器，**不刪除**。輸出會列出保留的 container ID。opt-in 後 daemon 或映像不可用會失敗，不會以 skip 假裝通過。第三項測試只注入一次停止 API 失敗；建立、健康、租借保留與後續停止都使用真實 Docker。

5. 查看測試留下的容器與限制（將 ID 換成測試輸出）：

   ```powershell
   docker ps -a --filter label=gpu-rent.managed=true
   docker inspect <container-id> --format '{{json .HostConfig}}'
   docker inspect <container-id> --format '{{json .Config.Labels}}'
   docker inspect <container-id> --format '{{json .State}}'
   ```

   預期最後是 exited、NetworkMode=none、無 PortBindings。沒有 localhost 網頁可開，因為不發布主機連接埠。整合測試已用 `exec_run` 在執行中的容器內讀取 `/health` 並檢查 UID=65532；不需要手動重啟停止的容器。請勿對既有容器／Volume 執行 prune 或清除命令。

6. 若要手動測 HTTP Agent，使用 [README_SIMULATION.md](README_SIMULATION.md) 的登入／Host/token 設定。請使用獨立測試專案及資料庫，設定唯一且固定的 namespace，先讓 Agent 心跳、建立 Rental，再排程與輪詢：

   ```powershell
   $env:GPU_DOCKER_NAMESPACE = 'my-cpu-dev-host1'
   # GPU_AGENT_TOKEN 應與中央端 GPU_AGENT_TOKENS 的 Host ID 值一致。
   python manage.py run_docker_agent --host-id 1 --base-url http://127.0.0.1:8000
   # 在網站建立一筆 Rental 後：
   python manage.py schedule_rentals
   python manage.py run_docker_agent --host-id 1 --base-url http://127.0.0.1:8000
   ```

   Django 伺服器仍只綁 `127.0.0.1:8000`。第一次無工作時輸出 `No job`。啟動工作完成後，中央拒絕 Docker ready，指令會顯示 `Report returned 400`；這是本階段預期的安全拒絕。停止成功則 Rental 變 failed，停止失敗則 stopping，重跑 Docker Agent 處理停止工作。**不要把 GPU_ENABLE_DOCKER_REPORTS 改 True 來消除這個錯誤。**

## 測試範圍與尚未驗證

本次實際執行結果、環境與保留容器 ID 見 [PHASE4_CPU_TEST_REPORT.md](PHASE4_CPU_TEST_REPORT.md)。真實 Docker 測試的中央 API 使用 Django test client（在程序內執行驗證、claim、report），不是外部 HTTP server；HTTPError 路徑另有傳輸層單元測試。未把這些測試宣稱為實際跨程序 HTTP 或瀏覽器 E2E。

需要 NVIDIA 主機後續驗證：NVIDIA driver / Container Toolkit、device_requests 與 GPU UUID/index 分配、nvidia-smi 與 VRAM、CUDA/PyTorch 健康、GPU 併發隔離與容器結束後顯存釋放。GPU image allowlist、真正的工作環境 readiness 與驗證也尚未實作。

Jupyter 認證、授權、反向代理、WebSocket、TLS 與公開入口屬獨立後續工作；本階段既未實作也未測試。真實 Docker 多程序同時 create 的壓力／daemon crash 測試尚未執行；409、create 回覆遺失、健康逾時與 stop API 失敗由單元測試覆蓋。

參考：[Docker SDK container API](https://docker-py.readthedocs.io/en/stable/containers.html)、[Docker port publishing 與舊版 localhost 限制](https://docs.docker.com/engine/network/port-publishing/)。
