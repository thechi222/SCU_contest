# reader續作狀態補充

後續獲准並完成共享PID namespace的獨立reader隔離原型；三項合成roundtrip與九項拒絕／停止通過，未整合正式collector／qualification。policy最後確認disabled，Desktop退出／恢復後A／B服務目前exited；原DB／容器／Volumes／Images保留，Network baseline有一項ID差異，詳見[最新報告](../../CPU_TCP_DEVELOPMENT_REPORT_2026-10-28.md)。下列入口PASS與運行狀態描述當時實測，不代表目前listener運行。

# 2026-10-28實作狀態更新

本次使用者已核准Windows本機CPU的獨立TCP入口，沿用原relay，沒有重寫Gateway。
只有ingress普通NAT並發布IPv4 loopback；Web與Rental保持internal＋isolated。
本輪已修正單向idle、精確Port／network ID、Image／來源審查綁定及嚴格TLS gate。
結構與HTTPS實測通過；真正平台E2E最後ZIP空白，故FAIL，policy現在disabled。
同UID helper隔離原型有SIGCONT timer反例，未整合，快照資格缺席使啟用BLOCKED。
詳細結果與操作以[本輪報告](../../CPU_TCP_DEVELOPMENT_REPORT_2026-10-28.md)為準。

以下保留10月27日歷史提案；其「待核准／尚未建立」只描述當時狀態。

---

# HTTP 入口修訂提案：隔離 Web＋獨立 TCP 入口

日期：2026-10-27（Asia/Taipei）。狀態：**待使用者核准的設計，尚未建立入口容器**。

## 已實測的問題

Docker Desktop4.97.0／Linux Engine29.9.2 已符合版本門檻。真 Web 能運行，但在 internal 網路上，即使 HostConfig 宣告127.0.0.1:8443，NetworkSettings.Ports仍是空陣列，主機連線被拒絕。isolated與internal NAT兩者皆實測如此。新增安全檢查會拒絕這種「宣告有port，實際沒發布」的部署。

自動核准審查拒絕將 **Django Web 本身** 的前端網路改為非internal，理由是會擴大 Web 對外連線能力，超出已核准隔離範圍。該變更沒有套用，Web仍internal，租借網路仍internal＋isolated。

## 建議採用的具體方案

```mermaid
flowchart LR
  B[本機瀏覽器／Host Agent] -->|127.0.0.1:8443；加密 TLS| I[新 TCP 入口容器]
  I -->|原封不動轉送 TLS| W[隔離 Django Web／代理]
  W -->|已授權 HTTP／WebSocket| N[CPU Jupyter 容器]
  W --> D[(新測試 DB／加密快照)]
```

入口只搬運加密位元組，不終止 TLS、不解析 HTTP、不取得平台／Jupyter token。TLS憑證私鑰仍只在 Web 的唯讀秘密Volume；Django仍負責登入、owner授權、一次性grant、Origin／XSRF與WebSocket撤銷。

| 項目 | 固定設計 |
|---|---|
| Web網路 | 只接一個新的internal＋isolated backend，以及各Rental的internal＋isolated網路；沒有Host Port |
| 入口網路 | 一個前端NAT網路與上述backend；前端只有入口容器，backend只允許入口與本部署Web |
| 發布 | 只有入口的8443/tcp發布到127.0.0.1；Jupyter完全不發布Host Port |
| 入口權限 | UID10001、唯讀root、drop ALL、no-new-privileges、固定seccomp、IP forwarding=0；0.25CPU／128MiB RAM／PID32 |
| 入口儲存 | **不掛任何Volume、金鑰、Docker socket或named pipe**；無資料庫或帳號檔 |
| 入口程式 | 固定Python asyncio TCP relay，固定轉送至登記Web私有IP:8443；不接受租借者選目標、URL或Docker參數 |
| 有界處理 | 每次最多64KiB、有backpressure、最多32連線、連線／idle期限；失敗關閉，不記錄payload |
| Image | 同一固定Python Trixie基底與已審查套件，新增relay來源後重建／掃描／固定新Image ID；不使用latest或任意Image |
| 入口失陷的風險 | 可阻斷／觀察TLS流量metadata，但沒有TLS解密金鑰、平台憑證、DB或Docker管理介面。仍需實測daemon TCP不可達；不是零風險 |

此方案增加一個小容器及前端網路，保留 Web 隔離邊界。入口有一般NAT網路，對外連線能力比internal容器大，因此在建立這項新資源前明確請使用者核准；不把它當作已經獲准的部署。

## 核准後的變更與驗收

1. 新增固定 relay 與 localhost真TCP／TLS轉送、上限／失敗測試；不將 token放進日誌或參數。
2. 部署工具建立全新namespace、前／後端網路、隔離Web與入口；記錄兩者完整Container ID、Image ID。原失敗容器與Volumes保留。
3. Executor重新驗證Web沒有Host Port／Docker權限；另驗證入口的Image／labels／完整ID、127綁定、沒有mount、固定目標與網路成員。不用取消現有安全檢查來適配。
4. 真TLS驗證：使用已補齊SKI／AKI／KeyUsage的測試憑證及指定CA，禁止verify=False；不自動安裝Windows CA信任。
5. 從Web／入口測試Docker管理endpoint不可達；從Notebook測試Internet／LAN／Host／其他租借被阻擋。
6. 完整HTTP＋Scheduler＋Agent＋Docker＋report＋owner代理Python執行、HTTP／binary WS、撤銷、到期停止確認與快照下載；失敗與未執行分開報告。

`GPU_ENABLE_DOCKER_REPORTS=False`、原db.sqlite3、FakeExecutor／smoke與所有既有Docker資料均保留。此提案不包含公開網際網路JupyterLab。
