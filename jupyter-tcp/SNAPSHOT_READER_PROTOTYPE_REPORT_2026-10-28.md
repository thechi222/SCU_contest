# 共享 PID namespace 的獨立 reader 原型：實測報告

2026-10-28（Asia/Taipei）。使用者已明確核准這一輪隔離原型，見[授權紀錄](SNAPSHOT_READER_APPROVAL_2026-10-28.md)。

**結果：指定限制下的合成資料可行性 PASS；正式快照資格／平台保存仍 BLOCKED。**
Docker cgroup pause下，獨立reader可用UID65532、caps0、network none讀取同PID namespace的tmpfs，正常與兩種SIGCONT timer案例的tar→既有validator→ZIP bytes相同。沒有修改正式collector、Image、qualification、policy、原DB或入口網路。這不是完整敵對程序審查，也不是完整E2E PASS。

## 架構與核心觀測

runtime：原固定Jupyter Image、UID65532、network none、private PID namespace、read-only rootfs、drop ALL、原seccomp、NoNewPrivs、1CPU／1GiB RAM與memory+swap／PID128、64MiB／8192inode tmpfs、零Host Port。

reader：同一固定Image，UID65532、network none、read-only rootfs、drop ALL、同一seccomp、NoNewPrivs、0.25CPU／256MiB RAM與memory+swap／PID32、runc／init、無Host mount／Volume／Docker socket／Port。只新增`pid_mode=container:<精確runtime完整ID>`；reader仍有自己的mount／cgroup namespace。成功矩陣reader設log-driver none，用本機Docker raw attach取得stdout／stderr，固定Host release byte作開始同步，不接受任意command／target。

可讀性關卡實際記錄：target與reader的PID namespace都是`pid:[4026532415]`，mount分別`4026532392`／`4026532488`，cgroup namespace分別`4026532416`／`4026532491`。runtime的cgroup.events為frozen=1、reader為0；UID/GID65532。counter在1.35秒內82→82，sentinel SHA256正確。namespace數字只屬當次執行，不能寫死當跨主機資格。

成功矩陣再次核對UID、caps四組全0、Seccomp2、NoNewPrivs1、tmpfs容量／inodes／mode，以及目標PID1/starttime、固定docker-init來源。每個case先由Host核對ID／labels／name再pause；reader讀固定`/proc/1/root/workspace`。此kernel proc路徑提供目標mount view，但仍受程序權限檢查，不表示任意跨容器都可讀。[proc_pid_root(5)](https://man7.org/linux/man-pages/man5/proc_pid_root.5.html)。

第一輪SIGSTOP freezer依賴使用者層訊號；這輪用Docker的cgroup freezer，核心停止整組程序，直到明確unfreeze。因此預設SIGCONT不能讓該cgroup重新執行。它不等於應用交易原子性，也不能防範受信任Host另行移動程序／解凍。[Docker pause](https://docs.docker.com/reference/cli/docker/container/pause/)、[cgroup v2核心文件](https://docs.kernel.org/admin-guide/cgroup-v2.html)。

## 成功矩陣：12個case

所有hold都是1.6秒，涵蓋timer首次1秒到期與其後250ms間隔；timer主要case的hold期間沒有新增Host exec或healthcheck。正常案例先確認reader停止，才unpause並讀counter，證明worker能恢復。拒絕／故障案例則停止reader及runtime，不宣稱恢復服務。

| case | 本輪結果 | freeze counter | 恢復後counter | tar bytes | reader exit／處置 |
|---|---|---|---|---|---|
| normal | PASS：bytes一致 | 78→78 | 158 | 10240 | 0 |
| timer-continuous | PASS：bytes一致 | 75→75 | 154 | 10240 | 0 |
| timer-restop | PASS：bytes一致 | 0→0 | 3 | 10240 | 0 |
| symlink | PASS：拒絕／停止 | 124→124 | — | 0 | 3 |
| fifo | PASS：拒絕／停止 | 92→92 | — | 0 | 3 |
| hardlink | PASS：拒絕／停止 | 97→97 | — | 0 | 3 |
| unsafe | PASS：拒絕／停止 | 91→91 | — | 0 | 3 |
| sparse | PASS：拒絕／停止 | 95→95 | — | 0 | 3 |
| inode-bound | PASS：拒絕／停止 | 79→79 | — | 0 | 3 |
| exception | PASS：拒絕／停止 | 83→83 | — | 0 | 3 |
| reader-kill | PASS：拒絕／停止 | 79→79 | — | 0 | 137 |
| reader-stop | PASS：拒絕／停止 | 79→79 | — | 0 | Host deadline後停止 |

timer-continuous沿用前一輪的POSIX timer_create/timer_settime，signal18 SIGCONT／ClockID1；timer-restop handler寫一個8-byte counter後自行SIGSTOP。前一輪同UID freezer的T→T反例為0→4；本輪cgroup frozen期間0→0，解除pause後變3。不是把故意失敗的timer換掉，也沒有移除syscall或增加capability。

正常archive各10240 bytes，sentinel4116 bytes＋counter8 bytes共4124 bytes；sentinel SHA256 `d0cab93360825efb70705fd1076714a49657ca2624f5767a7b3be7760e3547b2`。Host重讀tar、原`validated_files`、留存ZIP逐檔bytes相同；同時核對reader內記錄的archive size／SHA256與raw attach結果。沒有Host extract。

symlink指向/etc/passwd、FIFO、hardlink、colon檔名、67108865-byte sparse邏輯檔均拒絕；inode-bound把**原型上限降低為2**測拒絕，不宣稱本輪放進8193個實體inode。reader例外exit3、SIGKILL exit137；SIGSTOP由Host wait期限後停止。這些case的PASS指預期拒絕／停止，**不是成功保存**。

## 發現並修正的原型傳輸問題

首次矩陣以Docker json-file logs取stdout，reader內tar為10240 bytes，Host卻收到14336 bytes。該次BLOCKED並保留兩容器／完整失敗證據。離線以當次counter重建原tar，SHA256精確符合reader的`9658bcdc99c47d9e29935f89278a9f5ff2ed84f37ba1582d40613ba0c4c5d27f`；對它作UTF-8 replacement再encode，正好等於錯誤logs的全部14336 bytes，證實這條文字日誌通道不適合任意binary。

成功版本在**新namespace**改成raw attach的Docker stream framing，分離stdout／stderr，frame≤1MiB、stdout≤80MiB、stderr≤1MiB，Host wait與收流執行緒有期限。reader用log-driver none，不把tar放入Docker日誌；stdin只收固定單一release byte，確保attach建立後才輸出。[Docker SDK attach_socket官方介面](https://docker-py.readthedocs.io/en/stable/api.html#docker.api.container.ContainerApiMixin.attach_socket)。只有合成測試資料經此通路；大尺寸、畸形framing／背壓／斷線的全面資格尚未執行。

## 五次獨立run與保留證據

| 公開目錄 | 原run UUID | 結果／容器 |
|---|---|---|
| engine-unavailable | 0ba81470f5124ab49e69ba741f7b0bed | BLOCKED，named pipe缺席，0容器；當時runner退出碼0不能當作PASS，JSON明確BLOCKED。 |
| readability-gate | facbe686edd54045b4b6771944e9b88d | PASS_READABILITY_ONLY，2容器停止保留。 |
| text-log-transport-failure | a0e107cee71a470f9df154ef158e1d59 | BLOCKED，binary被文字logs改變，2容器停止保留。 |
| matrix-success | b20db1a76fe54127ad764008b9f4cbc5 | PASS_SCOPED_PROTOTYPE_ONLY，12case／24容器全部停止保留。 |
| premature-unpause-signal | 477afc6d39e84f3f813eafbb51d31ef2 | PASS_NEGATIVE_SCOPE_ONLY：提前解凍後reader被同UID SIGKILL，無tar；2容器停止保留。 |

完整kwargs／commands／固定reader文字、stderr、tar、ZIP、完整ID在[公開證據](reader-prototype-evidence/INDEX.md)。新建30個容器都以另外的唯讀inspection重新核對，Running／Paused／Restarting=false、Pid0；沒有刪除。[最新獨立重驗](reader-prototype-evidence/reader-independent-verification-with-signal.json)。前一輪9個原型的來源／證據維持不動。

## 環境恢復與保護核對差異

本輪開始時Docker Desktop程序已不在、Engine pipe缺席，原因未確認。沒有容器建立；啟動已安裝Desktop後確認Engine29.9.2，再用新namespace實驗。沒有reset／重設／刪除／改全域設定。

最後原GPU_RENT DB仍172032 bytes、SHA256 `db18bbc225da11cccb6cd2e468e3b19c7e5bf60abde8bc69e4e7018d83256125`；舊184檔及正式collector／watchdog／WorkspaceStore／profile／seccomp來源hash相同。baseline134容器、14Volumes、24Image IDs無缺漏。A／B自訂front／backend完整IDs維持相同、internal／isolated旗標仍符合；A／B Web與ingress目前exited，沒有重新啟動它們，因此目前不能連loopback服務。先前HTTPS PASS是當次證據，不代表現在listener運行。

**Network baseline有差異，未抹除：**舊ID `11d1a98404ac0173643fe7ec6a50568a598a70d27b3a87bafe98009111f1b1be`不在，目前default bridge ID為`0c71d95c2abc73caf26f0057ab6f9144b8df40050a6f4baac2a59f9d318f75a0`。其餘14個baseline Network IDs仍在。Moby初始化程式會刪除舊default bridge再初始化，與本次啟動後差異相符；**但舊baseline只留IDs、未留name對照，因此舊ID就是bridge仍屬推論，不列為已證實映射**。[Moby configureNetworking原始碼](https://github.com/moby/moby/blob/master/daemon/daemon_unix.go)。沒有執行network rm／prune／recreate來掩蓋差異，最初重驗FAIL與後續分列差異的結果都保留。

## 尚未驗證及正式整合邊界

NOT RUN：64MiB完整資料與80MiB archive／Windows大stream壓力、全部Unicode／深度／device／socket、fork／threads／PID重用／D-state／OOM、完整memory／fd／ptrace攻擊、Host crash／Engine loss、Host短暫unpause後refreeze競爭、正式加密儲存／重新讀回／中央上傳／最終owner ZIP、平台完整E2E與真瀏覽器。reader prototype不解除A11／A12的既有FAIL／BLOCKED。

正式helper仍須放進固定唯讀Image、移除診斷fault選項、審查共享PID風險與所有控制路徑、綁Image／source／Engine／raw evidence資格，並接回既有加密、配額、租期、watchdog與撤銷。來源readonly不代表同UID記憶體永遠不可改；安全性依賴runtime已先被可信核心凍結，以及reader退出後才unpause。Host與Docker管理者仍是信任根。

下一步具體檔案、介面、保存／停止順序及驗收見[正式整合設計](SNAPSHOT_INTEGRATION_PROPOSAL_2026-10-28.md)。該階段尚未核准，正式policy保持disabled，不產生假的snapshot資格。

## 全部新容器（完整ID）

| 完整ID | run前綴／角色 | 獨立確認 |
|---|---|---|
| `f0751840fe1bd3c965e9cba4502f4a1ed7c53bcc8f52f9b7150ab868ab2cd59d` | facbe686 / runtime | 已停止／Pid0 |
| `62ee679aeca68864c996b97545f8c376bb64fdeeeaa2ced905ba887a333d5ea5` | facbe686 / reader | 已停止／Pid0 |
| `0b4c3d934d181590dcf8d0d2156064966c6f604941f9b78259861792fedac58e` | a0e107ce / runtime | 已停止／Pid0 |
| `e0408a10b1bcb76b048dd2d59dbb8e31ca76be051341347009107c0613005225` | a0e107ce / reader | 已停止／Pid0 |
| `f1cebe7b8612dfd3f970c1bbe058b7c07c6fb94fa2bf088b3aa1366c1efe4241` | b20db1a7 / runtime | 已停止／Pid0 |
| `e5bbeb244f261987641a2f12483a8823ff472263b0bc78aadf9bced8909c7915` | b20db1a7 / reader | 已停止／Pid0 |
| `242ff850964dda76bebac03e1dae6350730c3305ba621da69061040f19101d49` | b20db1a7 / runtime | 已停止／Pid0 |
| `4ca91f4514dea368566d09fc0a410d0f446597c540afb219cc7fb06bfc4cf9c9` | b20db1a7 / reader | 已停止／Pid0 |
| `f392f5ad2797d6cfceed4b051749ee33537c287b7a03e734b9777740d66de5a4` | b20db1a7 / runtime | 已停止／Pid0 |
| `35cff793ae275484fbfb82ae323daf778eb7421fa71f2fbb4003b8a07c6722e2` | b20db1a7 / reader | 已停止／Pid0 |
| `052a5446be65c5b169464e7d29606ada443a57aedfb4b3e03fb373e2c8144234` | b20db1a7 / runtime | 已停止／Pid0 |
| `6d31a12e9aa700f9f3c31a54ad728df868e6a710478177db9537a8782d37facf` | b20db1a7 / reader | 已停止／Pid0 |
| `8f281a7ad3b48783570b07ff3da997b101e7cded1990bd09a285fba51cba4ea7` | b20db1a7 / runtime | 已停止／Pid0 |
| `85c2917c9c857e9d436bf87039a475ba4dd549d7bc321323845e328845b6b45e` | b20db1a7 / reader | 已停止／Pid0 |
| `7ee0fa3baaee58300e7384a85ccc0fc8eaf64090952f3ee3547856a692afcbf6` | b20db1a7 / runtime | 已停止／Pid0 |
| `16bde761117daade209f3d9ea14bfcc6f5395a05d1469bbc54cbc4ea1339d401` | b20db1a7 / reader | 已停止／Pid0 |
| `787569a3b943c49bcf7d7574d0dd1aa311673d6dd49f1b799316fb794c9b5e16` | b20db1a7 / runtime | 已停止／Pid0 |
| `a963bb3c92d9ea7b64914e19bb05e4157d76186f31ef93dc086195a310911e7a` | b20db1a7 / reader | 已停止／Pid0 |
| `1d1e1cc3c2f41ca3ea3121341cbed7bb57929458dce42c72122c9782b2420100` | b20db1a7 / runtime | 已停止／Pid0 |
| `6ed266806a421a7d73c41ac61e83c13ac3b192f752ea52ec8092925a77f144ae` | b20db1a7 / reader | 已停止／Pid0 |
| `2f7ad328da4ed7fe998d5d0d5c9994e822d8bf6f6ec805b85a57cdcb68570792` | b20db1a7 / runtime | 已停止／Pid0 |
| `277e6d1c3c0066d57d4f6e661e6b4f4d872d7a95ea00ae6e1f360650b17152c9` | b20db1a7 / reader | 已停止／Pid0 |
| `d346ebae7e7a5284dc5694a8fb782a261bb5b54c7728b3716e670c7f1b440fe4` | b20db1a7 / runtime | 已停止／Pid0 |
| `88445746f38afbe8e1ddb2db4406032fe36ca6dd95c4e9ee6d1aa2f11efbb9da` | b20db1a7 / reader | 已停止／Pid0 |
| `1c332e12711ac693b0eb3c6557526b82886065e986088610958bd0ec186c16cc` | b20db1a7 / runtime | 已停止／Pid0 |
| `ed81b2e71623525ca24e2ee048119afd49546089aec46800ac94075b314bfa0d` | b20db1a7 / reader | 已停止／Pid0 |
| `b7381aa2bfa59ec8f134358757836487056ae69cc36512fbe16ef4dccf721fa0` | b20db1a7 / runtime | 已停止／Pid0 |
| `7430330277d6e44aa38de9cfd114cb67de39a192f12d013566a19c58d496f6be` | b20db1a7 / reader | 已停止／Pid0 |

## 補驗：提前解凍會失去reader保護

Host在reader已讀到runtime frozen=1後，故意對自己的runtime提前unpause（約0.8秒）。同UID65532、CapEff0的診斷worker即看見共享PID namespace的reader程序，對PID16送SIGKILL；reader exit137、tar0 bytes。這是**邊界失效的負向證據**，測試成功捕捉預期失敗，不能解讀成提前解凍安全。Host最後確認先停止reader，再停止runtime；兩者均Pid0。

此實測說明drop ALL不阻止同UID互送訊號；共享PID namespace新增的攻擊面是真實的。正式方案必須先pause、reader完全退出且停止確認後才unpause，並鎖定所有Host並行控制路徑。只核對source唯讀或在前後掃描程序都不足以代替這個順序。未測的完整memory／fd／ptrace攻擊仍NOT RUN。

補驗完整ID：reader `fb868f041a51b7bb2a415540dc01f34161cdc830b688aaf63a72f995e56aede5`；runtime `4381b048214d6cdd7464b3f550ab5100bf5c0f1711c0be90128c993e8cac4b6e`。最新獨立核對包含本輪30個診斷容器與上一輪9個，全部停止保留；原DB／來源／容器VolumesImages仍相符，Network ID差異照實保留。
