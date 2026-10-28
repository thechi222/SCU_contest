# Windows 本機 CPU JupyterLab：TCP 入口實作與驗證報告

日期：2026-10-28，Asia/Taipei。

**續作更新：跨容器reader隔離原型已獲核准並完成，三項合成roundtrip與九項拒絕／停止通過；正式整合仍待確認。Docker Desktop曾退出，恢復後A／B服務目前exited；Network baseline有一項ID差異，詳見第9節，不能以先前運行中狀態代替目前狀態。**

授權範圍：Windows 本機 CPU 開發；不是 LAN、Internet、GPU 或正式多租戶部署核准。

**交付狀態：獨立 TCP 入口已實作並通過本機結構與嚴格 HTTPS 驗證；Notebook 租借啟用維持 BLOCKED。** 完整平台 E2E 實際跑到 ready、Python、WebSocket、檔案讀寫、到期停止及 ended，但最後 ZIP 沒有預期檔案，因此該次結果是 **FAIL**。後續快照原型又否定同 UID freezer 的安全假設，沒有整合或解除阻擋。

最新版副本：[GPU_RENT_JUPYTER_TCP](GPU_RENT_JUPYTER_TCP/README_JUPYTER_CPU.md)。[PowerShell 驗證與初學者說明](CPU_TCP_POWERSHELL_GUIDE_2026-10-28.md)、[隔離原型完整報告](SNAPSHOT_PROTOTYPE_REPORT_2026-10-28.md)、[證據索引](evidence-2026-10-28/INDEX.md)。10 月 27 日報告是歷史紀錄，不代表目前入口或保存已合格。

## 1. 最小變更與目前運行狀態

先閱讀指定 README、續作報告及現有 Web、ASGI、Docker executor、部署和 TCP relay。原始碼已經有 TCP passthrough，故沿用它，沒有新增第二套 Gateway。主要補強是專用 URLConf、來源／Image 審查綁定、實際網路 ID 與 loopback Port 核對、嚴格 HTTPS 前置檢查，以及真實授權／撤銷測試。

初期 sandbox 無法存取 Docker named pipe，也阻擋本機 socketpair；不能把它算成應用程式失敗或測試成功。經一般 Windows 使用者權限執行本機測試後，Engine 正常。使用者另確認 Docker Desktop 已啟動。本輪實測 Desktop 4.97.0、Linux Engine 29.9.2、amd64、核心 6.18.54.1-microsoft-standard-WSL2；沒有修改 daemon、防火牆、DNS 或 CA 信任。

| 新部署 | 用途／結果 | 目前狀態 |
|---|---|---|
| A：`nb-727048e21f0847d780741f540037aa55` | `https://127.0.0.1:8443`，兩個隔離網路 fixture | Web／ingress 目前exited，policy最後確認disabled，兩個fixture停止保留 |
| B：`nb-26dc5cb8806448bdac97b3419360cd70` | `https://127.0.0.1:9443`，真正平台 E2E | Web／ingress 目前exited，policy最後確認disabled，Rental 1確認停止；本次workers已安全停止 |
| helper 隔離原型 | 固定 Image、network none、private PID namespace | 9 個診斷容器全部 exited／Pid 0，保留證據 |

每個部署均使用新的 marked DB、namespace、state／secrets Volumes。A 已有 fixture，未拿來重跑要求全新 namespace 的平台 E2E；另建 B。入口階段最後唯讀核對 A／B 嚴格HTTPS都成功、policy關閉、runtime停止；reader續作後最新服務狀態是exited，未重開服務。[當次完整狀態](evidence-2026-10-28/final-protection-state.json)。

## 2. 入口架構、信任邊界與安全限制

```mermaid
flowchart LR
    B[Windows Chrome／Edge] -->|127.0.0.1:9443| P[Docker Desktop Port Publishing]
    P --> I[ingress：普通 NAT front]
    I -->|backend internal＋isolated；原樣 TLS bytes| W[Web：TLS 終止＋Django＋ASGI Proxy]
    W -->|Rental A 專用 internal＋isolated| JA[Jupyter A：8888]
    W -->|Rental B 專用 internal＋isolated| JB[Jupyter B：8888]
    W --> D[(本次新 DB／加密快照 Volume)]
    H[Windows Agent／watchdog] -->|Bearer HTTPS| P
    H -->|本機 named pipe| E[Docker Engine]
```

只有 ingress 接普通 NAT front 並發布 `127.0.0.1:<登記 Port> → 8443/tcp`。沒有發布 `0.0.0.0`、LAN IP 或 IPv6。Web 沒有 Host Port，只接 internal＋isolated backend 與各 Rental 專用 internal＋isolated 網路；每個 Rental 網路只有指定 Jupyter 和本部署 Web。ingress 不加入 Rental 網路。資料庫是 Web 的新 SQLite 資料檔，沒有獨立資料庫 TCP listener。

Gateway 是受限制但有網路出站能力的元件。它只轉送到登記的 Web 私有 IPv4:8443；沒有任意 upstream、HTTP 路由選擇或 TLS 私鑰。UID10001、read-only rootfs、drop ALL、no-new-privileges、固定 seccomp、ip_forward=0、runc、init、0.25 CPU／128 MiB／PID32，不掛 Volume／Host 路徑／Docker socket／named pipe。Web 為 UID10001，Jupyter 為 UID65532；Jupyter 固定 1 CPU、1 GiB RAM、memory+swap 1 GiB、PID128、64 MiB／8192 inode tmpfs、零 Host Port。

**普通 NAT 不是出站 ACL。** 實測 Gateway 可以連 Windows Host 的受控 listener，也能以 literal IPv4 連 Internet `1.1.1.1:443`。DNS 設定、無 capabilities 和 ip_forward=0 都不會消除這個能力。若 Gateway 被入侵，仍可能發起出站／橫向連線、觀察 TLS 流量大小與時間、造成 DoS；TLS 不保護可用性。固定目標限制正常程式行為，不是失陷後的防火牆。這項風險只在使用者核准的本機 CPU 範圍接受，沒有公開部署背書。

Docker 管理權只在 Windows Agent／watchdog 與本機管理者。Web／ingress／Jupyter 沒有 Docker socket、SDK 或 `DOCKER_HOST`。實測候選 Host／VM／bridge gateway 的 2375／2376 均不可達，且 Desktop 的 `ExposeDockerAPIOnTCP2375=False`。**沒有服務監聽不能證明完整防火牆策略**，因此這裡只宣稱測得候選端點不可達；不把它外推成所有管理端點永遠隔離。本機 Docker 管理者仍是受信任根，可 inspect／exec／改網路，不在此威脅防護承諾內。

## 3. 一次連線實際怎麼走

1. Windows 瀏覽器連 `https://127.0.0.1:9443`。Docker Desktop 的 Windows backend 將 published Port 流量送入 Linux VM 的 ingress。一般 Windows 使用者不需要直接路由到容器私有 IP。[Docker Desktop 官方網路說明](https://docs.docker.com/desktop/features/networking/)。
2. ingress 接受一條 TCP，再建立到 Web:8443 的另一條 TCP，雙向搬運 bytes。**兩條 TCP 之上仍是一段瀏覽器到 Web 的 TLS 對話**；Gateway 不解密、不簽憑證，也不把 HTTP 改成 HTTPS。TLS 的伺服器私鑰在 Web 唯讀秘密 Volume。
3. 瀏覽器檢查 CA 信任、hostname／SAN、期限。通過後才把 HTTP 內容加密送給 Web。Host 工具用本次 CA 明確驗證；錯 CA、錯 SAN、過期皆失敗。只把 Web 啟動期間的 EOF／連線錯誤做最長 30 秒重試，其他 SSL 錯誤立即失敗。
4. 平台 origin 登入後，Django 保留 Session、CSRF、owner 檢查。建立 Rental 的 POST 經 CSRF；Scheduler 分配、Agent 領取 claim，以固定 DockerExecutor 啟動容器；中央 report 後，Web 獨立建 kernel、執行隨機 Python、讀寫檔案、核對安全證據，才提交 ready。running／Port 通不算 readiness。
5. 所有者點開 Notebook 時，平台發 30 秒一次性 grant，以 POST 送至 `https://<runtime UUID>.nb.localhost:9443/__launch`。此 hostname 用同一個 loopback 入口及涵蓋 wildcard 的憑證；Web 依 Host 選 runtime，不讓瀏覽器指定內部 IP。grant 消耗後設定 host 專屬 Secure／HttpOnly cookie，再由頁面連到 `/lab`。
6. Web ASGI Proxy 檢查原 Session、owner、runtime／generation、grant、租期、Host／watchdog freshness，以及 Origin／XSRF、路徑與大小限制；再從登記的 Rental 私有網路連指定 Jupyter:8888。內部 HTTP／WS 是第二段新連線，依靠受控私有網路隔離；沒有在本輪新增內部 TLS。
7. Jupyter token 只由 Web 伺服器端注入；不放公開 URL、不讓使用者 Cookie／Authorization／Forwarded header 控制 upstream，也不將 Jupyter Set-Cookie 回傳。Kernel 的文字和二進位 WebSocket 經 Web Proxy，再經原 TLS/TCP 入口回到瀏覽器。[Jupyter 官方 binary 協定](https://github.com/jupyter-server/jupyter_server/blob/main/docs/source/developers/websocket-protocols.rst)。
8. 既有 HTTP／WS 每秒重新驗證存取。到期先拒絕入口，Agent／watchdog 停止精確身分的 runtime，Docker 確認物理停止後才能 ended。原設計還包括加密快照與 owner ZIP；本輪證實該保存步驟失敗，故不能允許繼續租借。

## 4. 修改檔案與核心函式

以下路徑相對於交付副本 `GPU_RENT_JUPYTER_TCP/`。完整舊／新檔案 hash 差異見 [SOURCE_CHANGES.json](evidence-2026-10-28/SOURCE_CHANGES.json)，交付全表見副本的 `SOURCE_SHA256.json`。

| 檔案 | 核心函式／作用 |
|---|---|
| `config/jupyter_urls.py`、`notebooks/test_router.py` | 明列 login／logout／rentals／notebooks；移除繼承 `/admin/` 與舊 `/agent/`；必要新機器 API 繼續要求 Bearer |
| `gpu_hosts/jupyter_executor.py`、對應測試 | `_validate_web`／`_validate_ingress`／`_deployment_bridge`／`_fixed_host`：比對完整 Network ID、attachment ID、精確登記 Port、實際 ports、安全參數與成員 |
| `docker/web/ingress.py`、`tools/test_ingress.py` | 沿用 `Relay`；`pump`／`idle_guard` 改共用雙向活動時間，修正單向下載持續有資料卻被 idle 截斷；保留 bounded drain／close／32 連線上限 |
| `tools/jupyter_ingress.py` | `context_digest` 使用跨 Windows/Linux 一致的 POSIX 字串排序；`load_web_image` 綁 Image／context／四份原始審查證據；`probe_https` 嚴格 TLS；`require_snapshot_qualification` 在缺實際 tmpfs／ZIP 資格時拒絕啟用 |
| `tools/jupyter_deploy.py` | `build_web` 比對建置前後來源；`registered_executor` 共用載入；`verify_ingress` 做結構＋真 HTTPS；`enable_policy` 先經快照資格 gate |
| `tools/run_jupyter_agent.py` | 共用同一份 executor 載入與精確部署身分，不另開一套網路設定 |
| `tools/run_jupyter_e2e.py`、`tools/jupyter_e2e_checks.py` | 真 HTTPS／CSRF／第二 owner／管理路由／Python／binary WS／檔案／撤銷／到期／ZIP；fixture 僅允許新 marked DB；失敗保留保護 workers |
| `tools/jupyter_ws_v1.py`、`tools/test_jupyter_e2e.py` | 有界 Jupyter v1 binary 編解碼與 buffer roundtrip；錯 CA／SAN／過期及資格 gate 測試 |
| `tools/verify_jupyter_network.py` | 同時有正向對照的 Host／Internet／Docker TCP／跨 Rental 測試；先寫 create intent，失敗仍能精確找回 fixture |
| `tools/jupyter_validation_cleanup.py`、`tools/test_validation_cleanup.py` | 每筆停止獨立、最多兩次；inspect／停止未知強制失敗並列出待救援身分；policy 可能啟用後，不以缺 Rental ID 為由終止保護 workers |
| `notebooks/test_services.py` | 舊協定閘測試明確使用原 URLConf；專用 Jupyter URLConf 仍拒絕舊路由，不為回歸測試重新開放它 |
| README、入口文件、來源 manifest | 更新本輪實際狀態；舊報告保留歷史定位 |

`notebooks/proxy.py`、既有 kernel readiness、`jupyter_agent.py`、watchdog 保存與 WorkspaceStore 的正式演算法未為原型改寫；原 Session／owner／CSRF／token／grant／WebSocket／租期與撤銷檢查保留。原型只在獨立目錄，未加入正式 Image。

最後審查指出兩個工具收尾缺口：第一筆停止失敗會跳過其餘 fixture 且可能留下 PASS；建立 POST 結果不明時，`rental_id=None` 會錯停 workers。本輪已修正，新增六個失敗路徑測試（含Engine連線失敗保留BLOCKED摘要）；Docker／網路故障注入的完整 live 組合仍 **NOT RUN**，不將 mock 單元測試當作物理故障測試。

## 5. Image、來源與弱點

| 項目 | 固定值 |
|---|---|
| Web／ingress Image ID | `sha256:34343c038a382c427afebaf0f2d99aabd8b309c2d0db260d4206aa3bb15e7a44` |
| Web build context SHA256 | `d1d71c5ae46b532fa7d313875afab160c57f7bf0b2a4367bc2d898b752d6861c` |
| Jupyter Image ID | `sha256:c0d293a63f3aa87d9f5160e803b21b633509205c450087805b4b675f938f74cd` |
| Jupyter profile source SHA256 | `29b9eb9be4274d14a22b6f6992ce907e8c9a7c7d647c29df30dfb45fd2e0460f` |

Web／ingress 在 relay 修正後重新建置並重新掃描。Jupyter 固定 Image 重新做獨立 kernel／安全資格與掃描，沒有把無關的重建當成新增資格。兩個 OS scan 均為 **Critical 0、High 44、Medium 58、Low 61、Unknown 1、fixable 0**，scanner exit 1；Web／Agent／Jupyter 三份 Python audit 均 exit 0，當時未報已知相依漏洞。不是零漏洞，也不保證未來仍如此。

High 涉及 ncurses CLI、systemd-homed、特權 ACL caller、mount／nsenter 與 Perl Archive::Tar 等攻擊前提。實物確認相關 privileged tools／setid／Archive::Tar 缺席、caps=0、seccomp=2、NoNewPrivs=1；固定角色仍保留核心／容器隔離風險。詳細條件與原始證據見 [本機風險審查](evidence-2026-10-28/web-risk-review.md) 及 [掃描摘要](evidence-2026-10-28/audit-summary.json)。掃描使用本機匯出 Image tar、下載公開弱點 DB 後離線掃描，未上傳 Image／SBOM，未以跳過 scan 當成功。

來源 manifest 是檔案完整性清單，**不等於新的安全核准**；資格紀錄另外綁定 Image、context 及原始審查證據。之後修改 runtime／Web context，必須重新建置／審查；不能只換 manifest。

## 6. 原提案 A1～A12 的實際結果

PASS 僅用於表內已描述範圍。NOT RUN 是沒執行；BLOCKED 是安全／信任前置條件不滿足；FAIL 是已執行且不符合。

| 驗收 | 本輪結果 | 證據與尚未覆蓋部分 |
|---|---|---|
| A1 資料保護 | **原DB／容器等PASS；續作Network ID有差異** | 原 DB 172032 bytes／SHA256 相同；舊交付184檔不變；baseline134容器、14 Volumes、24 Image IDs仍在；原入口階段15 networks全在，reader續作後14個Network IDs仍在、1個有差異，見第9節。沒有刪除命令。 |
| A2 Image 資格 | **PASS，限本機條件風險接受** | 新 Web／ingress 固定 ID／實際 context／raw evidence 綁定；雙 Image 新 OS scan／三 Python audit；Jupyter 真 kernel、ENOSPC、安全資格通過。有44 High；快照資格另外 BLOCKED。 |
| A3 結構驗證 | **PASS** | A／B 真 inspect、精確 loopback Port／完整 network IDs／成員／mounts；錯 Port、network身分、process限制等負向單元測試拒絕。 |
| A4 入口與 TLS | **PASS：嚴格 TLS 範圍** | Windows Host 經真 relay HTTPS 登入頁；錯 CA、SAN、過期、plain HTTP 被測試拒絕。完整 hostile-header／Host 組合有應用測試；所有組合的 live Docker 注入 NOT RUN。 |
| A5 外部邊界 | **部分 PASS；獨立 LAN NOT RUN** | inspect 無 IPv6／全介面發布、Web／Jupyter零發布。使用者無第二台電腦；LAN來源連Windows／直接私有IP的完整實測未執行，不能聲稱 LAN 驗收通過。 |
| A6 Docker／網路隔離 | **部分 PASS；受控第二 LAN target NOT RUN** | Gateway→Host nonce／Internet正向；Web與兩個runtime同目標負向；Web→兩Jupyter正向；跨Rental雙向、ingress→Jupyter、Rental→backend負向。Docker候選2375／2376不可達；非全面防火牆保證。 |
| A7 測試可信度 | **PASS：已執行的 Host／Internet／私有網路範圍** | 同一listener回不可猜nonce證明真Host路徑；Internet literal IPv4成功對照；不把 DNS失敗當隔離。本機DNS有錯誤公共解析，未對該無關位址探測。 |
| A8 管理路由 | **PASS：單元＋本次live路徑** | `/admin/`及舊`/agent/`真HTTP404；session不能授權新機器API（403）；合法Agent／watchdog Bearer實際運行；細部分權／錯憑證由測試覆蓋。 |
| A9 授權與撤銷 | **部分 PASS；Host／watchdog失聯live NOT RUN** | 真 owner／匿名／第二owner／grant重放；真logout、改密碼、generation、expiry WS及logout長HTTP撤銷。其餘Origin／XSRF／路徑／token／期限等由應用測試覆蓋；不是所有故障組合的live證據。 |
| A10 Relay可靠性 | **部分 PASS；長時間Lab／WS soak NOT RUN** | 真TCP binary保真、TLS、連線上限、idle、取消／close；連續單向資料超過縮短idle期限的回歸已通過；實際48MiB stream撤銷成功。沒有數小時真Lab驗收。 |
| A11 完整平台 E2E | **FAIL；後續啟用 BLOCKED** | 真鏈路跑到ready及ended，但ZIP缺`e2e-lesson.txt`；不能宣稱保存或完整E2E通過。 |
| A12 真瀏覽器／回歸 | **BLOCKED：瀏覽器信任；回歸 PASS** | 真Windows Chrome嘗試回`ERR_CERT_AUTHORITY_INVALID`，未略過；使用者表示將人工信任，尚未確認完成。真Lab／Strict cookie／瀏覽器執行 NOT RUN。最新151／151與本輪原流程76／76通過。 |

最新新功能完整測試 **151／151 PASS，0 skips，25.524秒**；原流程 **76／76 PASS（含3個live Docker smoke），28.181秒**。所有測試資料庫都由安全 launcher 建新目錄；日誌中的「Destroying test database」只針對它新建的測試 DB，不是原 GPU_RENT。較早失敗與145項版本均保留，沒有改寫為成功。[最新完整日誌](evidence-2026-10-28/tests-final-151.log)、[本輪原流程日誌](evidence-2026-10-28/tests-legacy-76.log)。

平台 Rental 1 runtime 為 `7d6f28c917c44b7792a9144ba07ee0ef`，完整容器 ID `f7b6fc158bb209d9ae976bbbd3197697a800a4fc18ac8f7fa0952789d39e5f35`。觀測 `queued→starting→ready→stopping→ended`。真 kernel 收到文字 reply／idle，binary protocol 協商及256 bytes buffer往返一致。logout WS 0.951秒、改密碼1.944秒、generation0.962秒、expiry1.974秒內以4403關閉；4秒是本測試容許上限，不是普遍效能承諾。logout進行中的50,331,648-byte HTTP只取得15,335,424 bytes，約1.028秒截斷。[完整 FAIL 摘要](evidence-2026-10-28/e2e-platform-fail.json)。

## 7. 保存失敗的根因與本輪原型

既有 Agent 保存流程是 pause→Docker `get_archive('/workspace')`→既有 validator／AES-GCM→unpause。新的 network=none 診斷容器內，真檔案前後 SHA256 相同；rootfs的`probe.py`可擷取，但 tmpfs `/workspace` 在 running／paused 兩種情況都只得到空目錄。平台ZIP因此為空。這不是上傳稍慢，延後讀ZIP無法補救。[根因原始結果](evidence-2026-10-28/tmpfs-archive-diagnosis.json)。

已撤銷本次 policy，在確認所有本次 runtime 停止後才停本次 workers；保留 Image、Volumes、容器及失敗證據。Host部署工具與E2E在前置階段要求精確 tmpfs／ZIP bytes資格，沒有則exit2／BLOCKED；沒有製造合格證明或用原型成功替代。[啟用被拒絕](evidence-2026-10-28/activation-blocked.json)、[E2E前置被拒絕](evidence-2026-10-28/e2e-blocked.json)。

使用者只核准固定容器內 helper 的隔離原型與安全設計。本輪在原有 UID65532、network none、private PID namespace、原 seccomp、drop ALL 等限制內測試：正常 tmpfs→有界tar→既有 validator→ZIP的bytes一致；symlink／FIFO／hardlink／不安全檔名／超額等拒絕；一般例外與SIGTERM會恢復。**但同UID程式可在凍結前設POSIX timer送SIGCONT**：同一PID7/start498822，前後都是T（停止態），1.35秒內counter卻0→4，且tar仍通過validator。正常roundtrip不證明停寫可信。[timer官方語義](https://man7.org/linux/man-pages/man2/timer_create.2.html)、[SIGCONT官方語義](https://man7.org/linux/man-pages/man7/signal.7.html)。

SIGKILL無法執行finally，原型也實測到worker仍停止態，再由Host核對自己的容器身分後停止。9個容器全部停止保留；283份原型檔案hash離線核對一致。完整敵對程式安全／可信point-in-time資格仍 **BLOCKED**，沒有改寫正式collector／Image／seccomp／qualification。

## 8. 未完成項目與需另行確認的邊界

1. **安全快照的新方案**：需先建立不受Notebook同UID控制的讀取與持續停寫邊界，再取得完整加密保存／最終ZIP bytes證據。現原型不能整合。
2. **原先候選；其後已另行核准並完成原型，結果見第9節**：把受信任reader放到另一個network-none／cap-drop-ALL／read-only helper容器，研究在runtime被Docker cgroup pause時，能否經受控共享PID namespace讀`/proc/<固定PID>/root/workspace`。PID namespace決定看得到哪些程序；cgroup freezer決定哪些程序被一起凍結，兩者不同。[核心cgroup文件](https://docs.kernel.org/admin-guide/cgroup-v2.html)。這新增跨容器PID可見性與proc存取面，超出本輪private-PID原型授權；沒有實作、沒有加capability或Host mount去讓它通。需另行核准隔離原型，先驗證kernel權限與攻擊面；不可因可讀就直接整合。
3. **真Chrome／Edge**：人工CA信任尚未確認；[人工步驟](MANUAL_BROWSER_CA_STEP.md)。即使信任完成，也只能先檢查安全的登入頁，不能在保存BLOCKED時啟用新Rental來湊A12。新保存方案合格後，才用新namespace重做完整瀏覽器E2E。
4. **獨立LAN來源／受控第二LAN目標**：按使用者回覆NOT RUN。沒有修改全域防火牆或發布LAN listener替代測試。
5. **長時間Lab、Host／watchdog失聯與多故障壓力**：live完整組合NOT RUN；不是用現有單元測試就算完成。
6. **剩餘OS弱點與Docker網段重疊**：44 High保留；本機自動IPAM曾配出與實體網段重疊的192.168.*網段。正向nonce避免把錯路由／DNS當隔離，但未改全域address pool；未來不同主機／版本需重新資格驗證。

原GPU_RENT DB最後仍為172032 bytes、SHA256 `db18bbc225da11cccb6cd2e468e3b19c7e5bf60abde8bc69e4e7018d83256125`；舊184個來源檔案與本輪開始相同。既有容器／Volumes／Images的baseline ID／名稱均仍存在；reader續作後的Network ID差異保留於第9節。公開交付不包含部署CA私鑰、server key、帳密、Bearer或Agent journal。

reader原型提出時的設計見 [原設計](SNAPSHOT_NEXT_DESIGN_2026-10-28.md)，其後使用者已明確核准，見[授權紀錄](SNAPSHOT_READER_APPROVAL_2026-10-28.md)。

## 9. 核准後續作：獨立reader原型的實測結果

本輪獲准共享指定診斷容器PID namespace的reader；仍network none、UID65532、caps0、原seccomp、read-only，沒有Host mount／Docker socket／Port。先由Docker凍結runtime cgroup，再建立另一個cgroup／mount namespace的reader，固定讀/proc/1/root/workspace。

可讀性gate實測frozen為runtime1／reader0，正確讀到tmpfs。最終矩陣三個case（正常、SIGCONT持續寫、SIGCONT寫後自停）的tar→原validator→ZIP bytes一致；timer-restop在1.6秒freeze內counter0→0，解除後變3。六種archive拒絕、reader例外、SIGKILL、SIGSTOP九個case均未輸出成功archive，最後確認停止。本階段30個新容器全部停止保留（成功矩陣24個，加可讀性2個、失敗傳輸2個、提前解凍負向2個）。

首次傳輸用Docker文字logs導致tar10240→14336 bytes；保留BLOCKED證據。成功版本改有界raw attach＋reader logging none，並核對內外archive Hash。正常bytes結果不代表大尺寸／完整敵對程序安全；正式資格、加密保存／中央上傳與平台E2E仍BLOCKED，未修改collector或啟用policy。

環境與保護差異：開始時Desktop已退出、pipe缺席，未建立任何容器；正常啟動已安裝Desktop並確認Engine後才新建原型。原DB、舊184檔、baseline134容器／14Volumes／24Image IDs均保留。舊Network ID 11d1a98404ac0173643fe7ec6a50568a598a70d27b3a87bafe98009111f1b1be不在；目前default bridge為0c71d95c2abc73caf26f0057ab6f9144b8df40050a6f4baac2a59f9d318f75a0。其餘14個baseline Network IDs及A／B專用front／backend IDs仍在。與Moby啟動時重建default bridge的行為相符，但舊baseline無名稱映射，不能把推測寫成已證實。原baseline及初次FAIL都保留，沒有重建網路補齊。

A／B Web／ingress目前exited，沒有重新啟動；先前HTTPS PASS仍是當次有效證據，但目前沒有可用listener。CA人工信任與完整真瀏覽器仍未完成；LAN對照仍NOT RUN。150→151的應用測試修正後，本階段只寫隔離原型與文件，正式執行原始碼未變。

詳見[reader完整報告](SNAPSHOT_READER_PROTOTYPE_REPORT_2026-10-28.md)與[原始證據／獨立核對](reader-prototype-evidence/INDEX.md)。下一步[正式整合設計](SNAPSHOT_INTEGRATION_PROPOSAL_2026-10-28.md)列出新reader Image／窄executor、Agent／watchdog恢復順序、加密／配額、資格與A1～A12驗收；尚未核准或實作。

另補驗Host提前解凍：同UID／caps0的runtime成功SIGKILL共享PID namespace的reader，exit137且無tar。它是負向邊界反例，證明正式方案必須先確認reader停止才unpause；不是可跳過凍結順序的核准。完整memory／fd／ptrace壓力仍NOT RUN。
