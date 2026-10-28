# reader隔離原型證據

四個目錄均為當次原始輸出副本，沒有覆寫失敗或刪除容器。
matrix-success/evidence.json有12case及24容器完整配置／commands，逐case的.reader.py是當時固定來源。
raw tar／ZIP／stderr只含合成診斷資料，沒有平台帳密或實際使用者檔案。
engine-unavailable與text-log-transport-failure保留BLOCKED；reader-independent-verification-initial.json保留Network ID差異導致的初次FAIL。
後續獨立重驗明確分列該差異，不是所有環境保護檢查都PASS。

run_probe.py／run_matrix.py／verify_live.executed.py是當時來源的審查副本；不要從此目錄重跑，
因為它們使用當時工作路徑／會建立新容器。下方verify_offline.py只讀證據，不連Docker、不extract、不新建資源。

完整解釋見[reader報告](../SNAPSHOT_READER_PROTOTYPE_REPORT_2026-10-28.md)。
Hash總表ARTIFACT_SHA256.json不列自己；它證明檔案相符，不證明正式snapshot資格。

premature-unpause-signal是第5個run：同UID SIGKILL reader的負向邊界反例，無archive；最新live重驗檔reader-independent-verification-with-signal.json記錄30個新＋9個舊診斷容器全部停止，以及未抹除的Network baseline差異。
