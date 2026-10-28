# 2026-10-28公開證據索引

此目錄是原始證據的選定副本，不含任何部署秘密。不是原始工作目錄的完整備份。
原始失敗、原型tar／ZIP及各版本全部保留，沒有刪除或改寫成功。

| 檔案 | 範圍／結果 |
|---|---|
| [tests-final-151.log](tests-final-151.log) | 最新151測試PASS，含Engine斷線BLOCKED；不是完整平台E2E |
| [tests-final-150.log](tests-final-150.log) | 前一輪150測試PASS，原證據保留 |
| [tests-legacy-76.log](tests-legacy-76.log) | 本輪76原流程PASS，含3個真Docker smoke |
| [network-boundaries.json](network-boundaries.json) | 本機受控正向／負向測試PASS；獨立LAN NOT RUN |
| [deployment-b-network-preflight.json](deployment-b-network-preflight.json) | 平台E2E前先驗B的Host／Docker管理候選端點 |
| [e2e-platform-fail.json](e2e-platform-fail.json) | 真HTTPS、kernel、撤銷、到期停止；最終ZIP FAIL |
| [tmpfs-archive-diagnosis.json](tmpfs-archive-diagnosis.json) | 真tmpfs檔存在，Docker archive running／paused皆空目錄 |
| [activation-blocked.json](activation-blocked.json)、[e2e-blocked.json](e2e-blocked.json) | 缺保存資格拒絕；不是保存通過 |
| [secure-failed-e2e.json](secure-failed-e2e.json) | 本次policy關閉、先確認停止再處理workers |
| [final-protection-state.json](final-protection-state.json) | 原DB／舊184檔／baseline Docker資源保留；本次policy disabled、runtime停止 |
| [jupyter-image-qualification.json](jupyter-image-qualification.json) | 固定Image、network none真kernel／檔案／配額；不是平台E2E |
| [web-qualification.json](web-qualification.json) | 實物UID／caps／seccomp／來源context核對 |
| [web-image.json](web-image.json)、[web-review.json](web-review.json) | 固定Image／context與四份raw evidence hashes |
| [audit-summary.json](audit-summary.json)、[web-risk-review.md](web-risk-review.md) | 有條件本機風險判斷；兩個Image各44 High，不是零漏洞 |
| web-os-scan.json、jupyter-os-scan.json | 完整原始OS scan JSON |
| web-python-audit.json、agent-python-audit.json、jupyter-python-audit.json | 三份原始Python audit |
| cleanup-red.log、cleanup-green.log | 最後停止收尾測試RED／GREEN；未做全面live故障注入 |
| [SOURCE_CHANGES.json](SOURCE_CHANGES.json) | 相對舊交付的檔案Hash差異 |
| [ARTIFACT_SHA256.json](ARTIFACT_SHA256.json) | 本公開證據目錄每檔Hash（不列自身） |

[快照隔離原型完整保留資料](../snapshot-prototype-evidence/REPORT.md)包含正常／拒絕／失敗案例、
固定helper、各執行版本、tar／ZIP及其SHA256。整體保存資格BLOCKED；不能用其中單項PASS解除guard。

真Chrome當時由Chrome extension建立新頁面，導覽回net::ERR_CERT_AUTHORITY_INVALID；
該錯誤頁無法attach，沒有把缺截圖補成瀏覽器PASS。完整瀏覽器驗收仍BLOCKED／NOT RUN。


## reader續作更新

[reader原型報告](../SNAPSHOT_READER_PROTOTYPE_REPORT_2026-10-28.md)、
[全部原型證據與離線重讀](../reader-prototype-evidence/INDEX.md)、
[正式整合待確認方案](../SNAPSHOT_INTEGRATION_PROPOSAL_2026-10-28.md)。
最終30個新＋9個舊診斷容器確認停止；同UID提前解凍訊號反例保留。
原DB／來源／容器VolumesImages保留；Network baseline一項ID差異未抹除。
A／B服務目前exited；本索引前面的入口與policy運行結果描述當時測試。
delivery-validation-reader.json只驗檔案／語法／連結／context，不能代替平台E2E或將Network差異改成PASS。
