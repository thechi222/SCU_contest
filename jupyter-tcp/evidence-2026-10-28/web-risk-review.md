# 本機 CPU Web／TCP ingress 有條件風險審查

日期：2026-10-28（Asia/Taipei）。範圍只限 Windows 本機 IPv4 loopback CPU 開發。
Image：sha256:34343c038a382c427afebaf0f2d99aabd8b309c2d0db260d4206aa3bb15e7a44；來源 context SHA256：d1d71c5ae46b532fa7d313875afab160c57f7bf0b2a4367bc2d898b752d6861c。
原始OS scan exit1，Critical0／High44／Medium58／Low61／Unknown1；沒有已提供修補版本，不是零漏洞。
Python audit 的實際原始結果沒有 vulnerable dependency。掃描以本機匯出tar執行，Image／SBOM未上傳。

這是閱讀原始結果、實機資格及獨立審查後的本次風險判斷，不是只因scanner退出碼或檔名就自動核准。
第一輪獨立審查允許policy disabled的本機邊界測試，並要求修relay單向idle、補TLS負向及撤銷證據。
relay已由真TCP RED→GREEN修成雙向共享活動時間；drain與close仍有界；新Image已重新建置及實物驗證。
wrongCA／wrongSAN／expired leaf及不重試gate已有真TLS證據。未完成的網路／E2E／瀏覽器不能稱PASS。

## High 根因及本次判斷

- CVE-2025-69720：infocmp CLI缺席，relay不呼叫CLI。
- CVE-2026-16742：systemd-homed缺席，沒有homed帳號管理服務。
- CVE-2026-54369：沒有特權ACL caller；gateway無mount、同一非root UID，不接受使用者路徑參數。
- CVE-2026-76642／78408／78409／78410：mount、umount、nsenter缺席；setid為空、capabilities皆0，沒有特權mount/fstab流程。
- CVE-2026-9538：實機確認Web Image的Archive/Tar.pm缺席；relay不解析封存，Web使用既有有界Python封存處理。

各項原始公告均為 https://security-tracker.debian.org/tracker/ 後接上述CVE ID；前輪獨立審查已依公告核對根因。
Medium／Low／Unknown保留在原始JSON；本機範圍依舊OS_REVIEW的API／CLI攻擊前提判斷，不把no-dsa當成不存在風險。
租借者可在自身Notebook執行原生程式，因此容器／核心隔離仍是重要剩餘信任，不能當公開多租戶服務安全背書。

## NAT 新增的風險與准入條件

普通NAT只給ingress。它可能對Host／LAN／Internet建立出站連線；DNS=127、dropALL和ip_forward=0都不是出站ACL。
Gateway失陷時仍能觀察TLS metadata、阻斷連線或嘗試橫向連線，因此必須實測Docker TCP管理endpoint不可達；
不得啟用Docker TCP或放寬Web隔離來測試。Web及Notebook維持internal＋isolated，沒有Host Port。
Image實物已確認UID10001、read-only測試配置、無Docker SDK/socket、ip_forward0、cap0、seccomp2、NoNewPrivs1、0700目錄。
Gateway無金鑰／DB／Volume掛載，Web保留TLS及既有所有應用認證、readiness及撤銷。

允許建立全新namespace、policy disabled的loopback部署以做邊界驗證；只在必要Docker／私有網路安全前置實測通過、
獨立watchdog在線後，才能暫時啟用本次本機E2E policy。LAN獨立來源因使用者沒有第二台電腦明確標NOT RUN。
沒有核准LAN／Internet發布、GPU、原DB修改、全域防火牆／daemon修改或任何既有Docker資料刪除。
錯CA／hostname／過期必須失敗，不能用verify=False。瀏覽器CA需使用者人工信任，不能自動安裝。
