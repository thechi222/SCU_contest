# 下一階段待確認：cgroup 凍結下的獨立 reader 隔離原型

2026-10-28。**設計提案，未核准、NOT RUN。** 目前只獲准並完成「同一容器內固定helper、既有權限限制」原型；其停寫假設已被SIGCONT timer反例否定。[已完成原型報告](SNAPSHOT_PROTOTYPE_REPORT_2026-10-28.md)。目前正式租借仍BLOCKED，不能以本提案替代資格。

## 要先回答的問題

Docker pause可把runtime整組程序交給核心凍結，卻也會凍住同容器內的reader。下一個可行性問題是：**在不同cgroup的受信任reader，能否在完全不增加capability／Host mount的情況下，讀到已pause runtime的同一份tmpfs？**

候選reader容器加入目標的PID namespace，但保留自己的mount namespace與cgroup：`pid_mode=container:<精確完整runtime ID>`，由固定程式讀取經核對的`/proc/1/root/workspace`。PID namespace決定程序可見性；cgroup決定哪些程序被一同凍結；共享前者不應被當作自動共享後者。[Linux cgroup v2文件](https://docs.kernel.org/admin-guide/cgroup-v2.html)。這裡仍需實機驗證，不能僅據理論宣稱Docker實作必然可行。

## 為何需要另行確認

這會使reader可看見runtime程序，並引入跨容器的`/proc`存取與同UID訊號權限，超出本輪原型的private PID namespace限制。使用者已要求：若擴大權限或改變既有安全架構，先停止該部分並說明。因此本輪沒有建立這種容器、沒有修改正式executor或seccomp；此提案只讓下一步成為可審查的具體範圍。

這不是要求允許root、CAP_SYS_PTRACE、CAP_SYS_ADMIN、privileged、Host PID／network、Docker socket或Host bind mount。若在既有限制下因`/proc`／dumpable／LSM或Docker行為而無法讀取，原型應回BLOCKED，不自行追加上述權限。

## 擬授權的原型範圍

| 面向 | 固定界限 |
|---|---|
| 資源 | 全新namespace／診斷runtime／reader，新的證據目錄；不連原平台DB，不建立平台Rental，不啟用policy |
| Image | 沿用目前固定Jupyter Image `sha256:c0d293a63f3aa87d9f5160e803b21b633509205c450087805b4b675f938f74cd`；不pull／不覆寫tag，不先整合正式Image |
| runtime | network none、零Host Port、UID65532、private PID namespace、原seccomp、drop ALL、read-only rootfs、固定tmpfs及原CPU／RAM／PID限制 |
| reader | network none、零Host Port、UID65532、drop ALL、原seccomp、no-new-privileges、read-only rootfs、獨立mount namespace／cgroup、0.25CPU／256MiB RAM與memory+swap／PID32；只新增指定runtime的PID namespace共享 |
| 儲存 | 沒有Host mount、named Volume、Docker socket、secret／key掛載；不Host extract；reader不應對runtime workspace寫入 |
| 程式 | Host固定來源／Hash，不接受Notebook提供任意command／路徑／PID；有界stdout tar／stderr與整體deadline |
| 本輪預計檔案 | 只在`work/snapshot-reader-prototype-<新GUID>/`建立runner、固定reader、診斷worker、測試／證據／報告；正式來源與qualification不修改 |
| 清理 | 僅停止本次自己新建並核對完整ID、name與labels的兩類容器；不刪除，未知停止狀態回FAIL／BLOCKED並列救援身分 |

**read-only reader rootfs不代表目標tmpfs變成唯讀。** `cap_drop ALL`也不自動禁止同UID的訊號或proc權限。需要先凍結不受信任runtime、核對其cgroup frozen，再建立reader；reader停止確認後才考慮unpause。任何未凍結並行、reader異常或身分不明都不能接受tar為可信快照。

## 擬驗證流程

1. 建立新network-none runtime，寫入有已知SHA256的文字／二進位／多檔資料，啟動預設SIGCONT timer寫後自停的惡意worker。保存完整Docker配置、mountinfo、PID namespace／cgroup證據。
2. 由Host核對完整runtime ID與labels，Docker pause；確認Docker Paused及核心可取得的cgroup凍結狀態。若無法得到足夠證據則BLOCKED，不以送pause命令成功代替。
3. 建立固定reader，核對reader與runtime共享PID namespace、卻屬不同cgroup／mount namespace。確認reader確實能運行，目標writer在整個測試hold區間無進展；重做前後T反例，避免只看程序掃描。
4. reader只走固定的proc root，開固定workspace dirfd，再用O_NOFOLLOW等有界走訪；既有path／type／size／inode驗證繼續。開啟前後identity、程序生命週期與mount變更都列競爭測試；不接受runtime回報的「我已凍結」自證。
5. 有界tar交現有`validated_files`／`export_zip`，逐檔bytes／SHA256相等。這只證明原型流程，不產生正式snapshot資格。
6. reader成功或失敗都先停止並確認reader；若安全狀態不明，停止本次runtime，不宣稱復原成功。正常測試可在確認reader完全退出後解除pause，核對worker恢復；停止前另重作最終捕捉。

## 必須明列的驗收條件

| 條件 | 要取得的實測證據 |
|---|---|
| 隔離維持 | 兩容器network none、零Port、無額外capability／mount／socket；Host僅用既有本機管理權 |
| 程序與凍結身分 | 固定runtime PID1及namespace生命週期可核對；reader在不同cgroup，runtime持續凍結；不能靠數字PID或前後T狀態猜測 |
| 真tmpfs bytes | 同一tmpfs／非空二進位→reader→原validator→ZIP逐檔相等；不能以rootfs檔案代替 |
| timer反例 | 預設SIGCONT持續寫、寫後自停兩種都不得在凍結期間進展；無Host新exec或healthcheck介入的主要對照 |
| 惡意路徑／型態 | symlink／FIFO／hardlink／unsafe path／超大小／inode／casefold衝突等拒絕，不得悄悄跳過 |
| reader與控制面故障 | SIGKILL／SIGSTOP／timeout／stdout超額／Docker API失聯／意外unpause時，明確拒絕及停止確認；未執行情境NOT RUN |
| namespace／proc攻擊面 | runtime不可控制reader來源／參數；共享PID造成訊號／記憶體／fd存取風險需測與報告；不能把pause假設掩蓋未驗的並行入口 |
| 原資料保護 | 原DB、原來源Hash與Docker baseline保留；僅停止本次自己的容器，無刪除或全域設定變更 |

若可行性通過，仍須先提交正式整合設計供確認：固定reader Image與資格、安全executor身分驗證、Agent／watchdog operation lock、freeze／resume／stop順序、記帳／加密／上傳／最後ZIP，以及相應live故障測試。**本提案的核准只授權隔離原型，不授權正式整合、解除guard或改動入口網路。**
