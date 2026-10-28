# 跨網路 GPU 租借：現況、階段與 Codex 提示詞

評估日期：2026-10-28，Asia/Taipei。依據實際完整程式、[最新 README](GPU_RENT_JUPYTER_TCP/README_JUPYTER_CPU.md)、[10 月 28 日報告](CPU_TCP_DEVELOPMENT_REPORT_2026-10-28.md)及 [reader 整合提案](SNAPSHOT_INTEGRATION_PROPOSAL_2026-10-28.md)。本次只安全匯入與評估，沒有開放 LAN／Internet、啟用新租借、修正產品程式或操作 GPU 硬體。

## 判斷

**已有本機 CPU Notebook 租借原型，尚未達到「兩台不同網路電腦只用網頁登入，提供者出租 NVIDIA GPU，租借者執行 GPU 計算並可靠取回成果」的部署資格。** GitHub 收到完整程式和網站真正能提供租借，是兩個不同的完成條件。

| 能力 | 證據與實際限制 |
|---|---|
| 本機 CPU 執行 | 原報告記錄 queued→starting→ready→stopping→ended，真 kernel、文字／binary WS、檔案讀寫與撤銷均有證據。這是局部鏈路通過。 |
| 完整 CPU E2E | **FAIL**：最後 ZIP 缺 e2e-lesson.txt。不能因狀態到了 ended 就宣稱整套成功。 |
| 快照／恢復 | 正式 Agent 與 watchdog 仍呼叫 get_archive('/workspace')；該環境對 tmpfs 只取得空目錄。同 UID SIGSTOP helper 有 SIGCONT timer 反例。新 reader 三個合成 roundtrip 和九項拒絕／停止通過，但正式 collector、加密重讀、上傳和平台 ZIP 尚未整合驗收；**BLOCKED**。 |
| Web 入口 | 僅 127.0.0.1:8443/9443；平台 origin、TLS 憑證、runtime .nb.localhost 與 validator 都綁本機。B 的 localhost 會指向 B 自己。換 IP 或開 Port 不是完整解法。 |
| 真瀏覽器 | 報告記錄 Chrome ERR_CERT_AUTHORITY_INVALID；人工 CA 信任完成與真 Lab／Strict cookie／長時間 WS 尚未確認。Python HTTPS 成功不能替代瀏覽器驗收。 |
| 遠端 Agent 控制面 | 已有 pull 型 heartbeat／claim／report、Bearer 與 watchdog 設計；跨網路註冊、憑證、重連、輪替／撤銷、重啟恢復和失聯停止未取得完整驗收。 |
| 遠端 Notebook 資料面 | Web 目前直接連同一 Docker Engine 的 rental 私網 IP:8888。Web 搬到雲端後，不能直接連 Windows Host 內的 Docker 私網；Agent 能 heartbeat 不代表 HTTP／WS 資料路徑可達。 |
| 網頁出租流程 | 專用 URLConf 只有登入／登出、租借及 notebooks 路由；seed_jupyter 建立固定測試 Host、CPU placeholder 與 disabled policy。未找到可驗收的提供者自助配對、實體 GPU 探測／歸屬核對、上下架與收回完整網頁流程。舊根目錄平台的既有功能不能當成本副本已整合。 |
| NVIDIA GPU | 此副本 Jupyter profile 為 CPU，executor 拒絕額外 Devices/DeviceRequests；沒有已驗收的 GPU Jupyter runtime。gpu_index 資料欄位或 CPU placeholder 不會自動變成實體 GPU 分配。 |
| 安全部署 | 原報告兩個 Image scan 各有 44 High；這是當時與指定 Image 的結果。本機條件風險接受不能沿用為公開、多租戶或 GPU 核准。LAN／第二 LAN target、失聯及多故障 live 組合、長時間 soak 尚未完整執行。 |
| 服務當下是否在線 | 最新原報告最後狀態為 A／B Web 與 ingress exited、policy disabled。本次沒有重新 inspect Docker 或啟動服務，因此不宣稱它們現在在線或仍為相同狀態。 |

## 本次重新驗證與歷史結果

本次對匯入副本重新執行新功能 151 項：151 通過、0 略過，17.018 秒。舊設定的整批 discovery 為 227 項：192 通過、35 略過，37.300 秒，exit 0；略過的實際 Docker 及不適用該設定項目不能視為已驗證。原報告的 76/76（含 3 項實際 Docker smoke）是歷史結果，本次沒有重跑實際 Docker、完整平台 E2E、真瀏覽器、GPU 或跨網路測試。

最初隔離環境測試停滯，連最小 socketpair 也停滯；已中斷並保留記錄，正常 Windows 權限重跑才取得上述成功結果。沒有為測試改動來源、關閉 TLS 或使用原資料庫。所有測試以既有安全 launcher 建立全新 marked 目錄與 DB；私鑰、DB 留在 repository 外，不提交。原程式 189 個 manifest 項目雜湊全部相符，125 個程式 Python 檔與一併保留的原型 Python 均通過語法解析。

## 建議的兩個部署選擇

1. **先做兩人私人展示：A 同時執行 Web、Agent、watchdog 和 Docker；B 以瀏覽器連 A。** 先維持 Web→Jupyter 同 Engine 私網。改造外部 DNS／TLS／origin 和入口驗證，完成 CPU 後再加 GPU。建議採此順序，變更範圍較小。
2. **最終中央平台：Web／資料庫在中央伺服器；A 僅執行 Agent、watchdog、Docker 和受控資料通道。** 瀏覽器連中央 HTTPS；Agent 主動向外領工作，Notebook HTTP／WS 另經有認證的反向通道或限定的 overlay endpoint。這適合增加提供者，但需額外資料面實作與故障處理。

Tailscale 可作第一階段私人網路；Serve 僅在 tailnet 分享服務，不等同公開網站，也不會自動解決現有每租借 .nb.localhost 的 wildcard DNS、憑證、cookie 與 origin。若採 Serve 的 HTTP 代理／TLS 終止，會改變目前 TLS 只在 Web 終止的信任邊界，必須重新設計驗收；不得直接套用原資格。[Tailscale 官方文件](https://tailscale.com/docs/features/tailscale-serve)

## 分階段工作與退出條件

### 0. 保存可核對版本（本次）

保留遠端原程式，在 jupyter-tcp/ 匯入最新版；原來源無 Git 歷史，改用 SOURCE_SHA256、檔案清單、排除原因與新 commit 追蹤。推送採正常 fast-forward；遠端若前進就先取得新內容並處理差異，不 force、不以本機資料夾取代 repository。

### 1. 關閉本機 CPU 保存缺口

依 reader 提案實作窄介面與獨立 profile：精確 runtime 身分／operation lock → Docker cgroup pause → 獨立 reader → 有界 raw attach → 原 validator → AES-GCM 原子保存／重讀 → 中央接收 → owner ZIP。reader 必須確認停止後才能 unpause；異常不得假報 ended／釋放設備，停止救援不得依賴 Web 或保存資格。

驗收：真文字／二進位／非 ASCII 多檔逐位元一致；64 MiB、inode／quota、SIGCONT、SIGKILL／SIGSTOP、timeout、Agent crash／watchdog 接手均有證據。全新 namespace 通過完整 CPU E2E 與真瀏覽器 Lab、Cookie、Python、WS、撤銷、到期及 ZIP。缺條件維持 BLOCKED；不能手填 PASS 資格。

### 2. 兩台不同網路的 CPU 私人展示

Web／Agent／Docker 先同在 A。新增獨立遠端私人測試設定，保留原本機 profile。選定兩台設備可解析的實際名稱、runtime 隔離 origin 與受信任 TLS；若採 app.example.org／各 runtime 的 nb.example.org 子網域，它們只是保留範例，須換成可控制網域。入口只允許指定私人介面／通道，驗證 Host、SAN、Session、CSRF、一次性 grant、host-only Cookie、Origin／XSRF、WS、撤銷與租期；不能用 ALLOWED_HOSTS=*、關 CSRF 或 verify=False 解決。

驗收：B 從另一網路登入、建 CPU 租借、開 Lab、運算、保存及下載；另一帳號／匿名者無權讀取。測試斷網、重連、關閉分享、到期與 Host 失聯，每次停止均有實體確認。此階段仍不是 GPU 驗收。

### 3. 獨立 NVIDIA runtime，再整合 GPU 租借

在 GPU 提供者 A 記錄 Windows、NVIDIA Driver、WSL2、Docker Desktop／Engine 和 GPU 身分。先確認 nvidia-smi，再於固定 digest 的 CUDA／PyTorch Image 內做實際 tensor 計算；讀到型號或 cuda.is_available() 不能代替運算。不要自動修改 Driver、daemon、防火牆或 CA。

另建 GPU profile／executor／readiness，保留 CPU。依實機能力驗證設備選擇、Image、安全限制與停止後釋放；不可把 CPU executor 的 GPU 禁止條件直接放寬為任意參數。Windows WSL 的設備選擇與 NVML 有限制，不能預設 index／UUID 過濾都可用；若無法證明單卡隔離，先限制整台 GPU Host 同時一租借，或阻擋不支援的分配，不把 --gpus all 當單卡保障。一般 GPU passthrough 不能當成 VRAM 硬隔離承諾。[Docker GPU 支援](https://docs.docker.com/desktop/features/gpu/)、[NVIDIA WSL 限制](https://docs.nvidia.com/cuda/wsl-user-guide/index.html)

驗收：B 在網頁 Lab 的 kernel 真正使用 A 的 GPU 做矩陣運算；結果／檔案可取回，錯帳號拒絕、到期停止、Host 失聯與收回可回復。啟用前須對實際 GPU Image 重新取得快照與安全資格。

### 4. 中央 Web 與 GPU Host 真正分機

新增可撤銷且限 Host／runtime 的外連資料通道，獨立於 heartbeat／claim 控制通道。中央 Web 僅能選已登記精確 runtime，不接受使用者提供 upstream IP、URL 或任意 Docker 操作。驗證 peer、TLS／必要時 mTLS、Host 歸屬、runtime generation、租期、撤銷及 WS 背壓／期限。Docker socket、2375／2376 與裸 Jupyter 不能成為公開入口。

驗收：中央 Web 與 A 在不同主機／網路，B 從另一網路使用；穿越 NAT、斷線、重連、Agent 重啟／重放／失聯與 checkpoint 上傳均有實測。stale channel 不能重新連到已回收或下一位租戶的 runtime。

### 5. 提供者上線流程與受控公開試營運

補上帳號／提供者權限、一次性配對、GPU 探測與歸屬、上架／下架／收回、每 Host 憑證輪替／撤銷及服務常駐。中央資料庫、備份／還原、排程競爭／冪等、配額／流量／磁碟限制、日誌遮密、監控與更新／回復皆需驗收。公開前重新審查 GPU 驅動／容器共同核心的租戶隔離及外連／橫向網路邊界；本機 44 High 的接受不可照搬。

使用正式設定跑 manage.py check --deploy，關閉 DEBUG、明確設定網域與 HTTPS、採正式 ASGI。現有本機版已有 ASGI/TLS 與部分安全設定，工作是重新配置驗收。先限受邀使用者與單 Host 單租借，再依測得限制擴大。[Django 5.2 部署檢查](https://docs.djangoproject.com/en/5.2/howto/deployment/checklist/)

## 可直接交給 Codex 的分階段提示詞

一次只執行一階段；後一段不代表前一段已通過。以下授權文字是待使用者送出的下一階段提示詞，本次沒有據此修改產品或部署。

### 提示詞 A：安全快照與 CPU 閉環

```text
請在 thechi222/SCU_contest 的 william_big_dick 最新版本工作。先讀 repository 指示、jupyter-tcp/README.md、GPU_RENT_JUPYTER_TCP/README_JUPYTER_CPU.md、CPU_TCP_DEVELOPMENT_REPORT_2026-10-28.md、SNAPSHOT_READER_PROTOTYPE_REPORT_2026-10-28.md、SNAPSHOT_INTEGRATION_PROPOSAL_2026-10-28.md，核對 SOURCE_SHA256。原來源是無 Git 歷史的完整副本；保留 repository 既有 backend/frontend/agent/workers，不把它們當作已整合新版。
本次授權在隔離工作副本實作並驗證 Windows 本機 CPU 正式 reader 快照整合，包含必要的新固定 reader Image；不授權 LAN/Internet 發布或原資料庫 migration。以 reader 提案為起點，先審查失敗路徑，再先測試後實作。保留 cgroup pause、精確 runtime/reader 身分、operation lock、reader 完全停止才 unpause、有界 raw attach、原 validator/AES-GCM/配額/原子保存。Agent crash、watchdog 接手、timeout/SIGKILL/SIGSTOP 與未知停止狀態均須 fail closed。停止救援不可依賴快照資格或中央 Web。
使用全新 marked DB/namespace；原 DB、來源、Docker 既有資源與歷史 FAIL 證據不動。完成真 tmpfs→加密保存→重讀→中央上傳→owner ZIP 多檔 bytes 比對與真 CPU 平台/瀏覽器 E2E，才可產生精確綁定實際來源/Image/Engine 的資格。不得手填 PASS、降低 profile、關 TLS/CSRF、略過憑證錯誤或把合成原型當正式驗收。CA 信任需人工處理時提供明確步驟，未執行標 NOT RUN。交付 diff、完整測試證據、繁中報告與下一階段阻礙；正常推送，不 force、不覆寫團隊修改。
```

### 提示詞 B：兩台不同網路的 CPU 私人網頁租借

```text
前提：核對 jupyter-tcp/DEPLOYMENT_READINESS_2026-10-28.md 階段 1 正式 CPU E2E/ZIP 證據；未通過先維持 BLOCKED。目標是 Windows A 執行 Web+Agent+watchdog+Docker，另一網路的 B 只透過瀏覽器租借 CPU Notebook，先使用受邀私人網路。
先盤點 origin、127.0.0.1、*.nb.localhost、TLS SAN、Host/CSRF、host-only Secure Cookie、一次性 grant、Jupyter proxy 和 executor 的本機限制，再提出最小獨立遠端私人部署 profile。不要直接替換 IP 或公開所有介面。若用 Tailscale，確認實際可用 DNS/TLS/逐 runtime origin 路由；Serve 不會自動提供任意 wildcard 子網域。保留本機 profile 與所有授權、Origin/XSRF、token/generation、租期、撤銷和停止檢查，不使用 verify=False/關 CSRF/ALLOWED_HOSTS=*。這次只授權私人測試環境；全域防火牆、路由、CA、daemon 設定先列具體必要變更，不自動修改。
驗收 B 在不同網路以真瀏覽器登入→建租借→Lab→Python/文字與 binary WS→檔案→到期停止→owner ZIP bytes 一致。包含其他帳號拒絕、登出/改密碼/撤銷、斷網重連、關閉分享及 Agent/watchdog 失聯。不要把此階段稱作 GPU 或公開部署完成。
```

### 提示詞 C：NVIDIA 與真正遠端平台

```text
先核對 jupyter-tcp/DEPLOYMENT_READINESS_2026-10-28.md 的 CPU 保存與跨網路驗收證據。目標先完成 A 的獨立 NVIDIA GPU profile，再把中央 Web 和 GPU Host 分機；兩項工作分開提交與驗收。
先唯讀盤點 A 的 NVIDIA Driver、GPU 身分/VRAM、WSL2、Docker Desktop/Engine；不要自動安裝或升級系統元件。以固定且經審查 CUDA/PyTorch Image 真正執行 GPU tensor 計算，記錄 Image ID 與原始結果。獨立實作 GPU executor/readiness，保留 CPU 的 GPU 禁止條件；驗證 WSL 下 index/UUID 選擇的實際能力，不支援就 fail closed 或先採整 Host 單租借，不宣稱 --gpus all 或一般 GPU passthrough 有單卡/VRAM 硬隔離。GPU Image 重做安全和快照資格，B 必須在網頁 Lab 真正使用 A 的 GPU。
再設計中央 HTTPS Web + A 主動外連 Agent 控制通道 + 有認證 Notebook HTTP/WS 資料通道。不能沿用跨 Host 不可達的 Docker 私網 IP；不能公開 Docker API/socket 或裸 Jupyter。保留 owner/session/CSRF/grant/runtime generation/租期/撤銷，限定已登記 peer/runtime/upstream，測試 NAT、重連、重放、Host 重啟、失聯和到期物理停止。補提供者自助配對、GPU 歸屬、上下架/收回、限 Host token 輪替撤銷與常駐服務。先受邀私人驗收；公開環境另列具體部署、弱點、網路與資料庫/備份變更，未驗證標 BLOCKED/NOT RUN，不能由 CPU 測試推論 GPU/多租戶已安全。不要 force push 或覆寫他人修改。
```
