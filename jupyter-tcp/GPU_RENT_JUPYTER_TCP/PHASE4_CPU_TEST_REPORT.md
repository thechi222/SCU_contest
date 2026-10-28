# Phase 4 CPU DockerExecutor 實測報告

日期：2026-10-22（Asia/Taipei）。開發與驗證以桌面 `C:\Users\user\Desktop\GPU_RENT` 原始碼為基礎，先在交付副本驗證，再只同步新增／修改的程式碼與文件。沒有複製或遷移既有資料庫。

## 修改檔案與原因

| 檔案 | 原因 |
|---|---|
| `gpu_hosts/executors.py` | 保留 FakeExecutor，新增固定 CPU profile、SDK 操作、所有權／冪等保護與部分啟動失敗 ID |
| `gpu_hosts/agent_worker.py` | HTTPError 回傳 status；明確拒絕啟動後確認停止並補送失敗報告；保留部分啟動 ID；5xx／傳輸結果未知保持資源 |
| `config/settings.py` | 僅增加部署 namespace 設定；Docker ready 閘仍 False |
| `gpu_hosts/management/commands/run_docker_agent.py` | 新增單次真實 CPU Docker Agent 指令，不接受任意執行參數 |
| `gpu_hosts/test_docker_executor.py` | 21 個無 daemon 單元測試：限制、allowlist、所有權、完整 ID、重複建立、timeout、啟停失敗與結果不確定 |
| `gpu_hosts/test_agent_failures.py` | 9 個 HTTP／Agent／DB 流程回歸測試 |
| `gpu_hosts/test_docker_command.py` | 3 個 token、transport 及 client 關閉測試 |
| `gpu_hosts/test_docker_integration.py` | 3 個明確 opt-in 的真實 Docker 整合測試，保留停止容器 |
| `docker/cpu-smoke/Dockerfile`、`health_server.py` | 最小 CPU 健康服務，非 root，僅容器 loopback，不含 Jupyter/PyTorch |
| `requirements-docker.txt` | 可選 Docker SDK 7.1.0；既有 Fake 不需安裝 |
| `README_SIMULATION.md` | 保留模擬教學，更新真實 CPU 邊界及說明連結 |
| `README_DOCKER_CPU.md` | 核心函式、比較、資料流程、Windows 步驟、NVIDIA 後續工作 |
| `docs/CPU_DOCKER_PLAN.md`、本報告、`validation/*.log` | 設計與實際驗證證據 |

`gpu_hosts/services.py`、Rental/GPUHost/GPUDevice models、migrations、scheduler/reaper、網站與 Lab 授權規則未修改。沒有新增 schema migration。

## 實際執行

| 驗證 | 實際結果 |
|---|---|
| 原始專案的完整測試基線（副本） | 29/29 通過 |
| 最終完整 Django suite，安裝 SDK 且 GPU_RUN_DOCKER_TESTS=1 | **65/65 通過，沒有 skip，46.246 秒** |
| 最終完整 Django suite，未安裝 SDK | **41 通過、24 skip、0 失敗**，28.221 秒；21 Docker SDK 單元測試與 3 整合測試明確 skip |
| `python manage.py check` | 0 issues |
| `python manage.py makemigrations --check --dry-run` | No changes detected |
| CPU smoke image build | 成功；image ID `sha256:665f055c20f54a1e92affc76b596636bcb5a113f362a8bb4ade5f87101f2385f` |
| 初輪真實 Docker integration suite | 3/3 通過，20.601 秒；最後完整 suite 再次執行這 3 項 |
| 獨立程式碼審查 | 唯讀，未重跑測試；沒有 Critical/Important，1 個 Minor 測試覆蓋建議 |

環境：Windows、Python 3.12.7、Django 5.2.18、Docker SDK 7.1.0、Docker Desktop 4.34.2／Linux Engine 27.2.0 amd64。測試依賴安裝在這次聊天的 `work/docker-deps` 隔離目錄，使用桌面既有 `.venv` 的 Python；沒有自動安裝到該 `.venv`。Windows 使用者重新驗證時可依 README 安裝 `requirements-docker.txt` 到自己的環境。

最終 [完整測試輸出](validation/suite-docker-final.log) 與 [未安裝 SDK 的輸出](validation/suite-no-sdk-final.log) 隨原始碼提供。原有的安全負面測試會輸出 Forbidden；SQLite 競爭測試可能輸出已處理的 lock/deferred 訊息，均不是未通過的測試。

## 真實 Docker 測到了什麼

1. 真正 create/start/health/inspect/stop；檢查 CPU、memory、swap、PID 限制、非 root UID、read-only、capabilities、security options、runc、無 host ports/mounts/devices，並從執行中的容器內讀取 HTTP health JSON。
2. 新 Executor 程序物件沿用同一 ID；其他 Rental ID 無法停止；停止可重複呼叫；停止後容器仍可 inspect。
3. 真正的 Django Rental 表單 POST → queued → scheduler → starting → claim → Docker healthy；中央預設拒絕 ready → 停止 → failed。
4. 同樣的流程注入一次停止失敗，確認 stopping、ID 與資源保留；下一輪 claim 使用真實 Docker 停止，然後 failed。**失敗由測試注入，沒有故障注入或破壞 Docker daemon。**

中央 API 使用 Django test client 執行原有認證／交易／claim/report，沒有啟動外部 HTTP server；HTTPError 以傳輸層單元測試驗證。沒有宣稱完成跨程序 HTTP、瀏覽器或公網測試。

## 保留的測試容器

兩次真實測試共建立 6 個容器，均停止並保留，沒有 remove/prune：

| 輪次 | Container ID（完整） |
|---|---|
| 初輪 | `20f3e0b73925df8d239a82769228c67f14af28d25bcf70e61fd1a1c3e2b4f9c1` |
| 初輪 | `e659852a415df69f6b391f15751aad031139c70f7261d31b0636c2ab1ebb5d23` |
| 初輪 | `cd1e2626ad54629d77e0a4e07e0e344883ba0a18c8e60ab06ccf896a9c2bb559` |
| 最終 | `5d43d34b454b1b445baa83238f4deb5dfe65073f4c0f9ecefd8e3defb954812c` |
| 最終 | `07f215ee27b759ab715e6bd2a45afeac6e185c381b9c8ac7d090035b135b66e5` |
| 最終 | `7d32d70a96a67d21ef159a513775cff0595bc11f72edec5858f32c9691e2d42b` |

## 限制與後續驗證

- 本階段為 CPU Docker 生命週期，不是實際 PyTorch 執行環境；GPU ready／Jupyter access 仍不開啟。
- 尚未以真實多程序壓測 create 名稱競爭，也沒有真的讓 daemon 斷線、crash 或 stop API 故障。409、timeout、健康逾時、API 失敗等由單元測試覆蓋。限制值已 inspect 確認，未做 CPU/OOM/PID 耗盡壓力測試。
- Minor 待補：409 勝出容器初始為 created、之後轉 healthy 的等待路徑；現有 conflict 測試直接提供 healthy 勝出容器。
- 中央協定不重發 start claim；任意繞過協定並發直接 start/stop 的 fencing 不在此階段支援範圍。report 結果不確定時保留資源給人工對帳，沒有自動回收／猜測成功。
- 本機 daemon/build 管理員可 retag image 或改標籤，屬可信任主機邊界；尚未提供惡意多租戶的生產安全保證。
- NVIDIA driver/Container Toolkit、GPU device_requests、GPU UUID/index、CUDA/PyTorch、顯存與 GPU 併發／釋放，需要 NVIDIA 主機並在後續實作後驗證。
- Jupyter 登入／授權、代理、WebSocket、TLS、公網部署尚未實作或測試。
