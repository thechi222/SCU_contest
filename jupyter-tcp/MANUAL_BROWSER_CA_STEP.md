# reader續作後的服務狀態

A／B Web與ingress目前exited。人工信任CA不會啟動服務，也不代表snapshot合格；現在不能完成Lab瀏覽器驗收。下方保留原CA的人工核對步驟，CA沒有由程式安裝。正式整合尚待確認，policy不啟用。

# 真實 Chrome／Edge 的人工 CA 步驟

目前測試部署：`nb-26dc5cb8806448bdac97b3419360cd70`；網址 `https://127.0.0.1:9443/accounts/login/`。
Chrome 已實際回報 `net::ERR_CERT_AUTHORITY_INVALID`。沒有略過警告或關閉 TLS 驗證。

本檔是給使用者自行操作的說明，Codex 沒有安裝 CA。若不希望新增信任，告知即可，瀏覽器驗收會保留 BLOCKED。

公開憑證：`C:\Users\user\Documents\Codex\2026-10-28\readme-jupyter-cpu-md-phase5-resumed\outputs\CPU_LOCAL_TEST_CA_26dc5cb8.crt`

- PEM 檔案 SHA256：`77b7b2ddf8f2584013e62fb1da3d871472a851b37d48441f06d31fae410477c9`
- 憑證 DER SHA256 指紋：`cc4370856f03b29c3c36885c81da5e68c2251271fa07a8ad5cc36fab65c69c5a`
- CA 到期：2026-11-27 11:23:31（Asia/Taipei）。leaf 憑證效期較短，仍須正常驗證。

信任 CA 後，目前使用者會接受它簽發的憑證；CA 私鑰必須留在本機受保護的測試目錄。只操作這份公開 `.crt`，不要匯入 `ca.key` 或 `server.key`。

若你決定信任，請自己在一般 PowerShell 執行：

```powershell
$PublicCA = 'C:\Users\user\Documents\Codex\2026-10-28\readme-jupyter-cpu-md-phase5-resumed\outputs\CPU_LOCAL_TEST_CA_26dc5cb8.crt'
Get-FileHash -LiteralPath $PublicCA -Algorithm SHA256
# 先人工比對上面的 PEM 檔案 SHA256。
Import-Certificate -FilePath $PublicCA -CertStoreLocation Cert:\CurrentUser\Root
```

或由你自行雙擊 `.crt`，選擇安裝至「目前使用者」的「受信任的根憑證授權單位」。不要改成忽略瀏覽器憑證錯誤。

完成後回覆「已手動信任 CA」，我會重新在真實 Chrome 驗證；不會只因為指令完成就將 A12 標 PASS。
