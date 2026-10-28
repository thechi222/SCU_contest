# CPU JupyterLab TCP Ingress Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox syntax for tracking.

**Goal:** 沿用 TCP passthrough，補強本機隔離、管理路由與部署核對，逐項產出 A1～A12 真實證據。

**Architecture:** ingress 唯一使用 NAT 並發布 127.0.0.1；Web／Jupyter 維持 internal＋isolated。TLS、認證、readiness 與撤銷保留在 Web。

**Tech Stack:** Python 3.13、Django／Uvicorn／ASGI、aiohttp、Docker Desktop Linux Engine、Windows PowerShell、真實 Edge／Chrome。

**Spec:** 本目錄 TCP_INGRESS_DESIGN_2026-10-28.md 及使用者本輪授權。

## Global Constraints

- 僅 Windows 本機 CPU；Web／Notebook 不接普通 NAT，不發布 Host Port。
- 保留 session、owner、CSRF／Origin、grant、runtime、token、WS、租期／撤銷與獨立 Python readiness。
- 原 GPU_RENT DB 唯讀 hash；既有 Docker Container／Volume／Image／證據不可刪。
- 新工作來源為本目錄 GPU_RENT_JUPYTER_TCP；保留前次交付來源不修改。
- 每次測試建立新 marked DB／namespace；只有本次建立的 runtime 可依既有安全流程停止。
- 不自動信任 CA、不改全域 firewall／daemon／路由、不略過 TLS／readiness。
- Engine 或前置條件缺席記 BLOCKED；尚未執行的情境記 NOT RUN；測試通過必須有本輪日誌。
- 目前來源不是 Git repository，使用獨立完整副本與前後 SHA256 對照，不初始化或操作原專案 Git。

## Review Focus

1. 登記 port 改成另一個合法 loopback port 仍需拒絕，不能只檢查範圍。
2. 同名同標籤 network 被替換時必須因完整 ID 不同而拒絕。
3. 錯 CA／主機名／過期憑證不能被啟動重試隱藏成成功。
4. 二進位 kernel 協定必須在真 WS 通道執行，不用 TCP echo 冒充。
5. Docker／LAN 測試缺正向對照或真瀏覽器 CA 不受信任時不得宣稱通過。

## Task 1: 管理 URL 收斂

Files: GPU_RENT_JUPYTER_TCP/config/jupyter_urls.py、notebooks/test_router.py。

Interfaces: 保持原 route names 與必要 /notebooks/agent/ 端點；原 config/urls.py 不改。

- [ ] 加入實際 Django resolver／client 測試：/admin/、舊 /agent/ 不提供路由；登入／租借／新機器端點保留，缺 bearer 拒絕。
- [ ] 透過 tools/test_jupyter.py 在新 marked DB 跑測試，確認目前版本失敗。
- [ ] 專用 URLConf 使用明確清單，執行相同測試確認通過。

## Task 2: 部署身分與權限核對

Files: GPU_RENT_JUPYTER_TCP/gpu_hosts/jupyter_executor.py、gpu_hosts/test_jupyter_executor.py、tools/jupyter_deploy.py、tools/run_jupyter_agent.py、tools/run_jupyter_e2e.py。

Interfaces: JupyterDockerExecutor 增加必要 public_port:int、front_network_id:str、backend_network_id:str；呼叫端從 deployment／resources 登記值傳入。_deployment_bridge 比對完整 ID；入口實際 port 必須精確相同。

- [ ] 先加錯 port、換 network ID、sysctl／runtime／restart／資源漂移負向測試，先看失敗。
- [ ] 完成最小驗證與所有正式呼叫端／fixtures 更新；不放寬既有檢查。
- [ ] 跑 executor 與 prepare 測試，保留 RED／GREEN 日誌。

## Task 3: 來源綁定與嚴格 HTTPS 入口查核

Files: GPU_RENT_JUPYTER_TCP/tools/jupyter_deploy.py、tools/test_prepare_jupyter.py、tools/test_jupyter_e2e.py。

Interfaces: context_digest(directory:Path)->str 計算 build context hash；build_web 記錄 image_id／context_sha256；verify_ingress(client,directory,timeout=30)->dict 共用 executor 並以指定 CA／嚴格 TLS 執行有限重試的真 HTTPS；加入 verify-ingress CLI 操作。start／enable-policy 不得靠 running 判定可用。

- [ ] 先測 context 檔案變動拒絕、嚴格 TLS 的合格／錯 CA／錯 hostname，確認新增功能缺席的失敗。
- [ ] 實作 hash 綁定、精確載入 executor 與 HTTPS 查核；資格／漏洞審查保留實際原始證據，不自動造核准。
- [ ] 跑真 localhost TLS／TCP relay 測試與部署邊界測試。

## Task 4: 真二進位 E2E 與拒絕情境

Files: GPU_RENT_JUPYTER_TCP/tools/run_jupyter_e2e.py、tools/test_jupyter_e2e.py，以及必要的僅 Host 端協定 helper／測試。

Interfaces: 在現有 kernel_through_gateway 流程保留文字證據，另開 v1.kernel.websocket.jupyter.org 通道，送 binary execute_request，解析 binary reply／idle／buffers。保留 cleanup、WS 授權、grant、檔案及停止驗證。

- [ ] 以獨立手算 binary fixture 先測編碼／有界解析的正常及截斷／錯 offsets，確認失敗。
- [ ] 加入 Host-only 協定 helper，使用相同 helper 於真 E2E；不得改 Notebook readiness 判定。
- [ ] 補非 owner／撤銷中 WS 等適用情境，重跑完整 opt-in 及 legacy 測試；真 Docker 情境依 Engine 可用性執行。

## Task 5: Image、安全邊界、完整 E2E／瀏覽器與交付

Files: 新的 work 安裝與 evidence、GPU_RENT_JUPYTER_TCP/README_JUPYTER_CPU.md、SOURCE_SHA256.json、新繁體中文報告及 PowerShell 指南。

Interfaces: 每筆測試 evidence 明列 status／scope／command／結果。A1～A12 按設計驗收，原始掃描／Image ID／安全 inspect 與瀏覽器紀錄均需可追溯。

- [ ] 先使 Engine 可連；若 Desktop 啟動失敗，只診斷，不改全域設定／提升權限，獨立的程式與本機測試繼續。
- [ ] Engine 可用後保存既有資源清單，preflight，建立新 Image／namespace，重掃並審查。
- [ ] 結構／TLS 合格後才測受控 Host／LAN／Internet／Docker endpoint／跨 Rental；無法取得正向對照標 NOT RUN。
- [ ] 前置條件通過後執行完整平台 E2E 與真正 Edge／Chrome；不安裝 CA 或略過信任錯誤，受阻就記 BLOCKED。
- [ ] 核對原 DB 與前次交付來源 hash，保留全部證據；完整 fresh-context code review，修重要缺陷時 RED→GREEN。
- [ ] 提供修改清單、核心函式、資料流、已知限制、A1～A12 實際狀態與初學者 PowerShell 步驟。

## Execution decision

使用者已明確核准實作與測試；直接在本聊天執行，不再要求重複核准計畫。skill 的額外確認／清理／commit 步驟若與本次授權和保留證據要求衝突，以使用者要求為準。過程記錄於 work/ingress-implementation/progress.md；不刪除該 ledger。
