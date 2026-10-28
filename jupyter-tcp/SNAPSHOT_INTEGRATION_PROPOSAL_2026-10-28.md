# 待確認：獨立 reader 正式快照整合方案

2026-10-28，限Windows本機CPU。**這是待確認的整合設計，尚未實作。** 使用者已核准兩輪隔離原型，沒有核准正式collector整合、重建reader Image、產生快照資格或解除啟用guard。[reader原型實測報告](SNAPSHOT_READER_PROTOTYPE_REPORT_2026-10-28.md)。

## 已確認與還沒證明的事

同UID SIGSTOP freezer有真實SIGCONT timer反例，不能採用。改成Docker cgroup pause＋另一個cgroup的reader後，本機實測reader可在同PID namespace、不同mount／cgroup namespace下，以原UID65532／caps0讀取目標tmpfs。三個合成資料案例通過tar→原validator→ZIP bytes比對，兩種timer在凍結期間均無進展；九個拒絕／故障案例未輸出成功archive，容器最後停止。

這證明指定Engine／Image／限制下的核心可行性；不是完整敵對程序安全審查、完整大小壓力、正式加密保存／上傳或平台E2E資格。正式保存仍BLOCKED。也不把一次讀`frozen=1`當成可抵抗不受信任Host管理者；Host／Docker daemon屬受信任控制面，必須把所有本機控制路徑納入同一作業鎖。

## 信任邊界

```mermaid
flowchart LR
    H[受信任Windows Agent／watchdog] -->|本機named pipe| D[Docker Engine]
    D -->|凍結runtime cgroup| R[不受信任Notebook程序＋64MiB tmpfs]
    D --> C[受信任reader：獨立cgroup／mount namespace]
    C -->|共享指定PID namespace；固定proc root，只讀取| R
    C -->|有界raw attach，非Docker logs| H
    H --> V[原validator＋AES-GCM＋配額／原子保存]
    V -->|既有Bearer HTTPS上傳| W[隔離Web／owner ZIP]
```

- Web／Jupyter網路、TCP Gateway、TLS終止、owner／Session／CSRF／grant／token／撤銷邏輯不改。reader不加入任何網路，零Host Port。
- reader固定UID65532、drop ALL、no-new-privileges、原seccomp、runc、read-only rootfs、private mount／cgroup namespace、0.25CPU／256MiB RAM與memory+swap／PID32，無Host bind、Volume、socket、pipe、secret。唯一特殊權限面是共享**精確runtime完整ID**的PID namespace。
- 普通Jupyter／Web仍要求private PID namespace；不能為支援reader而放寬現有通用executor驗證。新增獨立reader profile與驗證器，只接受該角色的固定參數。
- `/proc/1/root`是固定的目標mount view，受PTRACE_MODE_READ_FSCREDS限制；不改LSM、dumpable、sysctl或增加CAP_SYS_PTRACE／SYS_ADMIN。若指定Engine／Image不允許讀取則BLOCKED。[Linux proc root文件](https://man7.org/linux/man-pages/man5/proc_pid_root.5.html)。
- reader rootfs唯讀不會把目標tmpfs變唯讀。必須先核心凍結runtime，reader完全停止後才解除凍結；不能讓Notebook在reader運行時自行改helper記憶體、fd或訊號狀態。

## 預計修改檔案與介面

| 檔案／元件 | 擬變更 |
|---|---|
| 新`docker/jupyter-snapshot/Dockerfile`、`collector.py`、profile／qualification記錄 | 固定digest基底與唯讀helper；無Docker SDK／任意command／target參數；重建新Image、實物驗證、OS／Python相依掃描與本機角色風險審查。不得以原型Image結果冒充新Image。 |
| 新`gpu_hosts/jupyter_snapshot_executor.py` | 窄介面`capture(rental_id, runtime_id, container_id, operation_id, deadline)`；內部自行核對runtime與reader profile。無任意Docker參數或外部路徑。 |
| `gpu_hosts/jupyter_agent.py`、`jupyter_watchdog.py` | 在原operation lock內以新capture取代`get_archive('/workspace')`；保留租期、停止順序、加密／配額／pending final upload重試。新增可恢復的reader create intent／完整ID與checkpoint狀態。 |
| `gpu_hosts/jupyter_stop_executor.py`及必要專用reader-stop工具 | stop救援不依賴Web可達或snapshot資格；reader完整身分核對、先停reader再處理runtime；未知停止狀態不可報ended。 |
| `gpu_hosts/workspace_store.py` | 原有validator、AES-GCM、配額、原子儲存、append-only歷史繼續；若不需改介面就不修改。不得Host extract，也不以空目錄當非空資料成功保存。 |
| `tools/jupyter_ingress.py`、部署／資格工具 | 擴充快照資格，綁runtime Image、reader Image、helper／Host collector／seccomp來源、Engine／init身分及實際非空bytes／加密重讀／ZIP證據。缺證據或版本不同持續BLOCKED；不是只看summary PASS。 |
| 新snapshot tests、現Agent／watchdog tests、平台E2E | RED→GREEN檢查資料正確性、身分、租期與故障收尾。真Windows Docker與真Chrome／Edge保留。 |
| README、來源manifest、風險審查、繁中報告／指南 | 只更新新交付副本；歷史失敗與原資料／Docker資源保留。 |

原型runner與固定helper是審查材料，不應原封移入正式執行：原型有人工fault變體、合成counter假設與部分未測邊界，正式helper必須移除這些診斷選項。

## 正式連線與保存順序

1. Agent／watchdog取得同runtime operation lock，核對namespace、Rental、runtime、完整Container ID、名稱、固定Image與安全設定；不接受label模糊搜尋的任意結果。
2. 在本機journal先持久化snapshot operation intent，包含reader預期名稱／operation UUID、目標完整ID與deadline。這處理create成功但回應遺失、Host程序中斷等不確定狀態。
3. 租期／撤銷檢查保持單調，不因snapshot延長租期。已到期或正在停止時，新入口照既有規則拒絕；定期checkpoint保留Session／grant，核心凍結使runtime不能執行收到的寫入請求。Host readiness／provision／exec等可寫控制路徑都必須遵守同一lock。
4. Docker pause精確runtime；確認Paused及固定PID1生命週期。建立固定reader，再確認runtime cgroup.events frozen=1、reader frozen=0、PID namespace相同、mount與cgroup不同、UID／caps／seccomp／tmpfs限制正確。
5. reader透過固定proc root和dirfd／O_NOFOLLOW走訪；拒絕links／FIFO／device／socket／不安全路徑／重複／衝突／超額，不悄悄跳過檔案；完整且有界tar才輸出。檔案／目錄與PID生命週期不符即拒絕。
6. Windows透過本機named pipe的raw attach取得bytes，驗Docker framing、分離stdout／stderr、限制frame、stdout80MiB／stderr1MiB與整體deadline。reader設`log-driver=none`；不能再從Docker文字logs還原tar。Host只發固定release byte作同步，不接受任意命令或目標。
7. Host驗完整archive，交既有validator，再交WorkspaceStore的加密、配額與原子保存／重新讀回；保存成功須有內容證據。傳輸hash只能發現bytes改變，不能替代trusted helper／Image身分。
8. **reader退出並確認停止後**才可在正常checkpoint解除runtime pause，核對恢復；例外／完整性不明時撤銷入口並停止自己的runtime，保留上一份完整成功快照。不能承諾失敗時無損恢復服務。
9. 停止／到期時有界嘗試最後保存，但網路上傳不得拖延物理停止。reader停止→runtime停止且Pid0→中央可報ended／failed；pending final upload保留重試。若reader或runtime停止未確認，保留未完成與設備占用，watchdog續試，不能假報完成。

## 尚須實測的必要驗收

| 條件 | 通過前必須有的證據 |
|---|---|
| Profile與控制面 | 新reader Image／來源／安全參數／Engine精確綁定；錯runtime ID、namespace、PID目標、Image、mount、cap、network、log driver拒絕。普通Web／Jupyter仍private PID。 |
| 真資料保存 | 新runtime內多檔文字／二進位／非ASCII檔名、64MiB與inode邊界→capture→原validator→加密持久化→重讀→中央接收→owner最終ZIP逐檔bytes一致。 |
| 停寫可信度 | 原兩種POSIX SIGCONT timer、fork／threads／PID重用壓力；reader運行時runtime持續凍結。核對無cgroup寫入／遷移能力，Host控制路徑全鎖定。 |
| 有界傳輸與配額 | 大archive、截斷／超額／非法frame／stderr洪水、慢讀／背壓、Windows named pipe中斷；不能把4KiB合成案例外推成80MiB已測。 |
| 故障與救援 | reader拒絕／SIGKILL／SIGSTOP／OOM／timeout、Agent崩潰、回應不明、watchdog接手、解凍／停止失敗；明確拒絕且確認停止或持續BLOCKED。不得為測試停止全域Docker Engine或改全域設定。 |
| 平台語義 | ready仍是真Web獨立kernel驗證；Session／CSRF／owner／grant／token／WS／到期撤銷保留；租期不因快照延長。新namespace重跑A1～A12，含真kernel binary WS與最後ZIP。 |
| 真瀏覽器與LAN | CA仍由使用者手動信任；Chrome／Edge真Lab／cookie／執行／撤銷。無第二LAN設備時對應項繼續NOT RUN，不以Python替代。 |
| 資料保護與環境差異 | 原DB／舊184來源／既有容器VolumesImages保留；記錄Engine啟停與Network ID差異，不能悄悄更新baseline掩蓋。新資源全有身分／停止證據，無刪除命令。 |

只有整合程式、Image審查、正式保存資格與相關實測均完成，才可在**全新本機測試部署**暫時啟用policy驗證。若前置安全條件不滿足就BLOCKED，未執行就是NOT RUN。這份提案沒有授權LAN／Internet發布、原DB改動、自動CA安裝、全域防火牆／daemon修改或任何額外capability。

原型另實測：Host提前unpause後，同UID／caps0可SIGKILL reader，exit137、無archive。這是順序與operation lock不可省略的實證；正式整合不接受「drop ALL就不必隔開程序」的假設。
