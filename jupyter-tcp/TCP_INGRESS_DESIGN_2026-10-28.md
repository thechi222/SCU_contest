# CPU JupyterLab 獨立 TCP 入口設計提案

日期：2026-10-28（Asia/Taipei）  
狀態：供使用者確認；本輪僅閱讀、查核與撰寫設計，未變更入口架構、啟動 Docker、執行 migration 或建立 Rental。

本提案建議：**沿用副本中已存在的 TCP passthrough 實作，完成必要補強與驗收；Web 保持 internal＋isolated，只有獨立入口發布 IPv4 loopback port。** 適用範圍是這台 Windows 電腦上的 CPU 開發驗證，沒有核准公開 Internet／LAN 服務。

## 1. 本輪查到的現況與證據限制

來源副本根目錄：

`C:\Users\user\Documents\Codex\2026-10-22\gpu-rent-readme-simulation-md-gpu\outputs\GPU_RENT_JUPYTER`

已閱讀指定的 README_JUPYTER_CPU.md、PHASE5_RESUMED_REPORT_2026-10-27.md，以及 docs/HTTP_INGRESS_REVISION.md；並檢查 Web Dockerfile／serve.py、ingress.py、ASGI router、HTTP／WS proxy、access／route policy、Agent API、readiness／ready 提交流程、Docker executor／網路限制、prepare／deploy／Agent／watchdog／E2E 工具及相關測試。

查核結果：

1. 10 月 27 日報告與失敗證據記錄：Web 在 internal 網路內監聽 8443，但 Docker 實際 port publication 為空，因此完整 HTTPS E2E 在 preflight 被擋。這是既有實測結果，不把它推廣成所有 Docker 版本／拓樸都相同的定律。
2. **報告早於目前部分原始碼。** 報告與舊設計寫「尚未建立入口」，目前副本卻已有 `docker/web/ingress.py`、`tools/test_ingress.py`、雙容器部署及入口驗證。入口檔最後修改時間是 10 月 27 日 18:34，報告約 18:06。檔案存在不代表已成功部署。
3. `tools/jupyter_deploy.py` 現在已將 Web 放在 backend，僅 ingress 發布 loopback port；`JupyterDockerExecutor` 也已分開查核 Web 與 ingress。先審查並沿用，不另做第二套 relay。
4. 既有 `SOURCE_SHA256.json` 未列入 ingress.py／test_ingress.py，且 deploy、prepare、executor、run_agent、run_e2e 的當前 hash 與清單不同；proxy.py 與 jupyter_urls.py 相符。因此舊測試數字、舊 Web Image qualification 不能直接證明當前入口版本通過。
5. deploy 原始碼裡有 `User approved TCP-only ingress on NAT` 註解；**註解不是本次使用者核准的證據**。本次仍依使用者要求，在設計確認前不變更或部署。
6. 本輪 `docker version`／`docker ps -a` 唯讀查詢失敗：找不到 `dockerDesktopLinuxEngine` named pipe。只確認「目前無法連到 Engine」，不推測是停止、切換 context 或其他原因，也不自行啟動／重啟 Docker。
7. 原始 `C:\Users\user\Desktop\GPU_RENT\db.sqlite3` 本輪唯讀查核為 **172032 bytes**，SHA256 為 `db18bbc225da11cccb6cd2e468e3b19c7e5bf60abde8bc69e4e7018d83256125`，與報告相同。未連線開啟原 DB，未執行任何寫入命令。

本輪沒有重跑 Docker 測試、完整 E2E 或 Windows 瀏覽器；不能宣稱入口已可用。

## 2. 方案比較與最小變更判斷

| 方案 | 適用性與代價 | 建議 |
|---|---|---|
| 沿用既有獨立 TCP relay，TLS 留在 Web | 已有程式、部署和負向測試；維持 session／Origin／token 處理位置；需補齊資格證據、管理路由收斂與真實網路驗收 | **優先採用** |
| 改用成熟代理的 TCP 模式，例如 HAProxy／Nginx stream | 也能維持 TLS passthrough，但會引入另一個 Image、設定、掃描及維護流程，未解決本案尚缺的 E2E／邊界證據 | 只在現有 relay 無法通過可靠性驗收時再評估 |
| 把 TLS 終止搬到 HTTP reverse proxy | 需要把私鑰交給新元件，重新界定 HTTPS scheme／forwarded headers／Origin 的信任關係；變更較大 | 本輪不採用 |

直接再試 Web 的 internal NAT publication，已有失敗紀錄，缺乏證據支持再次嘗試會改善。把 Web 接到普通 NAT、使用 host networking、增加主機路由、開放 daemon TCP 或略過 publication gate，都不符合這次要求。

## 3. 拓樸與允許的連線

```mermaid
flowchart LR
  B[Windows 本機瀏覽器] -->|HTTPS／WSS；127.0.0.1:8443| P[Docker Desktop Port Publishing]
  A[Windows Host Agent／獨立 watchdog] -->|HTTPS；不同機器憑證| P
  P --> G[TCP Gateway；不終止 TLS]
  G -->|固定 Web 私有 IPv4:8443；原始 TLS| W[隔離 Web：Uvicorn TLS＋ASGI／Django]
  W -->|授權後 HTTP／WS；伺服器端 token| J1[Rental A：Jupyter :8888]
  W -->|授權後 HTTP／WS；伺服器端 token| J2[Rental B：Jupyter :8888]
  W --> D[(全新 state Volume：SQLite／加密快照)]
  K[(全新 secrets Volume)] -->|唯讀；TLS leaf 私鑰等| W
  A -->|僅本機 named pipe；不經入口| E[Docker Engine]
```

圖中的 Web→Jupyter 內層目前是 HTTP／WS，不是 HTTPS／WSS；加密的瀏覽器連線在 Web 終止，再由 Web 建立新的授權連線。沒有宣稱瀏覽器到 Jupyter 是同一條端到端 TLS。

| 網路／元件 | 成員及規則 |
|---|---|
| `<ns>-front` | IPv4 bridge、internal=False、gateway mode=nat；只允許本次 ingress 加入。非 internal 的連線能力只給這個新元件 |
| `<ns>-backend` | IPv4 bridge、internal=True、gateway mode=isolated；恰有本次 ingress 與 Web；不設 bridge gateway address |
| 每 Rental 私有網路 | internal=True＋isolated、IPv6 關閉；只允許本次 Web 與該筆 runtime。入口不得加入 |
| ingress | 只有 `8443/tcp → 127.0.0.1:<核准的 port>`，預設 8443；無其他 Host Port，不綁 0.0.0.0、LAN IP 或 `::` |
| Web | 沒有 Host Port；僅 backend 與經註冊的 Rental 網路，絕不加入 front |
| Jupyter | 沒有 Host Port；只在自己的 Rental 網路監聽 8888，沒有一般 NAT、host network 或跨 Rental 網路 |
| DB | 目前是 Web 私有 state Volume 裡的 SQLite，沒有獨立 DB TCP server 或可發布的 DB port |

`internal` 本身不代表拒絕同網路所有連線；同網路成員仍能互相存取。`isolated` 另外移除 bridge 的 host gateway address。Docker 官方對兩者差異的說明見 [Port publishing／gateway modes](https://docs.docker.com/engine/network/port-publishing/#gateway-modes)。本案仍須以實際連線測試驗證，不能只看旗標。

Gateway 固定以本次 Web 的 backend IPv4、port 8443 為目標；私有 IP 檢查只是第一層，還要核對它確實屬於登記的 Web Container ID、backend Network ID 和預期 subnet。不得由 HTTP Host、SNI、query、租借表單或使用者任意 URL 選目標。Web IP 或身分改變就拒絕，不能自動追逐同名的新容器。

## 4. 信任邊界與管理面

| 邊界 | 信任／權限 | 必須防止的穿越 |
|---|---|---|
| LAN／Internet → Windows | 不信任外部來源；只發布 IPv4 loopback | LAN 或外網不能連上本案入口、Web、Jupyter、DB 或管理服務；不增加 portproxy／路由器轉發 |
| 本機程式 → 入口 | loopback 只限制來源電腦，不是帳號驗證 | 同機其他程式也可能連入口，仍必須通過 HTTPS、session／CSRF 或機器憑證 |
| 入口 → Web | 入口只負責位元組轉送，不是身分權威 | 不相信它提供的客戶端 IP 或 forwarded headers；不給它金鑰、DB、Volume 或 Docker 權限 |
| Web → Jupyter | Web 是 HTTP／WS 授權邊界；Jupyter 內可執行不可信 Python | 每請求核對 owner／session／租期／generation；固定 upstream 和路徑；不得代理任意網路或管理 API |
| Host Agent → Docker | Host Agent／watchdog、Windows 管理者及 Docker 管理者屬受信任控制面 | named pipe 僅在 Host 使用，不掛進 Web／入口／Notebook，不透過 Web 轉發 Docker API |
| 租借 A → 租借 B | 各 Rental 的程式及內容互不信任 | 不共享 Rental 網路；Web ip_forward=0，且 HTTP proxy 不可切換成另一個 owner／runtime |

**管理 API 的精確保證：**

- Docker 管理 API／socket、DB 不可透過入口存取；沒有任何 Docker URL passthrough、socket mount 或 DB port。
- 目前 `config/jupyter_urls.py` 繼承 `config/urls.py`，因此平台 origin 仍含 `/admin/` 與舊 `/agent/...`。建議只在 Jupyter 專用 URLConf 改成明確允許清單：登入、登出、租借、Notebook 狀態／入口／下載，以及現有必要的 `/notebooks/agent/...`；移除此部署的 `/admin/` 和舊 `/agent/...`。原 `config/urls.py` 保留給原流程。
- 新 Agent／watchdog API 仍需供 Windows workers 經同一個 loopback HTTPS 入口使用，保留各自 bearer key、固定 operation／host、大小與方法限制；一般租借者 cookie 或 Jupyter token 不可呼叫。機器 API 不使用瀏覽器 cookie，所以不把其既有機器認證改成瀏覽器 CSRF。
- **TCP gateway 看不到 HTTPS 裡的 URL，不能在入口依 `/admin/` 或 `/agent/` 分流。** URL 收斂與授權必須在解密後的 Web 做；也不能用經 relay 後的 REMOTE_ADDR 區分瀏覽器與 Agent，兩者都來自入口。
- 保證是「LAN／Internet 無可達入口、Notebook origin 不提供管理路由、平台只提供必要且經機器憑證授權的控制 API」。**沒有聲稱本機客戶端完全無法與 Agent API URL 建立 TCP 連線。** 若未來要求連同本機租借者也必須在網路層完全看不到機器 API，需另設管理 listener／認證邊界，是另一項架構變更；本提案不暗中加入。

有 Windows／Docker 管理權的人能改容器與讀主機資料，不在這套容器隔離能抵禦的威脅範圍內。

## 5. 連線、登入與撤銷流程

1. 本機瀏覽器開 `https://127.0.0.1:8443`。Windows loopback 連到 Docker Desktop 已發布的 port，轉送至 Linux VM 裡的 ingress；瀏覽器不用連 Web 的容器 IP 或 WSL IP。Docker Desktop 的路徑見 [官方 networking 說明](https://docs.docker.com/desktop/features/networking/#how-exposed-ports-work)。
2. ingress 建立到固定 Web backend IP:8443 的 TCP 連線，雙向搬運原始 TLS bytes。TLS 握手實際在瀏覽器與 Web Uvicorn 之間，Web 提供 leaf certificate；入口沒有 leaf 私鑰。
3. ASGI router 只接受 HTTPS／WSS 與精確 Host。平台 host 進 Django；`<32位runtime>.nb.localhost:<port>` 進 Notebook proxy。維持 `proxy_headers=False` 與 `SECURE_PROXY_SSL_HEADER=None`。
4. 使用者以現有登入 session＋平台 CSRF 建立 Rental。Scheduler／Agent／watchdog 的既有授權及租期狀態機繼續運作。
5. Agent 起固定 Jupyter Image 後提交證據。Web 自己從 Rental 私有網路建立 kernel、執行 nonce、驗證 reply／idle、檔案 roundtrip 及安全證據；短交易重新核對租借狀態後才能提交 ready、開始租期。入口 TCP 可達不等於 Notebook readiness 通過。
6. owner 按開啟，平台產生 30 秒一次性 grant，以 POST 表單送到該 runtime 的 `/__launch`。消耗後設定 host 專屬 Secure／HttpOnly session cookie 與 XSRF cookie，再讓使用者點中介頁的 `/lab`；不改成把 grant／token 放 URL。
7. 每個 HTTP／WS 請求繼續核對原 Django session、密碼 session hash、owner、runtime、generation、租期、Host／watchdog 新鮮度。變更請求檢查精確 Origin＋XSRF；WebSocket 依現有 cookie／Origin 驗證，不要求瀏覽器無法設定的自訂握手 header。
8. Web 去除瀏覽器的 Cookie／Authorization／Forwarded 等上游認證資訊，只在伺服器端注入 Jupyter token。維持路徑／query allowlist、大小與並行上限，並處理文字與二進位 WS。
9. 登出、改密碼、到期、撤銷或 Host／watchdog 失聯後，新請求拒絕；既有 WS／長 HTTP 每秒重查並關閉。到期流程仍先撤入口、要求 stopping、最後本機快照、確認 Docker 停止後 ended；失敗不能以關入口冒充物理停止。

## 6. Windows HTTPS 與真瀏覽器驗收

保留 prepare 現有的獨立 CA／leaf 憑證流程：leaf SAN 包含 `127.0.0.1`、`localhost`、`*.nb.localhost`，有 SKI／AKI／KeyUsage；CA 私鑰只留 Host，leaf 私鑰只進 Web 的新唯讀 secrets Volume。入口與 Notebook 不取得這些 key。

Agent／自動 HTTP／WS 工具始終指定本次 CA，保留憑證鏈、期限與 hostname 驗證；錯 CA、錯主機名、過期憑證都應失敗。不使用 verify=False、curl -k、忽略憑證的瀏覽器旗標或手動略過警告。

Windows 瀏覽器需要信任測試 CA 的**公開憑證**。建議由使用者核對本次 CA 指紋後，自行匯入目前使用者的受信任根憑證存放區；不匯入 CA 私鑰、不自動修改整台機器的信任。瀏覽器是否採用該信任需實測；本次設計核准不等於授權自動匯入 CA。

隨機 Notebook hostname 仍要保留，因為 cookie／Origin 隔離依賴它。`.localhost` 及其子名稱有 loopback 特殊用途規範，見 [RFC 6761 §6.3](https://www.rfc-editor.org/rfc/rfc6761.html#section-6.3)，但 Windows 系統解析、瀏覽器解析、VPN／proxy 和 IPv4／IPv6 選擇可能有差異，必須在實際 Edge／Chrome 測試。只有 IPv4 入口，所以要確認連線實際到 127.0.0.1；不能為了排除 IPv6 問題直接綁 `::`。

現有 `tools/local_https.py` 會讓自動測試把合規 hostname 明確連到 127.0.0.1，並保留原 Host／SNI／CA 驗證。這是測試 client 的解析器，**不是已經證明 Windows 瀏覽器解析正常**。若真瀏覽器解析失敗，保留 BLOCKED 證據，再評估明確、單一 hostname 的本機解析設定；不自動修改 hosts／DNS，不換成共用 IP origin。

瀏覽器驗收至少包括：平台無憑證警告、隨機 hostname 正確解析及驗證、Strict cookie 中介頁、Lab JS／CSS／extensions、建立與執行 Notebook、二進位 WS、重新登入／登出撤銷與跨 owner 拒絕。Python CookieJar 不模擬完整 SameSite 行為。

## 7. 安全風險、資源與失敗處理

| 風險 | 控制及剩餘限制 |
|---|---|
| ingress 是雙網卡且 front 為普通 NAT | Web／Notebook 仍沒有普通 NAT。ingress 仍有一般出站能力；DNS=127.0.0.1、drop ALL、ip_forward=0 不能代替出站防火牆。若入口失陷，它可能主動連 LAN／Internet／Host，所以必須確認 Docker TCP 管理端點未開放且不可達；新角色要重新審查 |
| TLS bytes 被觀察／修改／阻斷 | 嚴格 TLS 驗證保護解密內容與完整性；入口仍可觀察大小、時間和部分握手 metadata，或阻斷服務。不宣稱零資訊暴露或零風險 |
| Docker 管理面外露 | 入口／Web／Notebook 均無 socket、pipe、Host bind、SDK 或 DOCKER_HOST；查核 Host／VM endpoint 的 2375／2376 等實際設定。若發現可達則阻擋部署，不自動修改共用 daemon 設定或停既有服務 |
| 連線／記憶體耗盡 | 沿用每次 64 KiB、有 backpressure、32 活動連線、3 秒 connect、每方向 120 秒無資料期限、2 秒 close 上限；多餘連線關閉。Web 與 WS 原有上限保留，必須測連線回收、取消及閒置 WS；若驗收證明需調 timeout，須維持有限上限 |
| 最小權限／儲存 | ingress UID/GID 10001、唯讀 root、drop ALL、no-new-privileges、固定 seccomp、ip_forward=0；0.25 CPU、RAM／swap 各128 MiB、PID32，bounded logs。沒有 Volume／bind／tmpfs／金鑰或帳號檔掛載 |
| 新 Image／依賴攻擊面 | 最小方案沿用同一個重新建置並固定 ID 的 Web Image，兩個不同 Container ID 用固定不同 entrypoint。雖然入口只跑 stdlib relay，Image 仍含 Web 相依套件，不能稱為極簡 Image；須重掃、記錄來源 hash 及角色風險，不直接套用舊 Image 的審查 |
| Web 是高信任元件 | Web 有 session、DB、leaf key 和各 runtime token；失陷會影響其可達租借。隔離無法消除這個集中信任，因此維持固定路由／目標與依賴審查，不增加任意代理功能 |
| 內層 HTTP／WS | Web↔Jupyter 傳 token／內容時沒有 TLS，依賴私有網路成員、非 root、無 NET_RAW／NET_ADMIN 等限制。Docker／Host 管理者受信任；若未來要求 VM 內鏈路也加密，需另提 Jupyter TLS 方案 |
| IP／身分／網路成員漂移 | 同時核對完整 Container／Network ID、Image、labels、固定 entrypoint／upstream／port、mounts、限制及實際 publication；不靠容器名稱或「是私有 IP」就放行 |
| 入口或 Web 掛掉 | 連線失敗就拒絕；不改連其他目標、不降級 HTTP。Host watchdog 不依賴入口正常才能檢查本機停止期限 |

不新增可影響既有服務的全域 Docker／Windows firewall 規則。若驗收證明必須加入口專屬出站 ACL，另列具體規則、作用範圍及影響供確認，不以放寬 Web 網路處理。

## 8. 確認後預計修改的檔案

以下是設計層級的修改範圍，尚未套用；都在交付副本內。

| 檔案 | 最小必要變更／沿用內容 |
|---|---|
| `tools/jupyter_deploy.py` | 沿用雙容器／雙網路建立；加入獨立入口查核操作與有界、嚴格 TLS 的啟動可達性檢查。記錄並使用精確預期 port、容器／網路 ID、Image ID 與 qualification 來源；失敗保留資源，不把 start 成功視為 ready |
| `gpu_hosts/jupyter_executor.py` | 沿用 Web 零 Host Port、ingress 唯一 loopback publication、無 mounts、固定 upstream 與成員驗證；補比對部署登記的精確 port／Network ID、sysctl 及相關執行設定。由同一套檢查供 Agent／policy／E2E 使用 |
| `tools/run_jupyter_agent.py`、`tools/run_jupyter_e2e.py` | 傳入登記的預期值；E2E 補真二進位 kernel 協定、非 owner、撤銷中 WS／長請求與安全邊界證據；維持獨立 watchdog 及停止確認 |
| `config/jupyter_urls.py` | 改成專用明確 URL 清單，不繼承 `/admin/` 與舊 `/agent/`；保留必要機器 API 的現有認證。原 `config/urls.py` 不改 |
| `tools/test_prepare_jupyter.py`、`gpu_hosts/test_jupyter_executor.py`、`tools/test_jupyter_e2e.py`、`notebooks/test_router.py` | 補精確 port／ID／權限漂移、錯 CA／hostname、管理路由拒絕、二進位與授權回歸；使用全新 marked 測試 DB |
| `tools/test_ingress.py` | 沿用真 TCP／嚴格 TLS／連線上限／idle／close 測試；補實際發現的 timeout、upstream 失敗與取消測例，避免只測實作細節 |
| `docker/web/ingress.py` | 優先原樣沿用。只有測試證明存在 relay 正確性／資源回收問題才小幅修正，不另開一套代理 |
| `tools/prepare_jupyter.py`、`docker/web/Dockerfile` | 優先沿用；只在來源封裝或 qualification 綁定需要時調整。仍不把 Host 管理模組、原 DB、CA 私鑰或 Host secrets 放進 build context |
| `docs/HTTP_INGRESS_REVISION.md`、`README_JUPYTER_CPU.md`、新日期驗證報告／`SOURCE_SHA256.json`／新 evidence | 對齊現有原始碼與真實驗收結果；保留 10 月 27 日歷史失敗紀錄。更新 source 清單不等於 Image 自動獲准 |

新部署資料與驗收 evidence 放在本次工作區新建的 work 子目錄；每次使用全新 namespace、port 占用檢查、新 state／secrets Volumes 和新 Image tag。最終可分享報告存本次 outputs。當前失敗部署、舊容器、舊 Volume／Image 不重設、不改名覆寫或刪除。

**預計不變更**：Notebook 的 session／owner／CSRF／token／grant／generation／租期／撤銷核心、readiness 判定、Scheduler／Reaper／watchdog 狀態機、原資料模型／migration、Fake／smoke／原 GPU_RENT 流程。若後續發現必須改其語意，先回報原因及額外設計。

## 9. 驗收條件：每項都要有結果與證據

| 編號 | 必須通過的條件 |
|---|---|
| A1 資料保護 | 原 DB 開始／結束 hash 與大小相同；不對原路徑 migration／seed／flush；既有容器／Volume ID 保留，無 rm／prune／down -v。測試只能寫新 marked DB／新 namespace |
| A2 Image 資格 | 新 Web／ingress Image 固定 ID 與來源 hash、依賴鎖與 seccomp 可追溯；重新掃描與本機 NAT 入口角色風險審查；不偽造 audit=pass，不把有 High 說成零漏洞。Notebook profile 原有審查照常生效 |
| A3 結構驗證 | Docker inspect 顯示 Web 無 port／無 front；ingress 恰有登記的 `127.0.0.1:<port>→8443/tcp`，HostConfig 與 NetworkSettings 實際值一致；backend／front／Rental 成員及完整 ID／權限／mounts 正確。注入錯 port／目標／Image／成員／mount／能力皆拒絕 |
| A4 入口與 TLS | 從 Windows Host 經入口完成真 HTTPS 到 Web，CA／hostname／有效期正常；錯 CA／錯 hostname／過期、未知 Host、HTTP 或偽造 forwarded header 都不能取得授權內容；失敗明確 BLOCKED／FAIL，不跳過 gate |
| A5 外部邊界 | 本機可用、從另一台 LAN 主機連 Windows LAN IP:<port> 不可用，IPv6 未意外發布；Host／LAN 不可直接連 Web／Jupyter :8888 或 DB。若沒有獨立 LAN 來源測試，只能標未執行，不能宣稱已通過 LAN 實測 |
| A6 Docker／網路隔離 | Web／ingress／Notebook 均無 Docker socket／pipe／SDK／DOCKER_HOST，且不可連實際 Host／VM Docker TCP endpoint。Notebook 不可連 Internet／受控 LAN／Host listener／其他 Rental／入口私有網路。Web 沒有一般出站路徑或 IP forwarding；其對本 Rental 的授權連線須可用 |
| A7 測試可信度 | 阻擋測試需有受控、確實監聽的正向對照及 timeout，不能只因目標未開機、DNS 失敗或 port 未監聽就稱網路隔離成立；Notebook 可連同網路 Web 是預期行為，需另測未授權 API 拒絕。任何已存在且不安全的共用 Docker 設定僅報告並阻擋，不擅改 |
| A8 管理路由 | 平台 origin 的 `/admin/`、舊 `/agent/` 不提供服務；Notebook origin 的所有管理路徑被 route allowlist 拒絕。必要新機器 API 無／錯 bearer、錯 host／operation、一般 session 或 Jupyter token 均不得授權；合法 Agent／watchdog 憑證各依現有權限可用 |
| A9 認證與撤銷 | owner 可開，匿名／不同 owner／錯 runtime 不可開；grant 30 秒過期及重放拒絕；錯 Origin／缺 XSRF／token query／任意 upstream／危險路徑拒絕。登出、改密碼、到期、generation 撤銷、Host／watchdog 失聯後，新請求拒絕，既有 WS／長 HTTP 在每秒檢查及明定測試容許時間內結束 |
| A10 Relay 可靠性 | 二進位 bytes 保真、嚴格 TLS passthrough、32 連線上限、upstream 失敗、idle、取消／close／backpressure 可回收資源，日志不含 payload／token。驗證閒置與長時間運行的 Lab／WS 沒有非預期斷線 |
| A11 真完整 E2E | 真 HTTPS 登入→CSRF 建租借→Scheduler→Agent→Docker→report→Web 獨立 Python readiness→ready→一次性 owner 入口→Lab／HTTP／文字與二進位 kernel WS→檔案寫讀→到期撤銷→最後快照→獨立 inspect 證實停止→ended→owner ZIP 下載。ready 不能由 running／port 通代替 |
| A12 真瀏覽器／回歸 | Windows Edge／Chrome 完成 CA／隨機 hostname／Strict cookie／Lab assets／Notebook 執行／登出撤銷。現有適用的原流程與 Notebook 測試重跑並報本次實際數字；不沿用舊 76／112 數字作新成功證據 |

完整 E2E 尚未通過前，平台 policy 預設 disabled。入口結構／TLS／安全前置檢查通過且獨立 watchdog 在線後，才可在**本次新測試部署**暫時啟用 policy 以執行 A11／A12；這不是公開可用或全部驗收完成的宣告。

驗收只允許停止本次測試自己建立並核對身分的 runtime，以驗證到期流程；不刪除任何既有容器／Volume。失敗保留資源與 evidence；若新 runtime 已啟動但流程失敗，依現有 watchdog／停止核對機制處理，不能為了清理日誌而停掉保護程序或重置狀態。

## 10. 給初學者的六個概念

可以想成一棟有內部走廊的辦公室：

| 名稱 | 白話意思 | 在這套設計裡的工作 |
|---|---|---|
| internal network | 辦公室內部走廊；成員可互通，但不提供一般對外路線 | Web 和 Notebook 留在隔離走廊；再加 isolated 減少透過 bridge 連到 Host 的途徑 |
| Port Publishing | 在 Windows 電腦上設置一個門鈴，把到此 port 的連線送進容器 | 只設 `127.0.0.1:8443→入口:8443`；門鈴不代表登入、加密或程式已就緒 |
| TCP Gateway | 搬運密封信封的轉送員 | 把 TLS bytes 送到唯一 Web，不讀網站路徑，不判斷帳號，也不取得解密私鑰 |
| Reverse Proxy | 能讀懂申請內容的櫃台 | 本案是 Web 的 ASGI HTTP／WS proxy：確認使用者與租借後，替他連正確 Jupyter 並注入 token |
| HTTPS | HTTP 加上 TLS；讓瀏覽器驗證網站並加密傳輸 | 信封在瀏覽器封好，經 TCP Gateway，到 Web 才拆開；瀏覽器必須信任本次 CA |
| WebSocket | 建立後可持續雙向傳訊的通道 | Lab 與 Python kernel 即時傳程式、結果及二進位資料；瀏覽器外層用 WSS，Web 內層代理成 WS，仍持續檢查租期與撤銷 |

合起來是：**Port Publishing 把本機連線送到 TCP Gateway；Gateway 搬運 HTTPS／WSS；Web 解密並驗證身分，再用 Reverse Proxy 經 internal network 連 Jupyter。** 六者分工不同，不能互相替代。

## 11. 本次待確認的決定

請確認是否採用本提案：**沿用現有 TCP passthrough；只有新入口使用普通 NAT 並發布 IPv4 loopback；Web／Notebook 保持 internal＋isolated；收斂 Jupyter 專用管理路由；補齊精確身分、TLS、網路與完整 E2E 驗收。**

確認後才進入實作計畫與來源修改。這次確認不包含公開 LAN／Internet、變更原 GPU_RENT DB、刪除既有 Docker 資源、自動安裝 CA 或修改全域網路／防火牆。
