# 算力接力站：本機模擬操作

專案保留 Fake 容器執行器，另新增真正的 CPU DockerExecutor。Fake 不啟動 Docker、GPU 或 JupyterLab；`ready` 在 Fake 模式表示模擬健康檢查通過。CPU Docker 執行器只啟動隔離的健康檢查容器，尚未提供 PyTorch、GPU 健康檢查或 Jupyter 反向代理。CPU Docker 的安裝、安全邊界及 Windows 驗證步驟見 [README_DOCKER_CPU.md](README_DOCKER_CPU.md)。

跨程序、真實 HTTP 的隔離驗證見 [README_HTTP_E2E.md](README_HTTP_E2E.md)。它使用獨立設定與全新測試資料庫；不需要修改正式 db.sqlite3，也不需要開啟 Docker ready。

## 自動化驗證

在專案目錄、啟用 `.venv` 後執行：

```powershell
python manage.py check
python manage.py test
python manage.py test rentals.tests.SimulatedEndToEndTests
python manage.py makemigrations --check --dry-run
```

Django 測試使用獨立的測試資料庫，不會清除現有的 `db.sqlite3`。首次使用新程式碼時，先備份資料庫並執行 `python manage.py migrate`。不要刪除資料庫；migration 僅增加欄位並擴充既有的 GPU 唯一限制。

## 本機手動模擬

1. 設定穩定的 `DJANGO_SECRET_KEY` 環境變數，啟動 `python manage.py runserver 127.0.0.1:8000`。未設定時，開發模式每次啟動會產生臨時 key，既有登入 session 可能失效。
2. 在 Admin 準備一台 `sharing_enabled=True` 的 GPUHost，及一張 `is_enabled=True`、VRAM 足夠的 GPUDevice。記下 Host ID。
3. 在執行伺服器的終端設定 `GPU_AGENT_TOKENS` 為 JSON 物件，以 Host ID 為鍵、隨機 token 為值。例：`{"1":"請換成自己產生的長隨機字串"}`。在 Agent 終端設定相同值到 `GPU_AGENT_TOKEN`。Token 不要提交到程式碼或公開檔案。
4. 執行 `python manage.py run_fake_agent --host-id <Host ID> --base-url http://127.0.0.1:8000` 一次，讓主機送出心跳。這個指令只輪詢一次，不會常駐。
5. 前往 `/rentals/`，系統會導向 `/accounts/login/`。使用已建立的 Django 使用者登入後建立訂單。執行 `python manage.py schedule_rentals`，再執行一次 `run_fake_agent`。詳細頁應顯示 `ready` 與模擬入口。
6. 測試到期可等待租期結束，或在隔離的測試資料庫中將 `expires_at` 設為過去。執行 `python manage.py reap_rentals`，再執行一次 `run_fake_agent`，確認轉為 `ended`。在停止回報前 GPU 仍被保留。

排程命令與 Agent 命令都採單次執行。若要自動持續處理，請在 Windows 工作排程器以合理間隔分別呼叫；目前沒有安裝常駐服務。SQLite 同時只有一位寫入者；遇到短暫鎖定，分配會留待下一輪。

## 真實整合邊界

`gpu_hosts.executors.ContainerExecutor` 是 Fake 與 CPU Docker 共用的介面。CPU Docker 使用固定映像 allowlist、CPU/記憶體/PID 限制、非 privileged/non-root 容器，以及部署與 Rental 標籤所有權檢查。中央端仍預設拒絕 Docker 模式的 `ready` 回報；拒絕時 Agent 停止容器並回報失敗，停止未確認則保留 `stopping` 與資源。租借入口也不代理真實 Jupyter。SSH 欄位沿用既有模型，但本次沒有使用 SSH 或連線到遠端主機。
