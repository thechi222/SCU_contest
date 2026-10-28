# Phase 4 CPU DockerExecutor 實作計畫

Goal: 保留 FakeExecutor 與資料庫流程，透過本機 Docker SDK 建立、查詢及停止受限制的 CPU 驗證容器。

Architecture: 延用 ContainerExecutor / AgentWorker 介面，不新增模型或 migration。DockerExecutor 使用程式碼固定的 cpu-smoke 映像、穩定部署 namespace、Rental ID 與 profile 標籤。CPU 健康服務只綁容器內 127.0.0.1，network=none 且完全不發布 host port，避免舊版 Engine 的 localhost publishing 漏洞。不啟動 Jupyter 或 GPU。

Tech stack: Django 5.2.18、Docker SDK 7.1.0、Linux containers (Windows Docker Desktop / WSL2)。

## 約束

- GPU_ENABLE_DOCKER_REPORTS=False 保持不變，中央 services.py 與 Lab 503 邊界不放寬。
- 固定 0.5 CPU、256 MiB memory (swap 同值)、64 PIDs；non-root、read-only、drop ALL capabilities、no-new-privileges、runtime=runc、無 mount/device/socket、bounded tmpfs/logs、無 restart / auto-remove。
- 使用 namespace + Rental ID 決定固定名稱；Docker create 名稱衝突是跨程序的冪等防線。
- status/stop 先檢查標籤與名稱；stop 須重新查詢 Running=False / 已終止狀態，unhealthy 不等於 stopped。
- 不重新啟動已停止或啟動失敗容器；啟動出錯保留 ID，Agent 可停止並回報，未知結果繼續保留資源。
- 不刪除任何既有容器、Volume 或資料庫。整合測試也保留自己新建的停止容器供檢查。

## 工作項目

- [x] 1. 固定映像/限制/所有權/並發衝突/啟停失敗的單元測試先失敗，再實作 DockerExecutor；Fake 不依賴 Docker SDK。
- [x] 2. 測試 HTTPError 正常回傳 HTTP code、被拒絕 ready 的停止確認與失敗回報、未知傳輸結果、錯誤 ID 與 unhealthy-running；修正 Worker，保留 claim 與資源規則。
- [x] 3. 新增 CPU 健康映像、可選 Docker dependency、run_docker_agent 單次指令與明確 opt-in Docker 整合測試。
- [x] 4. 執行完整 Django suite、check、migration drift check 及實際可用的 Docker 整合測試；記錄 Windows 驗證及 NVIDIA 邊界。

## Review focus

- create 成功但回覆遺失：依固定名稱復原，絕不另建第二個容器。
- 409 名稱衝突 / 其他 namespace 或 Rental ID：不得操作其他租借的容器。
- stop timeout 或 unhealthy 但仍 running：不得釋放租借資源。
- 中央明確拒絕 Docker ready 與 report 網路結果未知：前者停止並回報；後者保留待對帳，不假定拒絕。
- 停止重試缺 ID：只能依固定名稱及標籤復原；容器不存在時確認名下無容器才視為停止。

## 執行方式

由本聊天直接實作。桌面專案沒有 Git；先在 outputs/GPU_RENT 建立不含資料庫/.venv 的完整原始碼副本，測試後只同步變更的原始碼到桌面專案。

## 驗證與審查記錄

- 原有測試基線：29/29 通過。
- DockerExecutor 初次 18 個測試因缺實作失敗，再全部通過；後補 endpoint/ID 防護亦先看到失敗再修正。
- Worker 傳輸與失敗處理：9 個測試先顯示 HTTPError 略過處理、拒絕後停在 starting、遺失部分啟動 ID 等問題，再修正並通過。
- 最終完整 suite（含 opt-in 真實 Docker）：65/65，46.246 秒；未安裝 SDK：41 pass、24 明確 skip，沒有失敗。
- check 無問題；makemigrations --check --dry-run 無變更。
- 獨立唯讀審查：沒有 Critical/Important。Minor 待補：409 勝出容器一開始為 created、之後轉 healthy 的特定競爭路徑，現有測試僅直接提供 healthy 勝出容器。
- 決策：CPU smoke 不偽裝成 PyTorch/GPU ready；不發布主機 port；不確定 report 結果保留資源待人工對帳。繞過中央 claim 協定、任意並發直接 start/stop 的 fencing 不是此階段支援範圍；誤用可能需要人工對帳，因此對外僅提供 Agent 入口。
