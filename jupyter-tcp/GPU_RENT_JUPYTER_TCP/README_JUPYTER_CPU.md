# CPU JupyterLab：Windows 本機 TCP 入口開發版

2026-10-28狀態：**入口結構與嚴格HTTPS通過；Notebook租借啟用BLOCKED。**
真正平台E2E已到ready、Python／binary WebSocket、檔案寫讀與到期ended，
但最後ZIP為空，該次結果為FAIL。Docker get_archive未取得tmpfs內容；
核准的同UID固定helper原型又出現預設SIGCONT timer繞過停寫的反例，未整合。
不要啟用新Rental或手寫PASS資格檔。

- [本輪開發／驗證報告](../CPU_TCP_DEVELOPMENT_REPORT_2026-10-28.md)
- [初學者技術原理與PowerShell步驟](../CPU_TCP_POWERSHELL_GUIDE_2026-10-28.md)
- [快照隔離原型與安全邊界](../SNAPSHOT_PROTOTYPE_REPORT_2026-10-28.md)
- [公開證據索引](../evidence-2026-10-28/INDEX.md)
- [交付來源Hash](SOURCE_SHA256.json)

## 目前架構

Windows瀏覽器→127.0.0.1發布Port→既有TCP ingress→internal＋isolated Web。
TLS只在Web終止；Web驗Session、CSRF、owner、runtime、grant、租期、generation、
Origin／XSRF、token與撤銷，再經各Rental的internal＋isolated網路代理到Jupyter。
只有ingress能接普通NAT；Web與Jupyter零Host Port，沒有開放LAN／Internet。
Gateway無TLS私鑰、帳密、DB、Volume或Docker socket；普通NAT仍可向Host／Internet出站，
不能把ip_forward=0、drop ALL或DNS設定當成出站ACL。

Jupyter每Rental獨立容器，固定UID65532、1CPU、RAM／memory+swap各1GiB、PID128、
read-only rootfs、drop ALL、no-new-privileges、固定seccomp、64MiB／8192inode tmpfs。
Docker管理權只在Windows Agent／watchdog；Web沒有Docker SDK／socket。
專用URLConf移除/admin/及舊/agent/，必要/notebooks/agent/機器API維持Bearer。

## 已執行與未完成

最新151／151安全與應用測試、原流程76／76（含3個真Docker smoke）通過。
本輪Image-only資格真的執行kernel、檔案、quota ENOSPC與安全檢查，不能替代平台E2E。
本機Gateway→Host nonce／Internet正向、Web與runtime負向、跨Rental等測試有原始證據。
兩個OS Image scan皆Critical0／High44／Medium58／Low61／Unknown1、fixable0；
三份Python audit當時未報已知相依漏洞。只接受Windows loopback CPU條件風險，不是零漏洞。

獨立LAN來源與第二LAN目標NOT RUN；真Chrome遇CA未受信任，使用者尚未確認人工完成。
完整瀏覽器Lab／Strict cookie／Python及長時間soak仍未驗。原始DB與舊交付未更動，
既有Docker容器／Volumes／Images／networks均保留；所有本次runtime與原型容器確認停止。
新Web／ingress配置為loopback8443及9443，但Desktop退出／恢復後目前exited；兩個policy最後確認disabled。Network baseline有一項ID差異，詳細報告保留，不能稱所有Network IDs未變。

## 保存限制，必須先讀

tmpfs停止後資料會消失。原設計雖有pause→archive→validator→AES-GCM保存、
final upload及owner ZIP，但本次實測archive只有空workspace目錄，不能承諾保存有效。
正式Agent／watchdog／WorkspaceStore的collector未為原型改寫；Host啟用與E2E工具
現在缺精確tmpfs／ZIP資格就exit2／BLOCKED。停止救援不依賴這份資格，不會一起被阻擋。
同UID helper原型正常roundtrip通過，但timer反例使持續停寫資格失敗；不應移進正式流程。
跨容器PID可見性的trusted reader隔離原型其後已核准並完成：三個合成roundtrip與九個拒絕／停止通過，30個新容器停止保留（含提前解凍後同UID可SIGKILL reader的負向補驗）；正式整合與資格仍未核准。
[reader實測報告](../SNAPSHOT_READER_PROTOTYPE_REPORT_2026-10-28.md)、[待確認正式整合](../SNAPSHOT_INTEGRATION_PROPOSAL_2026-10-28.md)。

## 操作與歷史資料

請依上方本輪PowerShell指南操作：先Engine、讀Hash、使用安全launcher的新測試DB、
檢查精確Port／network ID、嚴格HTTPS，再確認快照gate拒絕啟用。不要直接對預設DB跑測試，
不要在原GPU_RENT跑migration；不使用verify=False、curl -k或略過瀏覽器憑證警告。
CA只可由使用者人工核對／信任，程式不安裝。不能刪容器／Image／Volume／測試證據。

10月23～27日PHASE報告、舊README操作紀錄與掃描是歷史材料；舊的通過／阻擋點、
Engine版本與測試數字不得當作目前部署資格。原始交付副本完整保留於10月22日工作區。
此副本沒有Git歷史，改動由舊／新Hash清單與執行證據追蹤。
