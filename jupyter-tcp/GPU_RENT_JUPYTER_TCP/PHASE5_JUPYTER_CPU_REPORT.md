# Phase 5 CPU JupyterLab 實作與驗證報告

> 此文件保留2026-10-23歷史紀錄。2026-10-27已升級Engine29.9.2、完成a4／最終Web Image檢查及112項新增測試；完整E2E仍因internal前端未發布port而被阻擋，未建立平台Rental。請先看 [最新續作報告](PHASE5_RESUMED_REPORT_2026-10-27.md)，不要把下文「尚無approved-profile」等歷史狀態當作目前狀態。

日期：2026-10-23，Asia/Taipei。交付位置為這次聊天工作區的 `outputs/GPU_RENT_JUPYTER`，沒有覆蓋桌面原專案。

**結論：已交付安全開發版與通過測試的核心程式，尚未完成／核准可使用的完整 Notebook 租借部署。** Engine 27.2.0 不符合 ≥28 的部署門檻，OS 漏洞掃描未完成；最終 Web／HTTPS／Windows 瀏覽器／完整 CPU E2E 仍需驗收。`GPU_ENABLE_DOCKER_REPORTS=False` 保持不變，沒有產生用來放行的 `approved-profile.json`。

## 實際測試結果

| 真正執行的驗證 | 結果與範圍 |
|---|---|
| 原有 76 項 | 76 通過，含 3 項真正 Docker CPU smoke；不是只跑 mocks |
| 最終完整專案、legacy 設定、Docker opt-in | 發現181項，152通過／29需notebooks設定而跳過；0失敗 |
| 新 Jupyter 設定下的新增測試 | 105／105通過，0跳過、0失敗；與上一列有重疊，不相加成286項 |
| Django `check` | 0 issues |
| `makemigrations --check --dry-run` | No changes detected；只連新的 marked DB |
| 真正 Jupyter Image a3 | 認證 health、真正 Python kernel／WS、隨機nonce、file roundtrip、UI token缺席、日誌 token缺席、安全探測全部通過 |
| 真正工作區硬限制 | 在 Python kernel 寫滿容量及檔案數，皆得到 ENOSPC；不是只看 inspect |
| 真正 Web 候選 Image | Linux hash lock建置成功；UID10001、無Docker SDK/socket、IP forwarding=0通過；是Image-only探測，未啟動Django平台 |
| Python dependency audit | 固定Jupyter lock 的pip-audit未發現已知弱點；不代表OS安全 |
| Docker Scout OS audit | 失敗／阻擋：工具要求Docker登入，沒有OS通過報告，也沒有偽造pass |
| 完整部署preflight | 明確BLOCKED，exit2：Engine27.2.0，要求Linux Engine≥28；尚未建立Web部署、DB volumes或平台Rental |
| 真正平台 HTTPS→Scheduler→Agent→Docker→ready／proxy | 尚未執行；不能用Image-only或test client代替 |
| Windows瀏覽器TLS／localhost／Strict cookie／完整Lab UI | 尚未執行 |
| Windows服務監督、管理者新Rental還原、GPU | 尚未執行 |

單元測試中的中央API／DB狀態使用 Django test client，Docker SDK 邊界使用 mocks。`test_readiness.py` 真的開 loopback HTTP／WS server，但該上游是協定 fixture；`test_proxy.py` 真的經socket連上游，前端是ASGI測試harness、DB授權邊界另行測試。它們證明各自範圍，沒有證明已部署的TLS或真Jupyter整體鏈路。

真正 Jupyter 測試獨立容器：`5014cf9aa83bb0da7330f172ca68a03db985d44fed228071a62cc098c212f1a0`，Image `sha256:7ea7395c6c019ecc72b452a3bef30c443dd5518f876f3a56df47869daf2f93be`。使用network=none、無公開port，已確認Running=false／Pid=0並保留。Web Image資格測試容器：`675263ee9f9cf163d2aea80a3affc7b55b635a7a7c1b52073ec5055706093c38`，也已停止保留。Web候選是較早準備的來源快照，只用於依賴／隔離資格測試，不能當作最終部署Image。

曾經失敗並修正的實測也保留：a1在唯讀root下用Docker archive寫入憑證失敗；a2可健康執行但Lab頁面500，原因是模板token參數重複。改為固定exec STDIN、修正模板namespace後a3通過。沒有靠取消read_only、改privileged或略過認證來修正。

## 檔案與原因

完整逐檔清單見 [CHANGED_FILES.md](CHANGED_FILES.md)。重點如下。

| 檔案／群組 | 用途 |
|---|---|
| `config/settings.py` | 加入受限秘密檔案讀取，舊預設行為保留 |
| `config/jupyter_settings.py`、`jupyter_test_settings.py`、`jupyter_urls.py`、`jupyter_asgi.py` | 明確opt-in、新DB marker／namespace／金鑰、host專屬cookie、TLS Host分流、上傳預算與排程迴圈 |
| `rentals/forms.py`、`views.py`、`templates/rentals/detail.html`、`services/scheduler.py` | CPU選項、入口／下載／最後保存時間，以及Jupyter Host policy分配條件 |
| `gpu_hosts/services.py` | 舊Agent不能領取Jupyter工作；新Agent能在Host停用時繼續領停止工作 |
| `gpu_hosts/jupyter_profile.py`、`docker/jupyter-cpu/*`、`docker/security/*` | 固定profile／digest／hash lock、受限Jupyter入口、安全／kernel probes、Moby seccomp及授權 |
| `gpu_hosts/jupyter_executor.py`、`docker_provision.py`、`jupyter_stop_executor.py` | Host端固定Docker建立／認證注入／檢查；watchdog只停止，不依賴Web在線才能初始化 |
| `gpu_hosts/workspace_store.py`、`jupyter_journal.py` | AES-GCM、Windows ACL、OS鎖、不可刪歷史快照、額度與加密journal |
| `gpu_hosts/jupyter_agent.py`、`jupyter_watchdog.py` | HTTP領工作、持久化去重／對帳、週期／最後保存、到期與獨立停止、pending upload恢復 |
| `notebooks/models.py`、`migrations/0001_initial.py` | 新增policy、runtime、grant、gateway session、checkpoint表；沒有改寫Rental schema或原資料 |
| `notebooks/services.py`、`agent_views.py`、`workspaces.py` | 窄ready閘、Host認證協定、正式stop claim、加密快照接收／序號／配額 |
| `notebooks/access.py`、`views.py`、`proxy.py`、`proxy_policy.py` | 所有者入口、一次性grant、原登入session、HTTP／binary WS、Origin／XSRF、路徑與撤銷 |
| `notebooks/readiness.py`、`kernel_protocol.py`、`maintenance.py` | 真Python證明、nonce／parentID／reply／idle、排程／過期撤銷 |
| `notebooks/management/commands/*` | 只對新marked DB seed、明確enable policy、限定測試Rental的到期注入 |
| `tools/prepare_jupyter.py`、`jupyter_deploy.py`、`run_jupyter_*.py`、`verify_jupyter_image.py`、`test_jupyter.py` | 可重現的新資料準備、部署閘、Agent／watchdog、真HTTP E2E工具、Image資格及獨立DB測試 |
| `requirements-web.*`、`requirements-agent.*` | Web不含DockerSDK；Host才裝Docker；固定版本及hash |
| 新測試檔與文件 | 回歸、安全、故障、協定、配額與操作證據 |

原 `executors.py`、`agent_worker.py`、舊76項測試及舊CPU smoke Image來源保留；新Jupyter用獨立模組，避免改變既有模擬行為。

## 核心函式如何運作

| 函式／方法 | 初學者可理解的責任 |
|---|---|
| `create_jupyter_run`／`load_jupyter_run` | 建新UUID測試資料夾；讀取時確認marker、固定DB名及無連結，拒絕回退原DB |
| `validate_engine`／`load_profile`／`runtime_identity` | 確認Engine版本、審查過的immutable Image及來源hash；推導固定名稱／labels |
| `JupyterDockerExecutor._validate_web`／`_network` | 確認真正Web容器身分、mounts、權限及本機HTTPS；建立／核對每Rental的隔離網路與成員 |
| `start_runtime`／`provision_runtime` | 只用固定參數建立一次容器；將秘密透過STDIN交給固定程式，不放Docker env／argv |
| `security_evidence`／`stop_runtime` | 同時查inspect與容器內UID、capabilities、seccomp、tmpfs、網路；停止後查終止狀態，不把unhealthy當作已停 |
| `JupyterStopExecutor` | watchdog可在Web離線時使用的停止介面；不建立或重啟 |
| `protected_directory`／`exclusive_lock`／`write_private` | 驗證Windows ACL或Linux mode、OS獨占鎖、完整落盤後原子發佈；不能靠chmod假裝WindowsACL成立 |
| `seal`／`unseal` | AES-GCM加解密並驗證資料完整性；不同namespace／runtime／序號不能互換 |
| `validated_files`／`export_zip` | 驗證有界tar內所有路徑、檔案類型、容量與數量，再產生attachment ZIP，不在主機extract |
| `WorkspaceStore.reserve_runtime`／`checkpoint`／`read` | 先預留最後保存額度；安全接收、去重、加密存檔；讀取再次驗證 |
| `Journal.lock/read/write` | 在跨程序鎖內讀寫加密控制記錄，保存token、固定ID、期限及待重送工作 |
| `HTTPSAgentTransport.post/upload` | 檢查指定CA、禁止redirect／環境proxy、限制大小；Agent和watchdog憑證權限分開 |
| `JupyterAgent.poll`／`reconcile` | 心跳、領一次工作、先保存身分再建立；回覆遺失時查中央lease，不重建容器或重設租期 |
| `_ready_deadline` | 只有有效的中央ready回覆能由bootstrap租約轉正式租期；不延長已提交期限，不復活已停止環境 |
| `checkpoint`／`_save_checkpoint`／`retry_final_upload` | 暫停／保存／解除暫停；最終資料停止後才上傳；網路恢復後重試已保留檔案 |
| `JupyterAgent.stop` | 先取得正式stop claim並撤銷入口，保存本機最後版本，確認Docker停止後才回報 |
| `Watchdog.enforce_deadlines`／`network_tick`／`tick` | 獨立執行本機到期停止；HTTPS在另一執行緒、每回合有界重試，不堵住本機期限檢查 |
| `policy_for`／`claim_jupyter_job` | 限定明確核准且watchdog在線的Host；先停止舊工作，舊Agent拿不到新profile |
| `prepare_ready`／`commit_ready` | 先核對claim與新鮮安全證據，在交易外真執行Python；最後再短交易確認狀態沒有改變才ready |
| `request_stop`／`report_runtime`／`leases_for` | 對自己的runtime取得stop claim；依停止結果更新狀態；只回傳本Host租約，不回其他Host資料 |
| `verify_python_kernel`／`ProofCollector` | 建真正kernel，檢查隨機nonce、同parent message、成功reply和idle，以及檔案／安全證據，最後刪除自己的probe kernel |
| `issue_launch_grant`／`redeem_grant` | 發行綁user／session／runtime／generation的一次性30秒憑證，DB只存hash；原子消耗防重放 |
| `authorize_runtime`／`_active` | 每次重查所有者、原登入、密碼變更、租期、撤銷與Host／watchdog新鮮度，秘密只留伺服器 |
| `valid_route`／`proxy_application`／`guarded_http` | 固定Notebook路徑，轉送必要HTTP與WS；Origin／XSRF／大小／並行限制，持續檢查撤銷 |
| `reserve_workspace`／`receive_checkpoint`／`download` | 先封存資料金鑰與預留中央空間；驗證上傳及不可變序號；結束後仍限所有者下載 |
| `maintenance.tick` | 定時排程、過期轉stopping、撤銷generation；本身不能確認Docker已停止 |
| `prepare`／`preflight`／`start_web`／`seed_jupyter` | 準備全新測試部署、檢查門檻、只掛新volumes、只對新DB建資料；失敗保留可調查資源 |

## Fake、CPU smoke、CPU Jupyter 的差別

| 項目 | FakeExecutor | 原CPU DockerExecutor | JupyterDockerExecutor |
|---|---|---|---|
| 真容器 | 無 | 有 | 有 |
| 用途 | 可預期的模擬／既有測試 | CPU smoke健康服務 | Python Notebook工作環境 |
| runtime mode | fake | docker | jupyter-cpu-v1 |
| 網路 | 不需要 | network=none | 每Rental隔離網路，只連Web；無Host Ports |
| 資料 | 模擬 | 無Notebook工作區 | 64MiB tmpfs＋AEAD快照 |
| ready | 原模擬規則 | 保持被舊安全閘拒絕 | 精確profile＋證據＋獨立Python驗證；未核准Image則拒絕 |
| 入口 | 模擬頁面 | 不開Jupyter | 所有者／session授權的HTTP／WS代理 |

## Rental 狀態與故障

下表是已以單元測試驗證的狀態機；不是本機完整Jupyter部署的實測觀測歷程。

| 情況 | 狀態變化 |
|---|---|
| 正常流程 | queued → starting → ready → stopping → ended |
| 啟動／readiness失敗、確認停止 | queued → starting → failed |
| 啟動失敗、停止失敗 | queued → starting → stopping，重試確認後failed |
| 曾ready、到期／配額／保存錯誤，停止失敗 | ready → stopping，重試確認後ended |
| ready回覆遺失 | 可能starting或中央已ready；Agent保留ID、查lease；不重建、不延長；超過bootstrap期限後正式要求stop claim |
| 入口／Host失聯 | 入口拒絕；不能直接改ended或釋放設備 |

ended／failed表示這筆租借不再占用「active Rental per GPU」唯一限制；歷史的assigned_gpu關聯仍保留，不需要刪資料或清空FK。容器unhealthy、paused、網路失聯，都不能替代Docker停止確認。

## 原資料保護與審查

最後唯讀確認原 `C:\Users\user\Desktop\GPU_RENT\db.sqlite3`：172032 bytes，SHA256 `db18bbc225da11cccb6cd2e468e3b19c7e5bf60abde8bc69e4e7018d83256125`，與開發前相同。原54個Python來源全部與上階段基線一致。本次資料及秘密只在`work`的新UUID目錄；沒有對原DB執行migration／flush／seed。沒有對既有容器、Image、Volume或使用者檔案執行刪除／prune。

獨立審查發現並修正：失聯入口未撤銷、ready後錯用start failure、晚到ready與watchdog競爭、Docker實際RestartPolicy格式、watchdog最後保存、未變快照finalize、長HTTP撤銷、遺失ready回覆對帳、最終上傳重試及網路阻塞停止檢查。最後一項使用阻塞network event的真thread測試證明，本機到期停止仍能繼續。完整決策與代價在`docs/JUPYTER_IMPLEMENTATION_LEDGER.md`。

`put_archive`憑證注入方案已被實測推翻；新方案回到核准設計的exec STDIN。Bootstrap改用載入Notebook origin的中介文件，避免依賴跨站redirect的Strict cookie行為；代價是多一次點擊，瀏覽器驗收仍待完成。暫停後取得一致檔案位元組，不保證使用者任意程式／資料庫的應用層一致性；反覆停止失敗後的新增修改也不能保證永遠有保存空間。

## 手動重現與下一步

PowerShell完整步驟、技術解釋與前置條件見 [README_JUPYTER_CPU.md](README_JUPYTER_CPU.md)。現在可以跑單元、舊Docker smoke及private Image kernel測試；完整部署應先升級Engine、完成OS掃描與審查、重新prepare／build最終Web，再驗證真TLS／瀏覽器與網路隔離。E2E工具live分支、Windows服務監督、管理者新Rental還原演練仍未執行，不因本次單元測試通過而省略。

NVIDIA主機才驗證Toolkit／驅動／CUDA、GPU device requests、真GPU運算／VRAM／隔離和GPU程序停止；其餘未完成的CPU部署驗證不需要等NVIDIA。
