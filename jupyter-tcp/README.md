# GPU_RENT_JUPYTER_TCP — 2026-10-28 完整程式交付

本目錄是 Windows 上實際開發副本的程式與經檢查的文字證據，與 repository 原有的 backend/、frontend/、agent/、workers/ 並存。**這兩套目錄尚未整合；repository 根目錄的 docker-compose 不會啟動這份新版程式。**

**目前不能部署為可供不同網路使用者出租／租借 GPU 的正式平台。** 本機 CPU 平台曾跑到 kernel 運算與到期停止，但最終 ZIP 缺檔，完整 E2E 為 FAIL；新租借資格仍 BLOCKED。獨立 reader 原型的合成案例成功，尚未整合到正式快照流程。

- 實際程式：[GPU_RENT_JUPYTER_TCP](GPU_RENT_JUPYTER_TCP/README_JUPYTER_CPU.md)；入口為該目錄的 manage.py。
- 最新原始報告：[CPU TCP 開發報告](CPU_TCP_DEVELOPMENT_REPORT_2026-10-28.md)。舊 PHASE 報告是歷史證據。
- 本次判讀、分階段驗收與可複製提示詞：[部署準備度評估](DEPLOYMENT_READINESS_2026-10-28.md)。
- 本次來源／排除紀錄：[IMPORT_AUDIT.json](IMPORT_AUDIT.json)。原程式 [SOURCE_SHA256.json](GPU_RENT_JUPYTER_TCP/SOURCE_SHA256.json) 的 189 個檔案全部逐位元相符，manifest 本身亦原樣保留。

來源位於使用者 Documents/Codex/2026-10-28/readme-jupyter-cpu-md-phase5-resumed/outputs，不是此 ChatGPT 專案的空白 sources/。該來源副本沒有 .git，因此本次提交是有雜湊可核對的來源匯入，並不聲稱保有原開發 Git 歷史。目標分支經使用者確認為既有的 william_big_dick；不是 william 或含空格的分支。

本次保留 539 個原始文字檔，涵蓋完整程式、migrations、templates、Dockerfile、鎖定依賴、測試、報告與已檢查的文字證據。排除 111 個 Python 快取、49 個測試 TAR/ZIP、1 份本機公開 CA 憑證及原始全交付 manifest，共 162 檔；未找到來源內的部署私鑰、真實帳密、資料庫或 venv。原始本機檔案全部保留。原型／證據目錄中的舊 hash 清單仍可能列出未發布的 TAR/ZIP，且部分舊文件指向未包含的本機憑證；這些清單與連結不代表產物已隨 Git 提交。沒有改寫原始清單掩蓋排除項。

.gitattributes 保留本目錄 bytes，以免換行自動轉換使來源與證據 hash 失效。不要直接對原 GPU_RENT 資料庫執行 migration／測試；依原指南使用全新的 marked 測試目錄。不要繞過 snapshot 資格或 TLS 驗證。歷史 Image 審查與資格需在新的部署環境重新驗證。
