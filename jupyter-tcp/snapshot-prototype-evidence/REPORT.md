# tmpfs 固定 helper 隔離原型報告（2026-10-28）

整體結果：**BLOCKED**。Docker exec 確實能讀取指定 Image 容器的 tmpfs，正常流程可產出有界 tar 並通過既有 validator／ZIP 內容驗證；但候選的同 UID SIGSTOP freezer 未能建立可信的持續凍結狀態。真實反例是在凍結前設定 POSIX timer 發送 SIGCONT：不需新增 Docker exec、healthcheck、capability 或 Host 存取，worker 可在已觀測為 T 後自行恢復寫檔，再自行 SIGSTOP，使前後兩次程序掃描都是 T。此候選流程不能成為正式 point-in-time collector 的資格證據。

本報告是隔離可行性實驗與待審設計，沒有正式整合、沒有修改生產來源／原 GPU_RENT 資料庫，沒有寫正式 snapshot-qualification.json，也沒有解除啟用 guard。原型內出現 PASS 表示特定測試通過，不能推論整體安全／ready。這是目前候選演算法失敗的證據，不是對所有可能的無新增權限方案所作的不可行性定理。

## 執行範圍與限制

- 只寫 `work/snapshot-prototype/`。唯讀引用 `outputs/GPU_RENT_JUPYTER_TCP/` 的設定與 validator，Host Python 使用 `-B` 防止在來源目錄寫 pycache。
- 只用已存在 Image `sha256:c0d293a63f3aa87d9f5160e803b21b633509205c450087805b4b675f938f74cd`；沒有 pull、build、安裝套件、put_archive、Host bind/socket/npipe 掛載或 Host extract。Docker 自動注入的 init／proc／dev／hosts 等預設掛載可在原始 mountinfo 查證；不是額外提供 Host 資料。
- 新容器都是唯一 name／labels、network none、零 Host port、UID/GID 65532、rootfs read-only、privileged false、cap_drop ALL、no-new-privileges、既有原樣 seccomp、1 CPU、memory = memory+swap = 1 GiB、PID128、runc、init true、private PID namespace（PidMode 空值，未用 host/container PID 模式）。
- 唯一明確提供的 tmpfs：`/workspace`，`rw,noexec,nosuid,nodev,size=67108864,nr_inodes=8192,uid=65532,gid=65532,mode=0700`。實際 mountinfo 顯示 65536k、8192 inode、uid/gid65532、mode700、noexec/nosuid/nodev。程序 probe 顯示 CapEff/Prm/Bnd/Amb 全 0、NoNewPrivs 1、Seccomp 2。
- Docker 29.9.2，Linux amd64，Kernel 6.18.54.1-microsoft-standard-WSL2。Host 透過已核准的 `require_escalated` 執行一般使用者本機實驗；沒有修改系統設定。
- finally 操作前重讀完整 64 字元 ID、run label、scope label 與 name；只停止本輪建立的容器並保留。最後獨立唯讀 inspection 確認全部 **9 個** `exited`、Running/Paused/Restarting=false、Pid=0。既有容器／volume／image／證據未停止、修改或刪除。

## 實測結果

| 測試 | 結果 | 實際證據與界限 |
|---|---|---|
| tmpfs 非空二進位檔 → exec tar → 原 validated_files → 原 export_zip | PASS | 4116 bytes sentinel 和 8 bytes counter 共4124 bytes；tar10240、ZIP4336 bytes；ZIP 每項 bytes 與 validator 結果相等，未解到Host檔案系統。 |
| 正常同UID freeze／resume | PASS | PID7 被 pidfd SIGSTOP；0.35秒 hold 內 counter85不變、state T；finally pidfd SIGCONT 後 counter97→122。只代表合作 worker 的正常情境。 |
| symlink（含指向 /etc/passwd） | PASS：拒絕 | 無 tar stdout；finally 恢復worker，counter176→201。未跟隨連結。 |
| FIFO | PASS：拒絕 | 不開啟FIFO讀取；無tar stdout；worker268→294。 |
| hardlink | PASS：拒絕 | nlink>1直接拒絕，不退化成普通檔悄悄收集；worker373→400。 |
| colon 不安全檔名 | PASS：拒絕 | 無tar stdout；worker467→495。 |
| sparse logical size 67108865 bytes | PASS：拒絕 | 物理tmpfs配額不限制 sparse 邏輯長度；helper自有64MiB累計檔案bytes限制確實擋住，worker561→588。 |
| helper inode budget | PASS：拒絕 | 固定Host測試版本把上限降低為2，root+2檔超限；不是宣稱實際能在8192-inode tmpfs放8193個inode。 |
| 8192-inode tmpfs實際配額 | PASS | root+2既有檔+8189個新空檔後，下一個os.open回ENOSPC；只清理本診斷容器內自行建立的quota檔。 |
| freeze後注入例外 | PASS：恢復 | finally執行，worker757→783；沒有成功封存。 |
| SIGTERM取消helper | PASS：恢復 | 固定訊號處理轉例外，finally執行，worker828→855。此測試以Host受信任的新exec送訊號。 |
| SIGKILL helper | FAIL：無finally | exit137；worker仍T。Host核對完整ID+labels後停止自己的診斷容器。恢復服務沒有通過，fail-closed停止有通過。 |
| SIGSTOP helper／Host deadline | PASS：明確停止 | helper無法自復原；Host約12秒deadline後stop(timeout2)並確認自己的容器exited/Pid0；沒有宣稱finally會執行。 |
| freeze後Host新exec寫檔 | FAIL：集合不封閉（控制面示範） | 固定點掃描之後的新exec能寫late-exec。Host屬受信任控制面，這不是Notebook自行呼叫Docker的證據。正式op lock仍應防止此並行。 |
| 診斷healthcheck短命程序 | FAIL：集合不封閉（控制面示範） | 凍結前paths只有counter/sentinel；2.3秒後多health-events，但兩端process清單仍僅worker T。這個寫檔healthcheck是Host固定測試程式；現行固定probe並不如此寫workspace，不能聲稱它已被突破。 |
| 預先設定timer→SIGCONT、worker持續寫 | FAIL：持續凍結遭突破 | 完全沒有hold期間Host新exec／healthcheck；已凍結worker T於1.5秒內counter58→218，最後S。 |
| 預先設定timer→SIGCONT、寫完自行SIGSTOP | **FAIL：前後T仍變動** | PID7/start498822，frozen與hold兩端都是T，1.35秒內counter0→4；/proc/7/timers明列signal18、ClockID1；existing validator仍接受tar。 |
| fork競爭、PID重用壓力、D-state、OOM、Host崩潰 | NOT RUN | 不把程式碼防護或理論分析寫成已通過的測試。 |
| 全面敵對程序安全、可信point-in-time | **BLOCKED** | 正常bytes roundtrip不補足quiescence保證；timer反例已否定本版同UID freezer。 |

實驗只用一個counter觀察凍結期間是否有寫入；沒有用「兩檔計數必須相等」定義一致性。counter變動直接反證持續freeze，並不單憑此聲稱該次具體tar一定不存在任何共同時間點。真正point-in-time只要求所有收集檔案對應同一filesystem view，不等於應用交易／Notebook多步操作原子性。沒有可靠停寫證明就不能承諾前者。

## 決定性timer反例

`run_timer_restop.py` 的固定Host測試worker使用stdlib ctypes呼叫 libc `timer_create(CLOCK_MONOTONIC, SIGEV_SIGNAL/SIGCONT)`，以1秒後開始、每250ms一次的timer喚醒自己。SIGCONT handler寫一個完整8-byte counter後對自己SIGSTOP。容器entrypoint即已設定timer；helper hold期間沒有額外Docker呼叫，healthcheck關閉。

`snapshot-prototype-3de28d197f9a413b8cc7c53baaa36886/timer-sigcont-write-restop.stderr` 記錄：

```text
frozen: PID7, start498822, state T
hold before: counter0
hold after 1.35s: counter4, PID7/start498822, state T
tar10240 bytes accepted by existing validated_files
```

固定seccomp本來允許timer_create／timer_settime；實驗沒有更改profile。pidfd可固定訊號目標身分，無法阻止kernel之後送SIGCONT。對檔案做單次fstat前後比對、對程序做前後T掃描，都不等於整段時間封閉的凍結狀態。單純在prototype把hold.equal=false改成拒絕，只對特定已知counter有效，不是對任意Notebook資料的一般解法。

Linux文件說明timer可在到期時發指定signal，而SIGCONT會恢復已停止程序；這與本機反例相符。[timer_create(2)](https://man7.org/linux/man-pages/man2/timer_create.2.html)、[signal(7)](https://man7.org/linux/man-pages/man7/signal.7.html)。同UID具訊號權限，不需要CAP_KILL；SIGKILL／SIGSTOP不能由helper捕捉而保證finally。[kill(2)](https://man7.org/linux/man-pages/man2/kill.2.html)、[signal(2)](https://man7.org/linux/man-pages/man2/signal.2.html)。

## helper實作與未證明的邊界

prototype不讀argv／stdin／Notebook指定target，使用固定 `/workspace`，由Host以 `python -I -c <fixed source>` 注入執行，沒有在readonly Image寫helper。正式版才應把審查後helper放到Image固定唯讀路徑；本原型沒有建新Image。

程序以/proc stat starttime記錄身分，pidfd_open後再次比對，SIGSTOP／SIGCONT都用同一pidfd，避免在恢復時把數字PID重用後的新程序誤當原目標；已經T的程序設計為不擅自恢復。每次檢查所有threads，無法確認停止就拒絕，迴圈有時間／次數上限。pidfd語義有官方依據，但本輪沒有實際製造PID重用、已停止程序、forkstorm或多threads壓力，所以這些只列設計／NOT RUN。[pidfd_send_signal(2)](https://man7.org/linux/man-pages/man2/pidfd_send_signal.2.html)。starttime以tick計並非額外的不可重複密碼身分，原型仍需審查綁定流程與PID退出競爭。

PID1在本機是UID65532的Docker init，不可以只靠name就任意排除。prototype核對固定 `/sbin/docker-init` cmdline與解析後exe `/usr/sbin/docker-init`，記錄其binary SHA256 `f17d5b17245e589a39aceabecb57ac05c56460f66955dd79bf21f63fcc8edcaf`。首次試驗因誤把exe實際路徑預期為/sbin而明確拒絕並停止自己容器，沒有放過未知PID1。正式流程仍需綁定Engine/init binary與已核准行為；這個Hash是觀測值，不是另一份獨立審查的trust anchor。PID1具有namespace特殊signal語義，本輪未對PID1送危險訊號。[pid_namespaces(7)](https://man7.org/linux/man-pages/man7/pid_namespaces.7.html)。

封存以dirfd + O_NOFOLLOW逐層走訪，拒絕symlink/FIFO/device/socket/非普通型態／hardlink，限制bytes/inodes/depth/path/casefold衝突，O_NONBLOCK避免類型競爭造成FIFO永久阻塞，fstat核對開啟身分和前後metadata。tar使用dense USTAR、單一workspace prefix、記憶體中建完才輸出；不輸出部分成功archive。prototype相對路徑保守限100字元、深度64，較既有validator嚴格，這是仍待產品審查的相容性限制。沒有製造device/socket測試；任意Unicode／極限深度、滿80MiB、所有metadata race也未驗。

Host按stdout80MiB／stderr1MiB限制收流、監控約12秒deadline；若helper掛住，只有Host可stop容器。此上限控制原型收流，並不證明抵抗所有惡意stream framing／allocation攻擊。Host/Agent整體崩潰時finally也不會執行，必須依靠獨立watchdog與持久化操作狀態，這次沒有跑該失效情境。

同UID的惡意程序在被完全凍住之前仍可對helper送SIGKILL/SIGSTOP造成DoS，readonly來源不能防止signal。既有seccomp也有特定條件的ptrace/process_vm_*允許規則；實際Yama/dumpable／memory tamper防護本輪未驗，不能保證helper記憶體不可被同UID修改。程序D態是不可中斷等待，本版只接受T/t/Z/X，不能把送出SIGSTOP成功當作已停止；遇到長期D態應拒絕、超時停止，若Engine也無法確認停止，必須維持BLOCKED並報停機未完成，不能假裝已恢復或已停妥。[proc_pid_stat(5)](https://man7.org/linux/man-pages/man5/proc_pid_stat.5.html)。

## 已保存的hash

| 項目 | SHA256 |
|---|---|
| 主run原始tar（10240 bytes） | `cf8d90a4090d00997ab86ffe04e07f881a6f9b0a699c8ececf9ebd45e24c33eb` |
| 主run ZIP（4336 bytes） | `e5d0e7819d6eec3fd1fbd8d79604169f6a86811a027b6b4bc88bd48c752ed5fb` |
| sentinel原始／validator／ZIP內容（4116 bytes） | `d0cab93360825efb70705fd1076714a49657ca2624f5767a7b3be7760e3547b2` |
| T→T反例tar（10240 bytes） | `9e35cf49b69be9d5f81adc467ef4639bec09526407fe50d80c5c30e944c8be32` |

ZIP封裝metadata包含建立時間，因此不同run的ZIP整體Hash可能不同；每一個留存ZIP均有自己的原始Hash與bytes內容比較證據。

| 主run來源 | SHA256（執行時） |
|---|---|
| `fixed_helper.py` | `9d92a60a13b0b50a282f7d7bd0aebb5aa4dfc17d2ee9633cfa5ac06660f190ae` |
| `run_prototype.py` | `e4f664584cb066f94b3a2943509f40a43bbad82d9530d9ef92cb9ae7b00d0233` |
| `workspace_store.py` | `beccf7c7e289a993af42071101eaa96b0020b94b09ff294ad589baeb1e220f47` |
| `jupyter_executor.py` | `5efcdb2f7661ecbc08d4136419eecb4a16717a64753a39010f786ef220f8e6e8` |
| `seccomp.json` | `01536f1d1df938ae611eba20d6349e0de7a99b6ecdee1549427a0b01b8301e28` |
| `approved-profile.json` | `f28fd1e83fdc8ccd840b115e88ecefd256580ca80914337b033cee033915f968` |

每個run的 `run_prototype.executed.py`／`fixed_helper.executed.py` 與當時記錄的SHA256相符；每個scenario另留完整實際helper文字、stderr事件、tar。原始runner後來只在本原型目錄重構為可匯入，給T→T補測共用配置；當時版本已依Hash精確還原留存，沒有改寫既有evidence.json。原始輸出來源的4個SHA256最後再次比對，均保持相同。Hash總表在 `ARTIFACT_SHA256.json`。

## 命令與證據索引

Host既有唯讀環境：

```powershell
$python = 'C:/Users/user/Documents/Codex/2026-10-22/gpu-rent-readme-simulation-md-gpu/work/jupyter-venv/Scripts/python.exe'
& $python -B 'C:/Users/user/Documents/Codex/2026-10-28/readme-jupyter-cpu-md-phase5-resumed/work/snapshot-prototype/run_prototype.py'
& $python -B 'C:/Users/user/Documents/Codex/2026-10-28/readme-jupyter-cpu-md-phase5-resumed/work/snapshot-prototype/run_timer_restop.py'
& $python -B 'C:/Users/user/Documents/Codex/2026-10-28/readme-jupyter-cpu-md-phase5-resumed/work/snapshot-prototype/inspect_retained.py'
```

前三次runner輸出各留 `run-01.log`／`run-02.log`／`run-03.log`，T→T補測留 `run-04-restop.log`。這些是當次實驗命令；**不要因閱讀報告而重跑**，因為會再建立診斷容器。容器create完整kwargs、所有固定exec argv／source與完整ID均見每個run/evidence.json的containers／commands，並保留當時配置、Config、HostConfig、Mounts、NetworkSettings。報告生成與inspection只用檔案讀取／inspect，不接平台Rental/policy。

- 主要完整run：`snapshot-prototype-1c647547765448179b79260ddad66efc/evidence.json`（正常與拒絕／取消／SIGKILL／timeout／healthcheck／timer）。
- T→T補測：`snapshot-prototype-3de28d197f9a413b8cc7c53baaa36886/evidence.json`、`timers-preflight.stdout`、`timer-sigcont-write-restop.stderr`。
- 第二次正常／拒絕測試：`snapshot-prototype-2a482419e2ca4161a449a58259d46a5d/`，全部保留。
- 首次失敗：`snapshot-prototype-b7a90e385d7c4568b1f20e14777d1160/`，PID1路徑檢查失敗；finally停止，沒有將它記為封存成功。
- 最後獨立確認：`retained-final-inspection.json`／`final-inspection.log`。
- 交付前離線重驗：`verification.json`；重新讀tar／ZIP、原validator內容、8種拒絕／恢復、T→T反例、全部9個停止證據、來源與每輪執行版本Hash、所有保留Python語法，命令exit0。它只確認證據可重讀，整體snapshot qualification依然BLOCKED。
- 已確認daemon archive看不到tmpfs的原始根因證據維持在外層 `work/ingress-implementation/tmpfs-archive-diagnosis.json`，本原型沒有改它。

## 全部診斷容器（保留，已停止）

| 完整ID | 完整name | 最後獨立確認 |
|---|---|---|
| `26956ed4b09676258b0addfc28de136617096727683ea42de8c3dbe6d23a0830` | `snapshot-prototype-1c647547765448179b79260ddad66efc-baseline` | exited / Pid 0 |
| `6109bd590b6dbda71197d238090f821a8a8312b424fec528bb10a0e92869536c` | `snapshot-prototype-1c647547765448179b79260ddad66efc-healthcheck` | exited / Pid 0 |
| `1cc9a5aea97a161e59b9bc513d8c668f590bf1247a42dbf9cb38ade2cd6ff440` | `snapshot-prototype-1c647547765448179b79260ddad66efc-self-continue-timer` | exited / Pid 0 |
| `2d6e981d42b8dc55d949e1895f44631e3a378ad47d8fbf32ca502a6857d0fe1c` | `snapshot-prototype-1c647547765448179b79260ddad66efc-timeout` | exited / Pid 0 |
| `4bf925a4ec90ba2f0d8fde8c867733afeefbaa0a56c3c750f8e0db87d4551a01` | `snapshot-prototype-2a482419e2ca4161a449a58259d46a5d-baseline` | exited / Pid 0 |
| `43060f710ab9ea63d3690ec00450bcec000c99f712300f9a7ae8f468b2f427de` | `snapshot-prototype-2a482419e2ca4161a449a58259d46a5d-healthcheck` | exited / Pid 0 |
| `a2c96c5fa33c413d6121bbbde8dc9d061d3ae95e5ad2d2bc8a468d57b7822f6b` | `snapshot-prototype-2a482419e2ca4161a449a58259d46a5d-timeout` | exited / Pid 0 |
| `ee57b761f2a88e3ade524c724d4c47caae998157a1be5dfd908c13e3a7cfb594` | `snapshot-prototype-3de28d197f9a413b8cc7c53baaa36886-self-continue-restop` | exited / Pid 0 |
| `ca57c1a0b8a2f96e1d5f386e72ebf8931bce5aaaad214b4ce5aa6e8d38a12938` | `snapshot-prototype-b7a90e385d7c4568b1f20e14777d1160-baseline` | exited / Pid 0 |

全部labels：`snapshot-prototype.run=<name中的run UUID>`、`snapshot-prototype.scope=network-none-fixed-helper`。未對任何其他容器執行stop／pause／remove。

## 正式整合前的待審設計與驗收

目前不應把此helper移入正式collector。先解決可強制維持的filesystem view；限制不能弱化，失敗仍回BLOCKED。增加程序掃描次數、比較兩端T狀態或只改tar入口都不足以處理本輪timer反例。把timer syscall移出seccomp屬安全設定變更，沒有在這次做，也不能不經審查就當成一般修補。

下列是設計工作範圍，沒有核准正式實作：

| 預計檔案／流程 | 必要改動或證據 |
|---|---|
| `docker/jupyter-cpu/`固定collector、新Image | 固定唯讀入口、無任意target/command；明確不可被同UID控制的信任邊界；重建Image、source/hash/pin、audit與review。原Image本輪保持不動。 |
| `gpu_hosts/jupyter_agent.py`／watchdog snapshot呼叫 | 延續既有operation lock；凍結前撤銷／阻止入口與所有並行可寫控制路徑；可靠取得同一filesystem view後才能接受結果。不能只相信helper stdout說frozen。 |
| helper異常與stop流程 | helper失敗、取消、超時、SIGKILL/SIGSTOP、完整性未明、恢復未確認時，先撤銷入口，用既有JupyterStopExecutor確認正確runtime容器物理停止；保留上一個完整成功快照。這是fail-closed終止服務，不承諾復原服務。若停止未確認，保留未完成狀態供watchdog重試且不能報已保存／已停止。 |
| Host archive validator／WorkspaceStore | 只接有界完整bytes；既有validated_files/export_zip、加密、配額、原子append-only儲存與上傳繼續；任何format/型態/path/大小違規拒絕，不Host extract，不跳過不支援項。 |
| 來源／資格／啟用gate | 來源、Image、helper、Engine、seccomp與端到端證據需精確綁定；只有正式審查與完整驗收後才能產生資格，隔離原型的正常PASS不能解除目前guard。 |
| Docker live＋平台E2E | tmpfs真檔→可信collector→現有validator→加密保留／讀回→最後ZIP bytes相等；正常與到期／generation／登出／改密碼撤銷及停止順序；失敗仍保留上個成功快照、停止可查證。原GPU_RENT DB保持獨立。 |

後續驗收必須加入這次的預設POSIX SIGCONT timer（持續寫與寫後自停兩種）、同UID訊號DoS、helper/Host crash、fork/threads/PID重用、D態／停止失敗、資源壓力、所有archive極限與惡意路徑；每個情境都要明確觀測「成功可信封存」或「拒絕且確認停止」，不能以沒有error訊息當成功。

另有**未核准、NOT RUN**候選：獨立trusted helper容器（network none、cap_drop ALL、UID65532），以 `pid_mode=container:<runtime>` 看目標 `/proc/<pid>/root/workspace`，在Docker pause runtime cgroup時讀取。若能如此把trusted reader放在runtime cgroup之外，可能避免一併pause reader；但它新增跨容器PID namespace共享與/proc存取權限面，**違反本輪只允許private PID namespace的實驗範圍，所以完全沒有建立／執行**。需另行明確授權、身分/cgroup隔離、路徑存取與PID1/read-only/capability安全設計後再做隔離可行性實驗；不能把此描述當成通過方案。Linux cgroup freezer文件描述的是kernel管理的群組凍結，與本次使用者層SIGSTOP掃描不同。[cgroup v2](https://www.kernel.org/doc/html/latest/admin-guide/cgroup-v2.html)。

正式整合尚待確認；目前維持BLOCKED，並保留本輪全部原型程式、命令、封存、ZIP、stderr與容器證據。
