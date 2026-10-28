# 初學者操作：Windows 本機 CPU JupyterLab TCP 入口

目前可以驗證入口、來源、隔離與拒絕啟用行為；**不能開始新的可用Notebook租借**。保存資格尚未通過。這份步驟不會要求關閉TLS驗證、安裝CA、修改防火牆或刪除Docker資料。完整結果見 [開發報告](CPU_TCP_DEVELOPMENT_REPORT_2026-10-28.md)。

## 六個名詞的關係

| 名詞 | 可以先這樣理解 | 本次作用與限制 |
|---|---|---|
| internal network | 一個對外路由受限的容器內部網路 | 同網路成員仍可互連；不代表Web應用程式自動有授權。本版另外固定bridge `isolated` gateway模式、成員與完整ID，並做實測。 |
| Port Publishing | 在Windows主機設一個轉接入口，例如127.0.0.1:9443轉到某容器8443 | 只有ingress有這個入口；Web和Jupyter沒有。只寫Dockerfile的EXPOSE不等於發布。 |
| TCP Gateway | 只搬運一條連線裡的bytes，像連接兩端的管線 | 不解密、不知道Session或URL；只轉向固定Web，不能替Web做owner驗證。 |
| Reverse Proxy | 會理解HTTP／WebSocket、能決定這個使用者可連哪個服務的代理 | 本版在Web，先驗證，再連到指定Rental的Jupyter。 |
| HTTPS | HTTP外面加TLS，提供加密與伺服器身分驗證 | 瀏覽器與Web持有TLS對話；Gateway只搬運密文。CA信任、名稱和期限都必須正確。 |
| WebSocket | 建立後可長時間雙向傳訊的連線 | Notebook輸入程式、接收Python結果需要它；`wss://`是透過TLS的WebSocket。建立時與進行中都要驗證授權。 |

Docker文件將 `--internal` 定義為外部隔離網路；isolated gateway模式是另一層bridge設定，不是所有Docker版本自動具備的萬用安全開關。[network create](https://docs.docker.com/reference/cli/docker/network/create/)、[bridge gateway／Port Publishing](https://docs.docker.com/engine/network/port-publishing/)。

```mermaid
sequenceDiagram
    participant B as Windows瀏覽器
    participant P as Docker Desktop發布Port
    participant I as TCP ingress
    participant W as 隔離Web／Reverse Proxy
    participant J as 指定Rental Jupyter
    B->>P: TCP到127.0.0.1:9443
    P->>I: 送入Linux VM的容器8443
    I->>W: 新TCP到登記Web私有IP:8443
    B->>W: TLS握手與加密HTTP（經P、I）
    W-->>B: 憑證；瀏覽器驗CA／SAN／期限
    B->>W: 登入／CSRF／owner launch grant
    W->>W: Session、owner、runtime、租期、XSRF
    W->>J: 私有網路HTTP／WS；伺服器端token
    J-->>W: Lab檔案、kernel文字／binary結果
    W-->>B: TLS回應或wss資料
    W->>W: 連線中每秒重查，撤銷時關閉
```

外側是「瀏覽器→Web的TLS」，內側是「Web→Jupyter的新HTTP／WS」。TCP Gateway連接了兩條TCP，但不終止TLS。HTTPS可以穿過Gateway，**原因是TLS本來就建立在TCP的byte stream上**，不需要Gateway認得每個HTTP路徑。WebSocket也依賴TCP；同一條通路能搬文字或二進位frame，但實際驗證仍要到kernel層，不能只做echo就說Notebook成功。[WebSocket標準](https://www.rfc-editor.org/rfc/rfc6455)。

Windows Docker Desktop的Engine在Linux VM內；Windows backend處理主機Port到VM的轉接。瀏覽器連的是Windows loopback，而不是容器的192.168.*地址。[Docker Desktop網路原理](https://docs.docker.com/desktop/features/networking/)。`127.0.0.1`只代表這台Windows；另一台電腦的127.0.0.1是它自己。這是本機開發入口，不是分享給LAN的網址。

## 1. 設定本次路徑，先確認Engine

在一般PowerShell開啟以下變數。`$TaskWork`每次用新GUID，避免覆寫先前證據；不要切到桌面原GPU_RENT執行migration。

```powershell
$TaskRoot = 'C:\Users\user\Documents\Codex\2026-10-28\readme-jupyter-cpu-md-phase5-resumed'
$Project = Join-Path $TaskRoot 'outputs\GPU_RENT_JUPYTER_TCP'
$Python = 'C:\Users\user\Documents\Codex\2026-10-22\gpu-rent-readme-simulation-md-gpu\work\jupyter-venv\Scripts\python.exe'
$TaskWork = Join-Path $TaskRoot ('work\manual-verify-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $TaskWork -ErrorAction Stop | Out-Null
Set-Location -LiteralPath $Project
& $Python --version
docker context show
docker version
if ($LASTEXITCODE -ne 0) { throw 'BLOCKED：先手動開啟Docker Desktop，確認Linux Engine running。' }
```

必須看得到Server，不能只有Client。Docker Engine不通時，先停在這裡，不重設Desktop、不刪資料。現有Python環境已安裝本專案依賴；本指南不自動安裝套件。

## 2. 只讀核對原DB與交付來源

```powershell
$OriginalDb = 'C:\Users\user\Desktop\GPU_RENT\db.sqlite3'
(Get-Item -LiteralPath $OriginalDb).Length
$OriginalHash = (Get-FileHash -LiteralPath $OriginalDb -Algorithm SHA256).Hash.ToLowerInvariant()
$OriginalHash
if ($OriginalHash -ne 'db18bbc225da11cccb6cd2e468e3b19c7e5bf60abde8bc69e4e7018d83256125') {
    throw '原DB與本報告baseline不同；先釐清原因，不要覆寫或修復原DB。'
}
$Manifest = Get-Content -LiteralPath (Join-Path $Project 'SOURCE_SHA256.json') -Raw | ConvertFrom-Json
foreach ($Entry in $Manifest.PSObject.Properties) {
    $File = Join-Path $Project $Entry.Name
    $Actual = (Get-FileHash -LiteralPath $File -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($Actual -ne $Entry.Value) { throw ('來源Hash不同：' + $Entry.Name) }
}
'來源manifest全部相符'
```

原DB本次基準大小172032 bytes。若你之後自行使用原系統，hash可能合理改變；不要為了符合報告把它還原。本命令只讀檔，不開資料庫連線。

## 3. 重跑新資料庫測試

安全launcher會建立本次自己的marked DB／namespace；不要改成直接用預設設定跑`manage.py test`。

```powershell
& $Python tools/test_jupyter.py --parent (Join-Path $TaskWork 'new-tests') `
    notebooks gpu_hosts.test_jupyter_profile gpu_hosts.test_jupyter_image `
    gpu_hosts.test_jupyter_executor gpu_hosts.test_jupyter_agent `
    gpu_hosts.test_jupyter_watchdog gpu_hosts.test_workspace_store `
    gpu_hosts.test_docker_provision tools
if ($LASTEXITCODE -ne 0) { throw '新功能測試FAIL；保留launcher顯示的tests.log。' }
```

本次最後執行為151／151，包含真的Windows本機TCP／TLS；它不等於完整Docker平台E2E。本機安全軟體若阻擋socket，不可關掉防護來湊PASS，應保存錯誤並標BLOCKED。

原流程與3個真Docker smoke（每次建立新測試資源，停止後保留，不會刪除）：

```powershell
docker image inspect gpu-rent/cpu-smoke:1 --format '{{.Id}}'
if ($LASTEXITCODE -ne 0) { throw 'BLOCKED：缺既有CPU smoke Image；不要自行pull其他Image替代。' }
& $Python tools/test_jupyter.py --parent (Join-Path $TaskWork 'legacy-tests') --legacy --docker
if ($LASTEXITCODE -ne 0) { throw '原流程測試FAIL；保留證據。' }
```

本輪此項76／76。日誌中的Destroying test database只刪launcher新建的測試DB，不操作原DB或Docker Volume。

## 4. 檢查保留部署的Port、網路與TLS

**續作狀態：A／B Web與ingress目前都已exited。可以執行inspect看保留配置；本節連線／curl命令目前應跳過，先做第5節gate與第9節離線重驗。先前真HTTPS已實測通過，但不能把exited容器當成現在有服務。**

以下只檢查已存在的B部署，不新建Rental。Port可能因你關閉Docker而暫時不可用；不要因此改成發布LAN。

```powershell
$Run = Join-Path $TaskRoot 'work\ingress-implementation\installations\jupyter-26dc5cb8806448bdac97b3419360cd70'
$Resources = Get-Content -LiteralPath (Join-Path $Run 'resources.json') -Raw | ConvertFrom-Json
$PublicCA = Join-Path $TaskRoot 'outputs\CPU_LOCAL_TEST_CA_26dc5cb8.crt'
docker inspect $Resources.ingress_container_id --format '{{json .HostConfig.PortBindings}}'
docker inspect $Resources.ingress_container_id --format '{{json .NetworkSettings.Ports}}'
docker inspect $Resources.web_container_id --format '{{json .NetworkSettings.Ports}}'
docker inspect $Resources.ingress_container_id --format '{{json .Mounts}}'
docker inspect $Resources.web_container_id --format '{{json .NetworkSettings.Networks}}'
docker network inspect $Resources.backend_network --format '{{json .Internal}} {{json .Options}} {{json .Containers}}'
docker network inspect $Resources.front_network --format '{{json .Internal}} {{json .Options}} {{json .Containers}}'
Test-NetConnection -ComputerName 127.0.0.1 -Port 9443
& $Python tools/jupyter_deploy.py verify-ingress --run-dir $Run
if ($LASTEXITCODE -ne 0) { throw '結構／嚴格HTTPS驗證未通過，保留錯誤。' }
curl.exe --noproxy '*' --cacert $PublicCA -I https://127.0.0.1:9443/accounts/login/
```

預期只有ingress有`127.0.0.1:9443`，沒有`0.0.0.0`／`::`發布；Web沒有Host Ports；ingress Mounts為空。backend Internal=true且gateway mode isolated，front Internal=false。`Test-NetConnection=True`只證明TCP可通；`verify-ingress`才檢查實際部署身分和嚴格HTTPS登入頁。它的PASS範圍只到入口，不含快照或瀏覽器cookie。

`curl --cacert`明確信任這份CA供這一次命令使用，仍驗名稱及期限；不會安裝Windows CA。不要加`-k`／`--insecure`。7天leaf或30天CA過期就必須失敗，不能調整系統時間或關閉驗證。上面curl HEAD可檢查HTTPS，正式gate用GET驗200及大小；以正式gate為準。

路由拒絕可用不帶帳號的請求檢查：

```powershell
curl.exe --noproxy '*' --cacert $PublicCA -s -o NUL -w '%{http_code}\n' https://127.0.0.1:9443/admin/
curl.exe --noproxy '*' --cacert $PublicCA -s -o NUL -w '%{http_code}\n' https://127.0.0.1:9443/agent/hosts/1/heartbeat/
curl.exe --noproxy '*' --cacert $PublicCA -s -o NUL -w '%{http_code}\n' `
    -X POST -H 'Content-Type: application/json' -d '{}' https://127.0.0.1:9443/notebooks/agent/hosts/1/claim/
```

依序預期404、404、403。新機器API存在，但普通瀏覽器／匿名不能授權；不要把Bearer貼到終端歷史或公開報告。

## 5. 確認保存資格的安全阻擋

```powershell
& $Python tools/jupyter_deploy.py enable-policy --run-dir $Run
$ActivationExit = $LASTEXITCODE
if ($ActivationExit -ne 2) { throw '預期BLOCKED／exit2；請保留輸出並重新審查，不要繼續建立Rental。' }
& $Python tools/run_jupyter_e2e.py --run-dir $Run `
    --evidence-dir (Join-Path $TaskWork 'blocked-e2e') --preflight-only
$PreflightExit = $LASTEXITCODE
if ($PreflightExit -ne 2) { throw '預期快照資格BLOCKED／exit2；請先釐清。' }
```

正常輸出是`BLOCKED: exact tmpfs snapshot qualification is required...`。這項「拒絕有作用」不等於Notebook通過。不要手寫PASS資格檔、直接進Web執行啟用command或跳過gate。完整E2E要等可信collector正式核准／整合後，在全新部署跑；B已用過，不能重置成「新」部署。

## 6. 真實Windows Chrome／Edge

目前真Chrome已回`ERR_CERT_AUTHORITY_INVALID`，所以A12是BLOCKED。你已表示會人工核對並信任，但尚未回覆完成；程式不會代為安裝。公開CA的SHA256與人工信任風險／步驟見 [人工CA說明](MANUAL_BROWSER_CA_STEP.md)。

人工完成後先只開 `https://127.0.0.1:9443/accounts/login/`，確認沒有憑證警告、憑證SAN涵蓋127.0.0.1且在效期內。不要點略過警告。可以驗證安全的登入頁；保存BLOCKED期間不要建立新Rental。完整瀏覽器驗收仍要在未來合格新部署實際完成：登入、建立Rental、owner grant、隨機`.nb.localhost` hostname、Strict cookie、中介頁、Lab assets、Python、檔案、登出撤銷及最終ZIP。

Python client能明確指定CA與resolver，**不能證明真瀏覽器的名稱解析、SameSite行為或Lab前端可用**。

## 7. 網路測試如何避免假通過

`tools/verify_jupyter_network.py`要求全新且已審查部署，不能拿A／B重用。它會建立兩個runtime fixture（不建立平台Rental／不報ready），最後停止並保留。每次先寫身分intent，停止失敗強制FAIL並在summary列待救援完整ID。僅未來另建合格fresh部署時才執行：

```powershell
# $FreshRun 必須是另外準備、建置及審查過的全新部署，不能設為$Run或A部署。
# & $Python tools/verify_jupyter_network.py --run-dir $FreshRun `
#     --evidence-dir (Join-Path $TaskWork 'network-boundaries')
```

本輪原始結果已在 [網路證據](evidence-2026-10-28/network-boundaries.json)，不用為閱讀報告重建資源。Host listener只綁loopback，回傳nonce；Gateway實際讀到它才算正向對照。再讓Web／兩Rental對同目標連線，才能判斷隔離。Internet用literal IPv4對照；不因`host.docker.internal`解析失敗就宣稱安全。

沒有第二台電腦，所以獨立LAN來源及第二LAN目標 **NOT RUN**。日後若有你控制的另一台LAN電腦，才可在那台上對本Windows實際LAN IP做`Test-NetConnection -Port 9443`；預期失敗，但不能用本機自己測LAN IP替代「外部來源」。不要掃描不屬於你的網路或為測試打開全域防火牆。

## 8. 快照為什麼還沒通過

tmpfs像容器內一塊有硬上限的記憶體磁碟，容器停止就消失。本輪Docker archive讀rootfs正常，卻讀不到tmpfs內容。改用容器內helper可以讀到檔案，但同UID Notebook能預設SIGCONT計時器，在helper以為程序已停止時重新寫入；前後都看到T也不能證明整段沒寫。

Linux的PID namespace管「看見哪些程序」，cgroup freezer管「整組哪些程序被核心凍結」。Docker pause若把helper也一起凍結，helper就無法讀檔；同UID SIGSTOP替代法又有本輪反例。跨容器trusted reader其後已核准隔離原型並通過指定合成案例，但正式整合尚未核准；不能直接解除guard。詳見 [原型報告](SNAPSHOT_PROTOTYPE_REPORT_2026-10-28.md)。

保留所有測試證據、容器、Image及Volume。這份指南沒有`docker rm`、`prune`、`down -v`、清空資料或自動安裝CA指令。停止自己新建的runtime也必須先核對namespace、Rental／runtime與完整Container ID；不能靠模糊名稱或「看起來是測試」就停止其他資源。

## 9. 不新建容器，離線重讀reader原型證據

這段不連Docker、不開資料庫、不extract、不寫檔；只核對公開檔案Hash、三份tar／ZIP bytes、九份拒絕／停止與一份提前解凍訊號反例證據。

```powershell
$ReaderEvidence = Join-Path $TaskRoot 'outputs\reader-prototype-evidence'
& $Python -B (Join-Path $ReaderEvidence 'verify_offline.py') --source $Project
if ($LASTEXITCODE -ne 0) { throw 'reader證據重讀失敗，請保留錯誤。' }
$ReaderMatrix = Get-Content -LiteralPath (Join-Path $ReaderEvidence 'matrix-success\evidence.json') -Raw | ConvertFrom-Json
$ReaderMatrix.status
$ReaderMatrix.cases.'timer-restop'.events | Where-Object event -eq 'hold' | ConvertTo-Json -Depth 4
$ReaderMatrix.cases.'timer-restop'.after_resume_counter
```

預期status為PASS_SCOPED_PROTOTYPE_ONLY；timer-restop hold前後hex都是0000000000000000（十進位0），恢復後為0000000000000003（3）。這表示本次合成worker在cgroup freeze期間沒有進展；不是正式snapshot資格、即時容器狀態或完整E2E通過。

reader報告另列一次Desktop退出／恢復造成的Network baseline ID差異；沒有覆寫原baseline。原DB／容器／Volumes／Images保留。A／B服務目前停止，若未來需要重啟或新建合格部署，仍須依正式資格與使用者核准範圍處理，不能為了curl或瀏覽器通過而跳過保存gate。

補驗發現：caps全關仍允許同UID互送訊號。只有reader運行期間runtime持續cgroup frozen，且reader完全停止後才unpause，才能避免該段同UID訊號攻擊；private PID namespace的普通Rental不因reader方案而放寬。
