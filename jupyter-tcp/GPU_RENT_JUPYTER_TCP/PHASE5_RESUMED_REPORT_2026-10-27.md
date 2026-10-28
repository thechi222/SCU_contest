# CPU JupyterLab 續作與實機驗證報告

日期：2026-10-27，Asia/Taipei。

**尚未完成可供租借者登入的完整部署。** Docker已更新、核心測試通過、新Image完成本機風險審查；真HTTPS E2E在入口網路被安全閘擋住，沒有建立平台Rental，也沒有宣稱ready。下一步的獨立TCP入口修訂已提出，尚待使用者核准。

## 真正執行的結果

| 項目 | 結果／證據 |
|---|---|
| 實際Docker | Desktop4.97.0、Linux Engine29.9.2／amd64；不是只更新CLI |
| 原有76項 | **76通過、0跳過、0失敗**，本輪完整一批，27.461秒，含3個真Docker CPU smoke；[log](evidence/2026-10-27-original76.log) |
| 新Jupyter測試 | **112通過、0跳過、0失敗**，8.613秒；原105項加7個回歸；[log](evidence/2026-10-27-new-tests.log) |
| Django／migration drift | check零問題、makemigrations --check --dry-run沒有新變更；只用新marked DB；[證據](evidence/2026-10-27-source-checks.json) |
| Python鎖定套件掃描 | Jupyter／Web／Agent三份pip-audit皆沒有已知弱點；不等於OS零漏洞 |
| 新Jupyter a4 Image | 實際認證health、WebSocket Python執行／nonce／file roundtrip、token不在HTML／日誌、64MiB與8192inode ENOSPC、安全身分通過；[證據](evidence/2026-10-27-image-a4.json) |
| 新Web Image | UID10001、無SDK／socket、IP forwarding0、零capabilities、seccomp2、NoNewPrivs1、0700私有目錄、readiness／serve來源hash均通過；[證據](evidence/2026-10-27-web-qualification.json) |
| OS掃描 | 兩個最終Image皆 **exit1：Critical0／High44／Medium58／Low61／Unknown1**；不改寫成零漏洞。8個不同High的受影響元件／特權前提經獨立審查，僅接受本機loopback CPU範圍；[風險判斷](docker/jupyter-cpu/OS_REVIEW_2026-10-27.md) |
| 原資料保護 | 原db.sqlite3為172032bytes、SHA256仍`db18bbc225da11cccb6cd2e468e3b19c7e5bf60abde8bc69e4e7018d83256125`；原54個Python檔全一致 |
| 真HTTPS完整E2E | **未通過**。有實跑並保留失敗結果，下面逐項列出；不能以112項單元／協定測試代替 |
| 已部署owner代理／到期停止／ZIP整體鏈路 | 尚未跑到，入口尚未可達；對應功能有單元與協定測試，沒有本輪完整部署成功證據 |
| Windows真瀏覽器／CA／Strict Cookie／Lab UI | 尚未執行；未自動安裝CA信任 |
| NVIDIA／GPU | 尚未執行，本階段使用CPU placeholder |

原76項與新112項使用不同明確標記的DB／namespace，沒有對桌面原專案執行migration、seed或flush。最終OS掃描是本機Trivy0.76.1讀取匯出tar，telemetry／版本檢查／依賴查詢關閉，公開DB另行下載；Image／SBOM沒有上傳。沒有忽略清單或刪除dpkg metadata。

固定Jupyter Image：`sha256:60fc7ce0298daf9d9c4e1e5139b3d4c4f23adec9530599c73c3752ad5cb050cf`。固定Web Image：`sha256:50994685320c226b107d913780f300bf2cb5816963f307c2322a394dacaa4485`。`approved-profile.json`只核准前者在既定本機CPU範圍；不能拿候選a3、其他Image或此報告當公開營運核准。

## 失敗也如實記錄

1. 新OS表面檢查在舊a3確認失敗：11個setid檔案、infocmp／mount／umount／nsenter及SQLite3.40.1。新Trixie a4修正後通過。最初兩次診斷遇到stdout／stderr順序造成JSON讀取錯誤，已另跑出正確RED證據，沒有混稱為預期失敗。
2. 新Web Image的/state、/secrets原為0755，與私有目錄0700要求不符；實機檢查RED→修Dockerfile→新Image GREEN。
3. 第一輪Web啟動被擋：`/app/docker`是來源資產namespace，舊檢查將它誤認為Docker SDK。改為僅辨識這個確切namespace；真正SDK或其他namespace仍拒絕，3個回歸通過。
4. watchdog啟動競爭：liveness檢查提前建立host-agent中間資料夾，產生繼承ACL。新增測試重現後，把觀察函式改為唯讀；私有ACL要求未放寬。只將本輪確認沒有任何檔案的失敗初始化目錄改名保留。
5. 真Agent回報URLError，主機TCP連線被拒絕。Web內8443確實監聽，但Docker的NetworkSettings.Ports是空陣列；internal isolated與internal NAT都沒有實際發布。增加actual publication驗證後，E2E會在preflight明確拒絕，沒有假裝啟動成功。[四輪結果](evidence/2026-10-27-e2e-4.json)
6. 真嚴格TLS MemoryBIO握手測試發現憑證缺AKI；補齊CA／leaf SKI、AKI與leaf KeyUsage後通過。沒有使用verify=False或關閉嚴格驗證。
7. readiness預設自動解壓縮會削弱回覆讀取上限；真localhost壓縮201測試RED後，改成identity、禁止自動解壓縮、讀取前拒絕編碼回覆，GREEN。

本輪新增的測試容器均已停止或從未啟動並保留，失敗Web部署的DB／秘密Volumes與網路也保留。沒有對既有容器／Images／Volumes執行刪除命令。使用者原有的Docker服務沒有由本輪自動升級或重啟。

## 為何還需要入口修訂

不能取消actual port檢查讓測試通過。自動核准審查拒絕將Web本身改為非internal NAT，理由是會擴大Web對外連線能力，超出已核准隔離範圍；**該變更未套用**。

建議新增獨立TCP入口，只有它發布127.0.0.1:8443；沒有金鑰／DB／Docker掛載，只把加密TLS轉給隔離Web。Django仍負責TLS、認證和HTTP／WS代理；Web與Notebook仍internal＋isolated。具體權限、資源、網路與驗收見[入口修訂提案](docs/HTTP_INGRESS_REVISION.md)。**此方案尚未部署，等待核准，不把替代方案當成繞過拒絕的手段。**

## 本輪修改的主要檔案與函式

| 檔案／函式 | 用途與原因 |
|---|---|
| docker/jupyter-cpu/Dockerfile | 固定Trixie digest、沿用Python hash lock、清除setid、移除不需要的工具；runtime放在optional lock stages前，避免SDK legacy builder重算未使用依賴 |
| docker/web/Dockerfile | 同一固定基底與權限收斂；私有目錄0700 |
| docker/web/serve.py：main | 區分固定來源資產namespace與真正Docker套件；仍拒絕socket、DOCKER_HOST及IP forwarding |
| notebooks/readiness.py：verify_endpoint | 真HTTP建立kernel、真WS收nonce／execute reply／idle、最後刪自己的kernel；新增identity encoding與有界回覆保護 |
| gpu_hosts/jupyter_agent.py：watchdog_fresh | 檢查stamp的namespace、不同PID與monotonic新鮮度；資料夾缺席直接False，不提前建立父目錄 |
| gpu_hosts/jupyter_executor.py：_validate_web | 除固定Image／ID／labels／mount／權限，也比對Docker實際發布port，拒絕只宣告未發布 |
| tools/prepare_jupyter.py：_tls | 產生本次新CA／TLS；加入標準識別／用途extensions，保持指定CA的嚴格驗證；不安裝系統信任 |
| tools/jupyter_deploy.py：start_web | 仍只建立新DB／秘密Volumes；前端internal NAT實測仍不能發布，因此保持失敗拒絕狀態；沒有套用被拒的noninternal變更 |
| notebooks/test_readiness.py、gpu_hosts/test_jupyter_agent.py、test_jupyter_executor.py、tools/test_prepare_jupyter.py、test_web_bootstrap.py | 7個新回歸：壓縮回覆、namespace三情境、watchdog唯讀、實際發布、嚴格TLS握手 |
| approved-profile.json、OS_REVIEW、evidence | 固定Image／來源／seccomp hash、本機範圍風險接受、原始掃描與實機證據，避免以單純audit字串冒充審查 |

完整核心函式與原架構教學仍見[原實作報告](PHASE5_JUPYTER_CPU_REPORT.md)；該文件10月23日的結果保留為歷史，請搭配此更新閱讀。

## 技術與資料流程：目前實作的責任

- **Django**是櫃台和狀態紀錄員，使用session辨識租借者，以owner、租期、generation與Host／watchdog新鮮度控制每個請求，沒有Docker管理權。
- **Scheduler**是分配員，只把可用CPU placeholder分給已核准policy的工作。placeholder只是沿用現有設備／租借流程，並不代表真的有NVIDIA GPU。
- **Host Agent**是有Docker權限的執行員，經真正HTTPS送heartbeat、claim、report、lease與快照。Docker SDK只在Host。獨立watchdog在網路失敗時仍依本機期限停止已知容器。
- **Docker Image**是固定安裝好的模板；**Container**是每個Rental獨立運行的程序。租借者不能自訂Image、Docker參數或主機掛載。
- **Volume**讓Web的新DB與加密快照在容器停止後保留；Notebook工作區則是64MiB／8192inodes tmpfs，以取得真硬配額。tmpfs不是永久磁碟，必須靠定期與停止前快照保存。
- **Reverse Proxy**是HTTP／WS守門員，核對登入與所有者後才替瀏覽器注入Jupyter token。它與擬議的TCP入口不同：TCP入口不懂帳號、HTTP或Notebook，只搬運加密資料。
- **Readiness**是中央自己建立kernel並讓Python真正跑過驗證，而不是看Docker running。這個檢查通過後才可能提交專用Jupyter ready狀態；舊Docker report大閘仍False。

預定成功流程為：網站建立Rental → queued → Scheduler分配 → starting → Agent領claim、加密記錄秘密／預留保存額度 → Docker固定Image啟動／驗證 → HTTPS report → 中央獨立Python readiness → ready並開始租期 → owner一次性入口 → 代理HTTP／WS。

到期流程為：先撤銷入口 → stopping → Agent／watchdog本機最後快照 → 確認Docker已停止 → ended；若啟動失敗，確認停止後failed；停止失敗維持stopping與設備占用。**這是已實作／測試的狀態機，本輪真部署尚未建立Rental，所以沒有一筆實際queued→ended紀錄。**

使用者的預期操作仍是登入租借網站、選CPU Jupyter、等ready、按「開啟我的CPU JupyterLab」、經一次性grant與中介頁進入/lab；目前入口未完成，不提供可用網址，也不把Jupyter token貼給使用者。

## Windows PowerShell可手動重現

以下使用交付副本與每次新建的測試資料夾，不在桌面原GPU_RENT執行migration。

```powershell
$Project = 'C:\Users\user\Documents\Codex\2026-10-22\gpu-rent-readme-simulation-md-gpu\outputs\GPU_RENT_JUPYTER'
$Python = 'C:\Users\user\Documents\Codex\2026-10-22\gpu-rent-readme-simulation-md-gpu\work\jupyter-venv\Scripts\python.exe'
$Checks = 'C:\Users\user\Documents\Codex\2026-10-22\gpu-rent-readme-simulation-md-gpu\work\manual-20261027'
Set-Location $Project
docker version --format '{{.Server.Version}}'

# 原76項，含真Docker；3個新smoke容器測後停止保留。
& $Python tools/test_jupyter.py --legacy --docker --parent $Checks gpu_hosts.tests gpu_hosts.test_agent_failures gpu_hosts.test_docker_command gpu_hosts.test_docker_executor gpu_hosts.test_docker_integration gpu_hosts.test_http_e2e_safety rentals.tests

# 新112項；此工具會選對設定、產生新DB與私有金鑰。
& $Python tools/test_jupyter.py --parent $Checks notebooks gpu_hosts.test_jupyter_profile gpu_hosts.test_jupyter_image gpu_hosts.test_jupyter_executor gpu_hosts.test_jupyter_agent gpu_hosts.test_jupyter_watchdog gpu_hosts.test_workspace_store gpu_hosts.test_docker_provision tools.test_prepare_jupyter tools.test_web_bootstrap

# Image資格檢查，不建立Rental、不發布port。
$Image = 'sha256:60fc7ce0298daf9d9c4e1e5139b3d4c4f23adec9530599c73c3752ad5cb050cf'
$Evidence = Join-Path $Checks ('image-' + [guid]::NewGuid().ToString('N'))
& $Python tools/verify_jupyter_image.py --image-id $Image --evidence-dir $Evidence
Get-Content (Join-Path $Evidence 'summary.json')

# 唯讀確認正式DB仍相同。
Get-FileHash 'C:\Users\user\Desktop\GPU_RENT\db.sqlite3' -Algorithm SHA256
```

若需在另一台電腦重建venv，依README使用requirements-agent.lock的--require-hashes安裝；若本機沒有固定Image ID，必須重新建置、掃描與審查新Image，不能隨便修改allowlist。

完整部署命令暫不要當成成功驗收步驟：入口修訂核准後會以另一個全新namespace重跑，使用明確CA，不修改舊失敗namespace或原DB。不要執行docker prune、rm、down -v或flush。

## 仍待完成與NVIDIA邊界

先完成入口修訂核准／實作與雙容器身分檢查，再實測Web／入口Docker TCP不可達、Notebook對Internet／LAN／Host／其他租借隔離、真owner HTTP與binary WebSocket、Python執行、登出／密碼變更／到期撤銷、Agent重複執行／故障恢復、停止確認／快照下載。其後做Windows真瀏覽器的TLS／localhost／Strict cookie／Lab驗收；服務監督及管理者新Rental還原也尚未部署驗證。

NVIDIA主機才需驗證Container Toolkit、GPU device requests、驅動／CUDA、GPU記憶體／真正GPU運算、多租戶GPU隔離及停止GPU程序。CPU測試不宣稱覆蓋這些。
