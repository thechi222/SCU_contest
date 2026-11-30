# PowerShare — 校園 GPU 任務共享平台

> 東吳大學黑客松競賽參賽專案

校內的 GPU 在課餘時間大多閒置,學生要訓練模型、處理大量資料卻沒有設備。
PowerShare 把校方管理的系所 GPU 設備在開放時段內共享,管理單位可隨時收回,不開放個人出租。
使用者可上傳檔案交給平台代跑(功能一),或選好環境後由平台在閒置設備上自動備妥映像、模型與 GPU 自我測試,
再把連線資訊交給使用者進容器自行操作(功能二)。
平台同時記錄各機台的使用狀態與用量,於儀表板呈現目前可用的算力。

本文件為團隊開發手冊,定義開發規範、介面契約、分工範圍與驗收標準。
任一成員(或 AI coding assistant)依本文件即可確認自身工作內容、完成標準,以及卡關時的處理方式。

**核心原則:介面契約(§4)先行凍結,各模組再平行開發。每項工作均訂有驗收條件與降級方案,卡關時應改採降級方案繼續推進,不等待其他模組。**

> 本版整合 `codex/compute-relay-demo` 分支的任務型設計:GPU 容器(`workers/`)、機台 Agent(`agent/`)、
> 展示素材與驗收文件均自該分支移植,平台端改以 Django 重寫。原分支的實作狀態見 [驗收表](docs/acceptance.csv)。

* * *

## 模組與閱讀範圍

| 負責模組 | 初次閱讀順序 | 日常參照 |
|---|---|---|
| **全員(必讀)** | §0 → §1 → §2 → §3 | §8 風險表 |
| 後端 / API / AI 助理 | §4 全部 → §6.1 | §4 契約、§6.1 驗收表 |
| 機台 Agent / 容器 | §2 → §4.5 → §4.6 → §4.10 → §6.2 | [架構](docs/architecture.md)、[部署](docs/deployment.md) |
| 前端 / 儀表板 | §4.2 → §4.3 → §4.8 → §4.9 → §6.3 | §4.8 呼叫方式、§4.9 用量欄位、§6.3 驗收表 |
| 測試 / 整合 / 部署 | §3 → §4 → §7 | §3.4 對外測試部署、[驗收表](docs/acceptance.csv) |
| 使用者測試 | §1 → §3.3 → §6.5 | §6.5 驗收表、附錄 A |

## 目錄

- [§0 開發規範](#0-開發規範)
- [§1 專案總覽](#1-專案總覽)
- [§2 系統架構與技術棧](#2-系統架構與技術棧)
- [§3 共同前置工作(全員)](#3-共同前置工作全員)
- [§4 資料與 API 介面契約(Frozen)](#4-資料與-api-介面契約frozen)
- [§5 資源安全與隔離設計](#5-資源安全與隔離設計)
- [§6 分工任務與驗收](#6-分工任務與驗收)
- [§7 整合驗收(全員)](#7-整合驗收全員)
- [§8 風險與因應方案](#8-風險與因應方案)
- [§9 未來擴充方向](#9-未來擴充方向)
- [§10 參考案例](#10-參考案例)
- [附錄 A:週次執行矩陣](#附錄-a週次執行矩陣)
- [附錄 B:AI coding assistant 使用方式](#附錄-bai-coding-assistant-使用方式)

* * *

# §0 開發規範

**本章規範優先於文件其他章節。**

1. **§4 為凍結契約**。模型欄位、JSON 欄位名稱與型別、API 路徑與錯誤代碼不得私自更動。如需修改,應先於群組公告、經全員確認並更新本文件後,方可動工。
2. **各成員僅在所屬資料夾內作業**(§3.1)。一律開 feature branch,經 PR 且至少一人審閱後合併至 `main`;`main` 須由 repo 擁有者於 GitHub 設定分支保護。
3. **卡關逾預估時間 1.5 倍,應立即改採降級方案**(§6、§8 各項均已列出)。
4. **命名與格式**:程式碼識別字一律使用英文,註解可用中文。Python 進 repo 前執行 `black` 與 `ruff`;JavaScript 採 ES module。
5. **前端呼叫 API 一律透過 `frontend/static/js/api.js`**(§4.8),不得於各頁面自行呼叫 `fetch`。
6. **資料庫 migration 僅由後端負責人產生**,並與 `models.py` 的變更於同一個 PR 提交。
7. **帳號密碼與金鑰不得提交至 repo**,包含 `.env`、受測帳號密碼檔與節點 token。
8. **實測與模擬要分清楚**:自動化測試使用模擬節點,不能當作 GPU 或三機實測結果;數據一律登記於 [`docs/acceptance.csv`](docs/acceptance.csv)。
9. **每完成一項工作,自行對照 §6 驗收條件檢查**,通過後於群組回報。
10. **10/23 起功能凍結**(見附錄 A),僅修正缺陷與使用者測試發現的問題。

* * *

# §1 專案總覽

## 1.1 定位

校內閒置的 GPU 與需要運算的學生之間缺少媒合方式。PowerShare 以「任務」為單位共享算力:
使用者上傳檔案,平台把每個檔案派給目前閒置且通過自我測試的 GPU,完成後取回成果。
固定任務無法涵蓋的需求,另以「互動式租借」提供限時的容器操作環境(§4.10)。

設備一律由校方管理單位(資訊單位或系辦)登錄與管理,不開放個人出租。管理單位可設定每日開放時段,
並隨時在網站關閉分享或在機台本機停止,正在執行的工作自動回到佇列由其他設備接手。
上傳檔與成果於工作結束後保存 30 天,到期自動清除(§4.13)。

平台同時記錄各機台的使用狀態與用量,於儀表板呈現目前閒置的算力並可匯出留存(§4.9)。

## 1.2 任務目錄與兩種使用方式

**功能一:交給平台代跑。** 使用者上傳檔案,平台派給閒置設備執行預先定義好的流程,完成後取回成果,
過程中不必在線。任務類型、模型版本與成果檔名固定於 `backend/core/profiles.py` 的 `TASKS`,
使用者不能指定命令、映像、模型或任意參數。

**功能二:自行操作 GPU 環境。** 使用者選擇任務環境與時數,平台把它交給閒置設備,
由設備自動建置環境(拉映像、下載模型、CUDA 自我測試)後回報連線資訊,使用者進容器自行執行,
可自行調整參數與流程。環境內容固定於 `WORKSPACES`,流程見 §4.10。

| 任務類型 | 輸入 | 成果 | 模型 / 工具 | 狀態 |
|---|---|---|---|---|
| `asr` | 音訊 | 逐字稿 `transcript.txt`、字幕 `subtitles.srt` | `whisper-small-v1` | 已開放 |
| `upscale` | 圖片 | 2 倍放大 `upscaled.png` | `realesrgan-x2-v1` | 已開放 |
| `sum` | 整數文字檔 | `result.json`、`execution-summary.txt`、`metadata.json` | `cpu-sum-v1`(CPU) | 已開放 |
| `render` | `.blend` 場景檔 | `render.png`、`render-log.txt` | `blender-4.2-cycles-v1` | 規劃中 |
| `animate` | `.blend` 場景檔與影格範圍 | `frames.zip`、`preview.mp4` | `blender-4.2-frames-v1` | 規劃中 |
| `dataset` | CSV / Parquet 資料集 | `dataset.parquet`、`summary.json` | `datatools-v1` | 規劃中 |
| `train` | 資料集與 `train.yaml` | `model.safetensors`、`metrics.json` | `pytorch-2.7-train-v1` | 規劃中 |

`sum` 是以 CPU 執行的流程驗證任務(`TASKS` 的 `device` 為 `cpu`),讓沒有獨立顯卡的設備(Agent `--cpu` 模式)
也能驗證派工、執行、回報與容器清理;成果不代表 GPU 效能,也不計入 GPU 秒數。

**狀態的意義**:`available`(已開放)代表 `workers/` 已有對應容器,使用者可送出;
`planned`(規劃中)代表介面、成果檔名與資源需求已定義並公告於目錄,容器尚未建置,
送出時由 `BatchCreateSerializer.validate_kind` 擋下。新增任務的步驟見 §6.2。

功能二另提供**通用環境租借**:需要完全自訂的開發環境時,申請 PyTorch、資料科學或 Blender 等
通用映像的容器,用法與任務環境相同,只是映像不對應特定任務。差異見 §4.10。

| | 功能一:平台代跑(工作台) | 功能二:任務環境(工作台) | 功能二:通用環境(自由租借) |
|---|---|---|---|
| 使用者做什麼 | 上傳檔案 → 等成果 | 選環境 → 進容器自己跑 | 選映像 → 進容器自己跑 |
| 環境準備 | 平台自動建置 | 平台自動建置 | 平台自動建置 |
| 可調整的範圍 | 不可調整 | 環境內任意參數與流程 | 環境內任意 |
| 結束條件 | 工作完成 | 時數到期或自行結束 | 時數到期或自行結束 |

## 1.3 運作方式

1. **使用者註冊** — 校內師生以學號(教職員為員工編號)自行註冊,預設經管理者核可後開通;或由管理者批次建立帳號(§4.11)。
2. **管理單位接入設備** — 機台執行 `agent prepare` 下載模型並實跑 CUDA 自我測試(沒有獨立顯卡的設備以 `--cpu` 只準備 CPU 任務),通過後由管理員取得一次性配對碼登錄平台,並於管理台設定每日開放時段。
3. **功能一:交給平台代跑** — 上傳一批檔案,經管理者核准後每個檔案成為一件可獨立排隊、重試的工作,依公平順序派給閒置設備,也可指定其中一台(20 秒租約、5 秒心跳),完成後下載成果或整批 ZIP。
4. **功能二:建立工作環境** — 於工作台選擇任務環境與時數,平台交給閒置設備,由設備拉映像、下載模型並完成 CUDA 自我測試,進度即時回報到頁面上。
5. **使用者進容器執行** — 環境備妥後取得連線位址與權杖,以 JupyterLab 或終端機操作;時數自此起算。
6. **到期或自行結束** — 容器與其中的資料一併清除;管理單位收回設備時亦立即停止。
7. **檔案保存** — 代跑的上傳檔與成果於工作結束後保存 30 天,到期自動清除並寫入事件紀錄(§4.13)。
8. **用量留存** — 每次心跳依取樣間隔留存一筆機台狀態,並彙整為每日用量,於儀表板呈現與匯出。

## 1.4 範圍界定

**MVP 包含**

* 任務環境:語音辨識、影像放大(映像定義於 `workers/workspace-*.Dockerfile`,其餘環境先登記於目錄)
* 交給平台代跑的固定任務:語音轉逐字稿與字幕、圖片 2 倍放大
* 校方管理的設備:管理員以一次性配對碼登錄 GPU,於管理台管理分享開關、接受租借與每日開放時段
* 公平派工、租約、失敗重試上限、失聯不重跑與設備隔離
* 工作核准:一般使用者送出的工作經管理者核准才排隊
* 上傳限制、每人同時執行上限與每日額度
* 閒置算力儀表板:機台狀態取樣、每日用量彙整與 CSV 匯出(§4.9)
* 互動式租借:申請、排隊、時數控制與回收(§4.10,平台端)
* 以學號註冊與登入,預設須經管理者核可
* 上傳檔與成果的保存期限(預設 30 天)與自動清除(§4.13)(§4.11)
* AI 助理(以自然語言送出工作與說明佇列狀態)
* 使用者測試所需的個人帳號批次建立

**初步版本,尚未完成**

* 規劃中任務與環境(`render`、`animate`、`dataset`、`train`)的映像與模型固定作業
* 任務環境映像尚未於實機建置與實測(見 [驗收表](docs/acceptance.csv))
* 互動式租借的機台端:容器啟動與對外連線通道的方式待確認(§4.10)
* 租借容器的資料保存與清除機制

**規劃中,尚未實作**

* 依使用分鐘扣點的收費與線上繳費(以學號帳號預存點數;費率與繳費方式待校方確認)
* 斷點續跑:訓練存檔定時回傳平台,接手設備從最近的存檔續跑

**不包含**

* 校外人士使用、個人設備出租(設備一律由校方管理)
* 串接學校帳號系統驗證身分(目前學號與身分為自行申報,見 §5)
* 跨機合併顯示記憶體
* 使用者自行提供程式碼或映像給固定任務執行
* 可信硬體認證(詳見 §5)

> 「不包含」為刻意界定的範圍取捨,非技術限制;「初步版本」為已定義介面但尚未完成的項目;
> 「規劃中」為已決定方向、尚未開始實作的項目。

* * *

# §2 系統架構與技術棧

## 2.1 架構圖

```mermaid
flowchart LR
    subgraph Users["使用者(瀏覽器)"]
        S[學生]
        F[教職員]
        G[管理單位]
    end

    subgraph Platform["核心平台 (Python / Django)"]
        WEB[前端頁面<br/>Django Templates + JavaScript]
        API[REST API<br/>Django REST Framework]
        ADMIN[管理後台<br/>Django Admin]
        DB[(資料庫<br/>SQLite / PostgreSQL)]
        FILES[(檔案儲存<br/>輸入與成果)]
        SCHED[排程器<br/>租約逾時清理、用量彙整、檔案保存期限]
        AI[AI 助理<br/>LLM API]
    end

    subgraph Machines["校內 GPU 機台"]
        A1[Agent<br/>psutil / pynvml]
        C1[固定任務容器<br/>無網路・唯讀・限額]
        C2[租借容器<br/>限時・可互動]
        M1[GPU]
    end

    S --> WEB
    F --> WEB
    G --> WEB
    WEB -->|fetch| API
    API --> DB
    API --> FILES
    ADMIN --> DB
    SCHED --> DB
    API <--> AI
    A1 -->|心跳、領取任務與租借、上傳成果<br/>outbound HTTPS| API
    A1 --> C1
    A1 --> C2
    C1 --- M1
    C2 --- M1
```

## 2.2 一次任務的資料流

```
使用者上傳一批檔案
    ↓
POST /api/batches         ← 檢查檔案大小、數量與每日額度
    ↓
每個檔案建立一件 Job (status=review;管理員送出或關閉核准時為 queued)
    ↓
管理者於管理台核准整批 → status=queued(駁回 → rejected)
    ↓
Agent 每 5 秒心跳,設備開放時呼叫 POST /api/agent/claim
    ↓
平台在交易內鎖定節點,依公平順序取出工作,建立 Attempt 並給 20 秒租約
    ↓
Agent 下載輸入 → 啟動固定容器 → GPU 運算 → 上傳成果
    ↓
POST /api/agent/attempts/{id}/complete   ← 確認租約仍有效,否則拒絕
    ↓
Job 完成,使用者下載成果;Agent 回報失敗時重新排隊(最多三次);
租約逾時代表設備失聯,工作標為失敗、不自動重跑,設備隔離至管理者核對
```

互動式租借走同一條 Agent 通道,但改以 `rental_id` 續約:

```
使用者申請時數
    ↓
POST /api/rentals          ← 檢查同時只有一段租借、每日時數上限
    ↓
Rental (status=queued)
    ↓
開放租借的設備呼叫 POST /api/agent/rentals/claim  ← 該設備沒有進行中的工作才會派給它
    ↓
Agent 啟動容器並備妥連線通道 → POST /api/agent/rentals/{id}/ready(時數自此起算)
    ↓
使用者取得連線位址與權杖,自行操作;Agent 每 5 秒以 rental_id 續約
    ↓
時數到期、使用者結束或設備收回 → 容器停止 → POST /api/agent/rentals/{id}/ended
```

## 2.3 為什麼機台不需要開放連接埠

校園機台位於 NAT 與防火牆後方,不具公網 IP。本設計中**沒有任何連線是由平台連向機台**:
Agent 主動輪詢取得任務,成果也由 Agent 上傳。使用者只與平台互動,不直接連進機台,
因此不需要反向隧道或中繼伺服器,機台零 inbound port。

這是固定任務(§4.5)採任務型設計的主要理由:管理單位隨時可以收回設備(進行中的工作完成後釋放,急用時立即停止並由其他設備接手),
且全程不需要任何人連進機台。

互動式租借(§4.10)是唯一的例外:使用者必須真的連進容器,因此需要一條由**機台端主動建立**的對外通道。
平台仍然不會連向機台,但機台要自行開通道,這也是該功能的通道方案尚未定案的原因
(候選方案見 [架構文件](docs/architecture.md))。

## 2.4 技術棧

| 模組 | 技術 | 選用理由 |
|---|---|---|
| 後端框架 | **Django 5.2 LTS** | 內建 ORM、migration、認證與管理後台 |
| REST API | **Django REST Framework** | 以 serializer 定義 JSON;可瀏覽 API 便於手動測試 |
| 資料庫 | SQLite(本機開發)→ PostgreSQL(Docker Compose) | 以 `DATABASE_URL` 切換 |
| 檔案儲存 | 本機目錄(`DJANGO_DATA_DIR`) | 不經 `MEDIA_URL` 對外,一律由通過權限檢查的 view 提供 |
| 認證 | Django session(使用者)、Bearer token(節點) | 節點 token 只存雜湊,可撤銷 |
| 管理後台 | **Django Admin** | 帳號、設備、工作與事件的維護 |
| 前端 | HTML + CSS + JavaScript(ES modules) | 無須 Node.js 與建置工具 |
| 機台 Agent | `httpx`、`psutil`、`pynvml`(套件 `nvidia-ml-py`) | 自 `codex/compute-relay-demo` 分支移植 |
| 任務容器 | Docker + 固定映像(`workers/`) | 無網路、唯讀根檔案系統、限制 CPU/RAM/PID,GPU 整張指派 |
| 模型 | faster-whisper(CTranslate2)、Real-ESRGAN | 版本與權重雜湊固定,見 [THIRD_PARTY.md](THIRD_PARTY.md) |
| 排程 | **APScheduler**(`run_scheduler`,Compose 中為獨立服務) | 每秒清理逾期租約與失聯節點 |
| AI 助理 | Claude API / OpenAI API(function calling) | 無須自行訓練模型 |
| 部署 | Docker Compose + **gunicorn** + **WhiteNoise** | DEBUG 關閉時仍能提供靜態檔 |

* * *

# §3 共同前置工作(全員)

## 3.1 專案結構與檔案歸屬

```
SCU_contest/
├── README.md
├── THIRD_PARTY.md                第三方模型與套件來源
├── .env.example
├── docker-compose.yml            [測試/整合] db、migrate、web、scheduler
├── pytest.ini                    [測試/整合]
├── backend/                      [後端] Django 專案
│   ├── manage.py
│   ├── requirements.txt
│   ├── Dockerfile
│   ├── config/                   settings.py、settings_test.py、根路由 urls.py
│   └── core/
│       ├── models.py             凍結契約 §4.1
│       ├── serializers.py        凍結契約 §4.2
│       ├── urls.py               凍結契約 §4.3
│       ├── profiles.py           任務目錄與租借環境 §4.1
│       ├── services.py           派工協定 §4.5
│       ├── usage.py              用量取樣與彙整 §4.9
│       ├── rentals.py            互動式租借流程 §4.10
│       ├── scheduling.py         租約逾時清理、用量彙整
│       ├── authentication.py     節點 token 驗證
│       ├── exceptions.py         錯誤格式 §4.4
│       ├── validators.py         學號、姓名與密碼規則 §4.11
│       ├── throttles.py          登入次數限制
│       ├── views/                auth、state、batches、jobs、nodes、usage、rentals、manage、agent、ai
│       ├── ai_assistant.py       AI 助理 §4.7
│       ├── seed_data.py          示範帳號與展示素材對照 §4.6
│       ├── admin.py              Django Admin 設定
│       ├── management/commands/  seed、import_users、run_scheduler、aggregate_usage、grant_admin
│       └── migrations/
├── agent/                        [Agent] 機台端程式(移植自 codex 分支)
│   ├── main.py                   CLI:doctor / prepare / pair / run / enable / stop / status
│   ├── hardware.py               NVML 讀值與 Docker 版本
│   ├── prepare.py                下載模型、建置映像、CUDA 自我測試
│   ├── runtime.py                容器啟動、隔離參數與 watchdog
│   ├── profiles.py               與後端一致的任務類型
│   └── requirements.txt
├── workers/                      [Agent] 任務容器與互動式環境
│   ├── worker.py                 代跑流程的執行程式
│   ├── asr.Dockerfile            代跑用
│   ├── upscale.Dockerfile        代跑用
│   ├── workspace-asr.Dockerfile      互動式環境(JupyterLab)
│   ├── workspace-upscale.Dockerfile  互動式環境(JupyterLab)
│   ├── notebooks/                環境內的快速開始範例
│   └── models.json               模型版本與權重來源
├── frontend/                     [前端] 由 Django 直接提供
│   ├── templates/                base、home、register、login、workbench、nodes、dashboard、rentals、manage、assistant、display
│   └── static/                   css/style.css、js/(api、auth、register、login、workbench、nodes、dashboard、rentals、manage、display、assistant)
├── scripts/                      [測試/整合] benchmark、憑證與素材產生
├── demo-assets/                  展示素材(離線合成語音與團隊產生的校準圖片)
├── docs/                         架構、部署、驗收表、實測紀錄、展示腳本
└── tests/                        [測試/整合] 契約、派工、Agent、使用者流程、指令
```

**頁面路由**

| 路徑 | 內容 | 是否需登入 |
|---|---|---|
| `/` | 服務說明:服務內容、任務目錄、限制、申請與設備接入流程、使用規範 | 公開 |
| `/register/` | 註冊帳號(學號、姓名、身分、密碼;可填管理邀請碼) | 公開 |
| `/login/` | 登入(學號 + 密碼) | 公開 |
| `/workbench/` | 工作台:功能一上傳檔案交給平台代跑,功能二建立任務環境並進容器操作 | 需登入 |
| `/rentals/` | 自由租借:申請通用開發環境、查看連線資訊與完整紀錄(§4.10) | 需登入 |
| `/dashboard/` | 閒置算力儀表板:各機台狀態、使用率曲線、每日用量與 CSV 匯出(§4.9) | 需登入 |
| `/nodes/` | 校內設備:所有人可查看設備狀態;管理員可取得配對碼、開關分享與租借 | 需登入(管理功能限管理員) |
| `/manage/` | 管理台:帳號審核、配額調整、設備管理(分享、租借、開放時段、撤銷)與全平台使用情形(§4.12) | 管理員 |
| `/assistant/` | AI 助理對話框 | 需登入 |
| `/display/` | 大螢幕:設備即時狀態與佇列統計 | 需登入 |
| `/admin/` | Django Admin | 管理者 |

## 3.2 環境需求

* Python 3.11–3.12、Git、現代瀏覽器(前端無須 Node.js)
* 中央服務:Docker Desktop(整合負責人必裝)
* GPU 機台:NVIDIA 驅動、Docker(Windows 用 Docker Desktop 的 WSL2 Linux 容器;Linux 用 NVIDIA Container Toolkit)
* gunicorn 僅在 Docker(Linux)中使用,本機開發一律 `runserver`

## 3.3 啟動方式

```bash
git clone https://github.com/thechi222/SCU_contest.git
cd SCU_contest
cp .env.example .env                  # 本機開發保留 DJANGO_DEBUG=1

cd backend
python -m venv .venv
source .venv/bin/activate             # Windows:.venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
python manage.py seed                 # 建立示範帳號,密碼只顯示於終端機
python manage.py createsuperuser
python manage.py runserver
```

```bash
# 排程器(另開終端機):清理逾期租約與租借、每 5 分鐘彙整用量、每小時清除逾期檔案
cd backend && python manage.py run_scheduler

# 手動重算用量彙整(排程器未執行時使用)
cd backend && python manage.py aggregate_usage --days 7 --prune

# 手動清除超過保存期限的上傳檔與成果(排程器未執行時使用,§4.13)
cd backend && python manage.py purge_files

# 測試(於 repo 根目錄)
pip install -r tests/requirements.txt
pytest
```

機台端的 `prepare`、`pair`、`run` 步驟見 [部署說明](docs/deployment.md)。

**建立受測者帳號**

```bash
# accounts.csv 欄位:student_id,name,role[,email](role 為 student 或 staff)
python manage.py import_users accounts.csv --output ~/powershare-credentials.csv
```

密碼隨機產生,只寫入 `--output` 指定的檔案(檔案已存在時拒絕執行),請存放於 repo 以外的位置。
使用者也可於 `/register/` 自行註冊;不希望開放時設定 `REGISTRATION_OPEN=0`(§4.11)。

**指派管理員**

```bash
# 於 .env 設定 ADMIN_INVITE_CODE 後,團隊成員註冊時填入該碼即為管理員
# 或由既有管理員直接指派(可一次多個,--revoke 為移除)
cd backend && python manage.py grant_admin 13173207 13173208
```

啟動後:前端 http://localhost:8000/ ,管理後台 http://localhost:8000/admin/ 。

## 3.4 對外測試部署

以 HTTPS tunnel 對外服務(例如使用者測試期間)時:

1. `DJANGO_DEBUG=0`,並設定長度至少 50 字元的 `DJANGO_SECRET_KEY`;不符合時服務拒絕啟動。
2. `DJANGO_ALLOWED_HOSTS` 加入 tunnel 網域與機台 Agent 連線用的區網 IP。
3. `DJANGO_CSRF_TRUSTED_ORIGINS` 設為 tunnel 的 HTTPS 網址。未設定時,登入後的所有寫入請求都會回 403;設定後 cookie 僅走 HTTPS。
4. 使用固定網域的 tunnel;臨時網域每次重啟都會變更。
5. `/admin/` 以 tunnel 的存取控制限制或僅於本機使用,管理者帳號使用長隨機密碼。
6. 停用示範帳號(Django Admin 取消 `is_active`),受測者使用個人帳號。
   視情況設定 `REGISTRATION_OPEN=0`(只用配發帳號)或 `REGISTRATION_REQUIRE_APPROVAL=1`(註冊後須核可)。
7. 對外開放前,以受測帳號實際完成一次「登入 → 上傳 → 取得成果」。

區域網路的憑證與三台機台的部署見 [部署說明](docs/deployment.md)。

* * *

# §4 資料與 API 介面契約(Frozen)

> **本章為全專案唯一不得私自變更的章節。** 如需修改,應先於群組公告並經全員確認後,方可動工。

## 4.1 資料模型

```python
# ---- backend/core/profiles.py ----
"""任務目錄與互動式租借的工作環境。Agent 的自我測試結果須與本檔一致。

`status` 欄位:
  * `available` — 已有對應的 worker 容器,使用者可送出。
  * `planned`   — 介面、成果檔名與資源需求已定義,worker 容器尚未完成,暫不開放送出。

新增任務類型的步驟見 README §6.2:先在此登記,再補上 `workers/` 的容器與模型版本,
最後把 `status` 改為 `available`。任務鍵長度不得超過 10 個字元(見 §4.1 `Job.kind`)。

`device` 欄位標示執行裝置,省略時為 `gpu`。`cpu` 任務不使用 GPU,機台以 CPU 自我測試
(`cpu_verified`)取代 CUDA 自我測試,用於在沒有獨立顯卡的設備上驗證派工流程。
"""

TASKS = {
    "asr": {
        "label": "語音轉逐字稿與字幕",
        "profile": "whisper-small-v1",
        "status": "available",
        "inputs": "音訊檔(wav / mp3 / m4a)",
        "artifacts": ["transcript.txt", "subtitles.srt"],
        "min_vram_mb": 4096,
        "note": "逐字稿保留模型輸出的用字,建議自行校對後再使用。",
    },
    "upscale": {
        "label": "圖片 2 倍放大",
        "profile": "realesrgan-x2-v1",
        "status": "available",
        "inputs": "圖片檔(png / jpg),原圖不超過 2048×2048",
        "artifacts": ["upscaled.png"],
        "min_vram_mb": 4096,
        "note": "固定 2 倍放大,不提供其他倍率或臉部修復參數。",
    },
    "sum": {
        "label": "整數加總(CPU 流程驗證)",
        "profile": "cpu-sum-v1",
        "status": "available",
        "device": "cpu",
        "inputs": "文字檔,內容為整數,以換行、空白或逗號分隔(例如 0 至 1023)",
        "artifacts": ["result.json", "execution-summary.txt", "metadata.json"],
        "min_vram_mb": 0,
        "note": "以 CPU 執行,不使用 GPU;計算上傳整數的總和,用於驗證派工、執行、回報與容器清理。",
    },
    "render": {
        "label": "3D 靜態算圖",
        "profile": "blender-4.2-cycles-v1",
        "status": "planned",
        "inputs": "Blender 場景檔(.blend,含已打包的貼圖)",
        "artifacts": ["render.png", "render-log.txt"],
        "min_vram_mb": 8192,
        "note": "以固定的 Blender 版本與 Cycles GPU 算圖,輸出單張影像。",
    },
    "animate": {
        "label": "動畫影格算圖",
        "profile": "blender-4.2-frames-v1",
        "status": "planned",
        "inputs": "Blender 場景檔(.blend)與影格範圍設定",
        "artifacts": ["frames.zip", "preview.mp4", "render-log.txt"],
        "min_vram_mb": 8192,
        "note": "逐格算圖後合成預覽影片;影格數上限由平台設定。",
    },
    "dataset": {
        "label": "資料集批次處理",
        "profile": "datatools-v1",
        "status": "planned",
        "inputs": "資料集壓縮檔(csv / parquet)",
        "artifacts": ["dataset.parquet", "summary.json", "run-log.txt"],
        "min_vram_mb": 4096,
        "note": "以固定的清理、特徵與統計流程處理,不接受自訂程式碼。",
    },
    "train": {
        "label": "模型訓練",
        "profile": "pytorch-2.7-train-v1",
        "status": "planned",
        "inputs": "資料集與固定格式的設定檔(train.yaml)",
        "artifacts": ["model.safetensors", "metrics.json", "train-log.txt"],
        "min_vram_mb": 10240,
        "note": "僅提供平台預先定義的模型骨架與可填寫的超參數欄位。",
    },
}

PROFILES = {kind: task["profile"] for kind, task in TASKS.items()}
ARTIFACT_NAMES = {kind: task["artifacts"] for kind, task in TASKS.items()}
AVAILABLE_KINDS = [kind for kind, task in TASKS.items() if task["status"] == "available"]
CPU_KINDS = [kind for kind, task in TASKS.items() if task.get("device", "gpu") == "cpu"]


def capability_verified(kind: str, capability: dict) -> bool:
    """機台回報的能力是否已通過自我測試:GPU 任務看 cuda_verified,CPU 任務看 cpu_verified。"""
    capability = capability or {}
    return bool(capability.get("cpu_verified") if kind in CPU_KINDS else capability.get("cuda_verified"))


WORKSPACES = {
    # 任務環境:與 TASKS 的任務類型一一對應,映像內已備妥該任務的工具與模型,
    # 使用者進去之後自行執行,不必自己安裝環境(README §4.10)。
    "asr": {
        "label": "語音辨識環境",
        "image": "powershare/workspace-asr:whisper-small-v1",
        "status": "available",
        "entry": "jupyter",
        "min_vram_mb": 4096,
        "kind": "asr",
        "includes": ["faster-whisper", "whisper-small 權重", "ffmpeg"],
        "note": "已放好 whisper-small 權重與 ffmpeg,可直接轉檔與調整辨識參數。",
    },
    "upscale": {
        "label": "影像放大環境",
        "image": "powershare/workspace-upscale:realesrgan-x2-v1",
        "status": "available",
        "entry": "jupyter",
        "min_vram_mb": 4096,
        "kind": "upscale",
        "includes": ["Real-ESRGAN", "RealESRGAN_x2plus 權重", "Pillow"],
        "note": "已放好 Real-ESRGAN 權重,可自行選倍率與批次處理方式。",
    },
    "render": {
        "label": "3D 算圖環境",
        "image": "powershare/workspace-blender:4.2",
        "status": "planned",
        "entry": "shell",
        "min_vram_mb": 8192,
        "kind": "render",
        "includes": ["Blender 4.2", "Cycles GPU"],
        "note": "Blender 命令列環境,可自行指定場景、取樣數與輸出格式。",
    },
    "animate": {
        "label": "動畫算圖環境",
        "image": "powershare/workspace-blender:4.2",
        "status": "planned",
        "entry": "shell",
        "min_vram_mb": 8192,
        "kind": "animate",
        "includes": ["Blender 4.2", "Cycles GPU", "ffmpeg"],
        "note": "與 3D 算圖同一個映像,另附影片合成工具。",
    },
    "dataset": {
        "label": "資料集處理環境",
        "image": "powershare/workspace-datasci:1.0",
        "status": "planned",
        "entry": "jupyter",
        "min_vram_mb": 4096,
        "kind": "dataset",
        "includes": ["pandas", "polars", "scikit-learn", "RAPIDS"],
        "note": "以 JupyterLab 進入,可自行撰寫清理與特徵流程。",
    },
    "train": {
        "label": "模型訓練環境",
        "image": "powershare/workspace-pytorch:2.7-cu128",
        "status": "planned",
        "entry": "jupyter",
        "min_vram_mb": 10240,
        "kind": "train",
        "includes": ["PyTorch 2.7", "CUDA 12.8", "transformers", "datasets"],
        "note": "以 JupyterLab 進入,可自行撰寫訓練腳本與超參數。",
    },
    # 通用環境:不對應特定任務,適合自行開發
    "pytorch": {
        "label": "PyTorch 通用環境",
        "image": "powershare/workspace-pytorch:2.7-cu128",
        "status": "planned",
        "entry": "jupyter",
        "min_vram_mb": 8192,
        "kind": None,
        "includes": ["PyTorch 2.7", "CUDA 12.8"],
        "note": "PyTorch 2.7、CUDA 12.8 與常用套件,以 JupyterLab 進入。",
    },
    "datasci": {
        "label": "資料科學通用環境",
        "image": "powershare/workspace-datasci:1.0",
        "status": "planned",
        "entry": "jupyter",
        "min_vram_mb": 4096,
        "kind": None,
        "includes": ["pandas", "scikit-learn", "RAPIDS"],
        "note": "pandas、scikit-learn、RAPIDS,以 JupyterLab 進入。",
    },
    "blender": {
        "label": "Blender 通用環境",
        "image": "powershare/workspace-blender:4.2",
        "status": "planned",
        "entry": "shell",
        "min_vram_mb": 8192,
        "kind": None,
        "includes": ["Blender 4.2"],
        "note": "Blender 4.2 命令列環境,以終端機進入。",
    },
}

AVAILABLE_WORKSPACES = [key for key, item in WORKSPACES.items() if item["status"] == "available"]


def task_catalog() -> list[dict]:
    """供 API 與前端顯示的任務目錄;規劃中的任務一併列出,由 status 標示能否送出。"""
    return [{"kind": kind, **task} for kind, task in TASKS.items()]


def workspace_catalog() -> list[dict]:
    """工作環境目錄。對應任務類型者帶 kind,通用環境的 kind 為 None。"""
    return [{"key": key, **workspace} for key, workspace in WORKSPACES.items()]
```

```python
# ---- backend/core/models.py(後端負責人維護,全員唯讀參照)----
import re
import uuid

from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.core.validators import RegexValidator
from django.db import models

from core.profiles import PROFILES
from core.validators import validate_person_name

STUDENT_ID_PATTERN = r"^[A-Za-z0-9]{4,20}$"
validate_student_id = RegexValidator(STUDENT_ID_PATTERN, "學號應為 4–20 碼英數字")


def normalize_student_id(value: str) -> str:
    """去除空白與分隔符號並轉大寫,避免同一組學號因輸入格式不同重複註冊。"""
    return re.sub(r"[\s-]", "", str(value or "")).upper()


class UserManager(BaseUserManager):
    """以學號為帳號識別。AbstractUser 的 username 一律填入相同的學號。"""

    use_in_migrations = True

    def _create(self, student_id, password, **extra):
        student_id = normalize_student_id(student_id)
        if not student_id:
            raise ValueError("學號不得為空")
        email = self.normalize_email(extra.pop("email", "") or "")
        user = self.model(student_id=student_id, username=student_id, email=email, **extra)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, student_id, password=None, **extra):
        extra.setdefault("is_staff", False)
        extra.setdefault("is_superuser", False)
        return self._create(student_id, password, **extra)

    def create_superuser(self, student_id, password=None, **extra):
        extra.update(is_staff=True, is_superuser=True)
        extra.setdefault("role", "staff")
        extra.setdefault("name", normalize_student_id(student_id))
        return self._create(student_id, password, **extra)


def job_input_path(instance, filename):
    return f"inputs/{instance.id}/source"


def artifact_path(instance, filename):
    return f"artifacts/{instance.job_id}/{instance.id}/{filename}"


class User(AbstractUser):
    class Role(models.TextChoices):
        STUDENT = "student", "學生"
        STAFF = "staff", "教職員"

    student_id = models.CharField(                                 # 學號;教職員為員工編號
        max_length=20, unique=True, validators=[validate_student_id],
    )
    email = models.EmailField(blank=True, default="")              # 選填的聯絡信箱,不用於登入
    name = models.CharField(max_length=100, validators=[validate_person_name])   # 中文或英文
    role = models.CharField(max_length=10, choices=Role.choices)   # 無預設值,建立帳號時須指定
    max_running = models.PositiveSmallIntegerField(default=2)      # 同時執行中的工作上限
    daily_limit = models.PositiveIntegerField(default=100)         # 每日提交檔案數上限
    last_dispatch = models.BigIntegerField(default=0)              # 公平派工用的序號,越小越優先

    objects = UserManager()

    USERNAME_FIELD = "student_id"
    REQUIRED_FIELDS = ["name", "role"]

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(role__in=["student", "staff"]), name="user_role_valid"),
            # 信箱為選填,只有填了才要求不重複
            models.UniqueConstraint(
                fields=["email"], condition=~models.Q(email=""), name="unique_email_when_set",
            ),
        ]


class Node(models.Model):
    """一張參與共享的 GPU。由 Agent 以一次性配對碼登錄。"""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(User, on_delete=models.PROTECT, related_name="nodes")
    name = models.CharField(max_length=60)
    token_hash = models.CharField(max_length=64, unique=True, editable=False)   # 節點 token 的 SHA-256
    gpu_uuid = models.CharField(max_length=100, unique=True)
    gpu_name = models.CharField(max_length=120)
    memory_mb = models.PositiveIntegerField()
    capabilities = models.JSONField(default=dict)   # {kind: {profile, cuda_verified, peak_vram_mb}}
    environment = models.JSONField(default=dict)    # 驅動、作業系統、容器 image ID 等佐證
    telemetry = models.JSONField(default=dict)      # 最近一次心跳的 GPU 監控數值
    sharing = models.BooleanField(default=False)        # 平台端開關,由管理單位於網站切換
    local_enabled = models.BooleanField(default=False)  # 機台端開關,由 Agent 的 ENABLED 檔回報
    allow_rental = models.BooleanField(default=False)   # 管理單位另行開啟才接受互動式租借
    revoked = models.BooleanField(default=False)        # 撤銷後 token 失效
    # 執行中失聯時無法確認容器是否已停止與清除,設備先隔離,由管理者核對後解除(§4.5)
    quarantined = models.BooleanField(default=False)
    quarantine_reason = models.CharField(max_length=200, blank=True)
    schedule_start = models.CharField(max_length=5, null=True, blank=True)   # "HH:MM",空值代表不限時段
    schedule_end = models.CharField(max_length=5, null=True, blank=True)
    utc_offset_minutes = models.SmallIntegerField(default=480)
    last_seen = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class PairingCode(models.Model):
    """一次性配對碼,只存雜湊,預設 10 分鐘內有效。"""

    code_hash = models.CharField(max_length=64, primary_key=True)
    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name="pairing_codes")
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)


class Batch(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.PROTECT, related_name="batches")
    name = models.CharField(max_length=100)
    kind = models.CharField(max_length=10, choices=[(k, k) for k in PROFILES])
    archived = models.BooleanField(default=False)
    # 使用者指定的設備;空值代表由平台分配。指定的設備撤銷後,改由其他設備接手
    node = models.ForeignKey(Node, on_delete=models.SET_NULL, null=True, blank=True, related_name="targeted_batches")
    approved_at = models.DateTimeField(null=True, blank=True)    # 管理者核准時間;免核准時於送出時填入
    review_note = models.CharField(max_length=200, blank=True)   # 管理者核准或駁回時的說明
    created_at = models.DateTimeField(auto_now_add=True)


class Job(models.Model):
    class Status(models.TextChoices):
        REVIEW = "review", "待核准"
        QUEUED = "queued", "排隊中"
        LOADING = "loading", "準備中"
        RUNNING = "running", "執行中"
        RETRYING = "retrying", "重新排隊"
        COMPLETED = "completed", "已完成"
        FAILED = "failed", "失敗"
        CANCELLED = "cancelled", "已取消"
        REJECTED = "rejected", "未核准"

    ACTIVE = ("loading", "running")
    PENDING = ("queued", "retrying")
    FINISHED = ("completed", "failed", "cancelled", "rejected")

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    batch = models.ForeignKey(Batch, on_delete=models.CASCADE, related_name="jobs")
    user = models.ForeignKey(User, on_delete=models.PROTECT, related_name="jobs")
    kind = models.CharField(max_length=10, choices=[(k, k) for k in PROFILES])
    profile = models.CharField(max_length=40)          # 送出時固定的模型版本
    filename = models.CharField(max_length=255)        # 使用者原始檔名,僅供顯示
    input_file = models.FileField(upload_to=job_input_path, max_length=255)
    input_bytes = models.PositiveBigIntegerField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.QUEUED)
    attempt_count = models.PositiveSmallIntegerField(default=0)
    stage = models.CharField(max_length=20, default="等待可用設備")
    progress = models.FloatField(null=True, blank=True)
    error = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["status", "created_at"]),
            models.Index(fields=["user", "-created_at"]),
        ]


class Attempt(models.Model):
    """一次派工。完成、執行失敗、使用者取消或租約逾時後結束。"""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    job = models.ForeignKey(Job, on_delete=models.CASCADE, related_name="attempts")
    node = models.ForeignKey(Node, on_delete=models.PROTECT, related_name="attempts")
    started_at = models.DateTimeField(auto_now_add=True)
    lease_until = models.DateTimeField()
    ended_at = models.DateTimeField(null=True, blank=True)
    outcome = models.CharField(max_length=20, blank=True)   # succeeded / failed / expired / cancelled
    error = models.TextField(blank=True)
    gpu_verified = models.BooleanField(default=False)
    metrics = models.JSONField(default=dict)                # worker 回報的 gpu_seconds、engine 等

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["node"], condition=models.Q(ended_at__isnull=True), name="one_active_attempt_per_node",
            ),
            models.UniqueConstraint(
                fields=["job"], condition=models.Q(ended_at__isnull=True), name="one_active_attempt_per_job",
            ),
        ]
        indexes = [models.Index(fields=["ended_at", "lease_until"])]


class Artifact(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    job = models.ForeignKey(Job, on_delete=models.CASCADE, related_name="artifacts")
    name = models.CharField(max_length=100)
    file = models.FileField(upload_to=artifact_path, max_length=255)
    media_type = models.CharField(max_length=100)
    size = models.PositiveBigIntegerField()


class Rental(models.Model):
    """互動式租借:使用者在限定時間內取得一個固定映像的 GPU 容器,自行操作。

    與 Job 共用同一批節點,但一台節點同時只會有一件工作或一段租借(見 §4.5)。
    """

    class Status(models.TextChoices):
        QUEUED = "queued", "排隊中"
        STARTING = "starting", "啟動中"
        ACTIVE = "active", "使用中"
        ENDING = "ending", "結束中"
        ENDED = "ended", "已結束"
        EXPIRED = "expired", "已到期"
        FAILED = "failed", "啟動失敗"
        CANCELLED = "cancelled", "已取消"

    OPEN = ("queued", "starting", "active", "ending")   # 仍佔用佇列或節點
    ON_NODE = ("starting", "active", "ending")          # 已指派節點

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.PROTECT, related_name="rentals")
    node = models.ForeignKey(Node, on_delete=models.PROTECT, null=True, blank=True, related_name="rentals")
    workspace = models.CharField(max_length=20)         # WORKSPACES 的鍵
    image = models.CharField(max_length=120)            # 申請時固定的映像版本
    minutes = models.PositiveSmallIntegerField()        # 申請時數(分鐘)
    purpose = models.CharField(max_length=200, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.QUEUED)
    stage = models.CharField(max_length=20, default="等待可用設備")   # 建置與啟動進度
    progress = models.FloatField(null=True, blank=True)
    prepared = models.BooleanField(default=False)                # 領取時該環境是否已在機台備妥
    connect_url = models.CharField(max_length=300, blank=True)   # Agent 回報的連線位址
    connect_token = models.CharField(max_length=120, blank=True)  # 只給租借者,結束時清除
    connection = models.JSONField(default=dict)         # 通道型態與其他連線資訊
    lease_until = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    end_reason = models.CharField(max_length=200, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["node"],
                condition=models.Q(status__in=["starting", "active", "ending"]),
                name="one_open_rental_per_node",
            ),
        ]
        indexes = [
            models.Index(fields=["status", "created_at"]),
            models.Index(fields=["user", "-created_at"]),
        ]


class UsageSample(models.Model):
    """節點狀態取樣。心跳時每 settings.USAGE_SAMPLE_SECONDS 最多寫入一筆,供儀表板繪圖與匯出。"""

    class State(models.TextChoices):
        BUSY = "busy", "執行工作"
        RENTED = "rented", "租借中"
        IDLE = "idle", "閒置可用"
        PAUSED = "paused", "未開放"
        OFFLINE = "offline", "離線"

    id = models.BigAutoField(primary_key=True)
    node = models.ForeignKey(Node, on_delete=models.CASCADE, related_name="usage_samples")
    captured_at = models.DateTimeField()
    state = models.CharField(max_length=10, choices=State.choices)
    gpu_utilization = models.FloatField(null=True, blank=True)        # 0–100
    memory_used_mb = models.PositiveIntegerField(null=True, blank=True)
    temperature_c = models.FloatField(null=True, blank=True)
    power_w = models.FloatField(null=True, blank=True)
    interval_seconds = models.FloatField(default=0)   # 距離上一筆取樣的秒數
    busy_seconds = models.FloatField(default=0)       # 區間內視為有工作的秒數

    class Meta:
        indexes = [
            models.Index(fields=["node", "-captured_at"]),
            models.Index(fields=["-captured_at"]),
        ]


class NodeDailyUsage(models.Model):
    """每日用量彙整。取樣資料會定期清除,長期統計以本表保存。"""

    id = models.BigAutoField(primary_key=True)
    node = models.ForeignKey(Node, on_delete=models.CASCADE, related_name="daily_usage")
    day = models.DateField()
    busy_seconds = models.FloatField(default=0)
    rented_seconds = models.FloatField(default=0)
    idle_seconds = models.FloatField(default=0)
    offline_seconds = models.FloatField(default=0)
    gpu_seconds = models.FloatField(default=0)        # worker 回報的實際 GPU 執行秒數
    jobs_completed = models.PositiveIntegerField(default=0)
    samples = models.PositiveIntegerField(default=0)
    avg_utilization = models.FloatField(null=True, blank=True)
    peak_utilization = models.FloatField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["node", "day"], name="one_usage_row_per_node_day"),
        ]
        indexes = [models.Index(fields=["-day"])]


class Event(models.Model):
    """稽核紀錄。使用者只看得到與自己的工作或設備相關的事件。"""

    id = models.BigAutoField(primary_key=True)
    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="events")
    node = models.ForeignKey(Node, on_delete=models.SET_NULL, null=True, blank=True, related_name="events")
    job = models.ForeignKey(Job, on_delete=models.SET_NULL, null=True, blank=True, related_name="events")
    kind = models.CharField(max_length=40)
    message = models.CharField(max_length=300)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["user", "-id"])]
```

**狀態定義**

| 模型 | 狀態 | 意義 |
|---|---|---|
| Job | `review` | 等待管理者核准(`JOB_REQUIRE_APPROVAL`,管理員送出者免核准) |
| Job | `queued` → `loading` → `running` → `completed` | 排隊 → 下載輸入與載入模型 → GPU 運算 → 完成 |
| Job | `retrying` | Agent 回報執行失敗(容器已移除),等待其他設備接手 |
| Job | `failed` | 已達重試上限(`MAX_JOB_ATTEMPTS`,預設 3),或執行中設備失聯、狀態不明而不自動重跑;可手動重送 |
| Job | `cancelled` | 使用者取消,不自動重試,可手動重送 |
| Job | `rejected` | 管理者未核准,`error` 帶駁回理由,不可重送 |
| Batch | `approved_at` | 管理者核准時間;免核准時為送出時間,待核准時為 `null` |
| Batch | `node` | 使用者指定的設備;`null` 代表由平台分配 |
| Attempt | `outcome` = `succeeded` / `failed` / `expired` / `cancelled` | 成功 / 執行失敗(含機台立即停止) / 租約逾時(設備失聯) / 使用者取消 |
| User | `student_id` | 登入識別;教職員為員工編號,正規化為大寫英數字 |
| User | `is_active` | 停用或尚未核可的帳號無法登入 |
| Node | `sharing` | 管理單位於網站開啟分享 |
| Node | `local_enabled` | 機台端 `agent enable`(心跳回報) |
| Node | `allow_rental` | 管理單位另行開啟互動式租借(§4.10) |
| Node | `revoked` | 已撤銷,token 失效 |
| Node | `quarantined` | 執行中失聯而隔離,不派工也不租借,由管理者核對後解除;原因記於 `quarantine_reason` |
| Rental | `queued` → `starting` → `active` → `ending` → `ended` | 排隊 → 設備啟動容器 → 使用中 → 停止中 → 已結束 |
| Rental | `expired` / `failed` / `cancelled` | 時數到期 / 啟動失敗或設備失聯 / 使用者取消 |
| UsageSample | `state` = `busy` / `rented` / `idle` / `paused` / `offline` | 執行工作 / 租借中 / 閒置可用 / 未開放 / 離線 |

節點要同時 `sharing`、`local_enabled`、未 `revoked`、未 `quarantined` 且在開放時段內才會取得新工作;
這些條件只決定是否派新工作,進行中的工作照常完成(§4.5)。
使用者指定設備的批次(`Batch.node`)只派給該設備;指定的設備撤銷後改由其他設備接手。
要再加上 `allow_rental` 才會取得互動式租借。一台節點同時只會有一件工作或一段租借。

## 4.2 API 資料格式

欄位由 `backend/core/serializers.py` 定義。主要回傳格式:

```json
// GET /api/state
{
  "user": {"id": 1, "student_id": "11172001", "email": "", "name": "示範學生", "role": "student",
           "max_running": 2, "daily_limit": 100, "is_admin": false},
  "nodes": [{"id": "…", "name": "實驗室 RTX 3090", "owner_name": "王老師", "is_mine": false,
             "gpu_name": "NVIDIA RTX 3090", "memory_mb": 24576, "kinds": ["asr", "upscale"],
             "sharing": true, "local_enabled": true, "revoked": false,
             "quarantined": false, "quarantine_reason": "",
             "schedule_start": "18:00", "schedule_end": "23:00", "utc_offset_minutes": 480,
             "telemetry": {"gpu_utilization": 42, "memory_used_mb": 3011}, "last_seen": "…+08:00"}],
  "batches": [{"id": "…", "name": "課堂錄音", "kind": "asr", "node_id": null, "node_name": null,
               "archived": false, "created_at": "…",
               "jobs": [{"id": "…", "batch_id": "…", "kind": "asr", "profile": "whisper-small-v1",
                         "filename": "lecture.wav", "input_bytes": 1048576, "status": "running",
                         "stage": "GPU 運算中", "progress": null, "attempt_count": 1, "error": "",
                         "artifacts": [{"id": "…", "name": "transcript.txt",
                                        "media_type": "text/plain", "size": 2048}],
                         "created_at": "…", "completed_at": null}]}],
  "rentals": [{"id": "…", "workspace": "pytorch", "workspace_label": "PyTorch 訓練環境",
               "image": "powershare/workspace-pytorch:2.7-cu128", "minutes": 60, "purpose": "專題訓練",
               "status": "active", "node_name": "實驗室 RTX 3090", "connect_url": "https://…",
               "connect_token": "…", "connection": {}, "seconds_left": 2280.0,
               "created_at": "…", "started_at": "…", "expires_at": "…", "ended_at": null,
               "end_reason": ""}],
  "events": [{"id": 12, "kind": "dispatch", "message": "lecture.wav 派給 實驗室 RTX 3090",
              "created_at": "…"}],
  "tasks": [{"kind": "asr", "label": "語音轉逐字稿與字幕", "profile": "whisper-small-v1",
             "status": "available", "inputs": "音訊檔(wav / mp3 / m4a)",
             "artifacts": ["transcript.txt", "subtitles.srt"], "min_vram_mb": 4096, "note": "…"}],
  "limits": {"kinds": ["asr", "upscale"], "max_file_bytes": 52428800, "max_batch_files": 20,
             "max_batch_bytes": 157286400, "max_running": 2, "daily_limit": 100,
             "rental_max_minutes": 120, "rental_daily_minutes": 240}
}
```

```json
// GET /api/usage/summary(儀表板,§4.9)
{
  "generated_at": "…+08:00",
  "totals": {"nodes_total": 3, "nodes_online": 2, "nodes_idle": 1, "nodes_working": 1,
             "idle_vram_mb": 24576, "online_vram_mb": 32768, "avg_utilization": 46.5,
             "jobs_queued": 4, "jobs_running": 1, "rentals_open": 0},
  "nodes": [{"id": "…", "name": "實驗室 RTX 3090", "owner_name": "王老師", "is_mine": false,
             "gpu_name": "NVIDIA RTX 3090", "memory_mb": 24576, "kinds": ["asr", "upscale"],
             "allow_rental": false, "state": "busy", "gpu_utilization": 93.0,
             "memory_used_mb": 7014, "temperature_c": 68.0, "power_w": 210.0,
             "last_seen": "…+08:00",
             "today": {"busy_seconds": 5400.0, "rented_seconds": 0.0, "idle_seconds": 21600.0,
                       "gpu_seconds": 4820.5, "jobs_completed": 37},
             "series": [{"t": "…+08:00", "u": 93.0, "state": "busy"}]}],
  "days": [{"day": "2026-09-23", "busy_seconds": 5400.0, "rented_seconds": 0.0,
            "idle_seconds": 21600.0, "gpu_seconds": 4820.5, "jobs_completed": 37}],
  "settings": {"sample_seconds": 60, "retention_days": 14, "series_hours": 6}
}
```

```json
// GET /api/tasks(公開的任務目錄與租借環境)
{
  "tasks": [{"kind": "train", "label": "模型訓練", "profile": "pytorch-2.7-train-v1",
             "status": "planned", "inputs": "…", "artifacts": ["model.safetensors"],
             "min_vram_mb": 10240, "note": "…"}],
  "workspaces": [{"key": "pytorch", "label": "PyTorch 訓練環境",
                  "image": "powershare/workspace-pytorch:2.7-cu128", "status": "planned",
                  "entry": "jupyter", "min_vram_mb": 8192, "note": "…"}]
}
```

**格式約定**

* `user_id` 為整數;`Node`、`Batch`、`Job`、`Attempt`、`Artifact` 的 `id` 為 UUID 字串。
* 時間欄位採 ISO 8601,一律帶 `+08:00`。
* 無值欄位回傳 `null`。
* 上傳限制:單檔 50 MB、每批 20 個檔案、整批 150 MB;`upscale` 的原圖不得超過 2048×2048。

## 4.3 API 路由

| 方法 | 路徑 | Request Body | 回傳 | 認證 |
|---|---|---|---|---|
| GET | `/api/health` | — | `{"status": "ok"}` | 公開 |
| GET | `/api/state` | — | 見 §4.2 | 需登入 |
| POST | `/api/auth/register` | `{student_id, name, role, password, email?}` | `201` `User`,或 `{status: "pending"}` | 公開(每位址每小時 5 次) |
| POST | `/api/auth/login` | `{student_id, password}` | `User` | 公開(每學號每分鐘 10 次) |
| POST | `/api/auth/logout` | — | `204` | 需登入 |
| GET | `/api/auth/me` | — | `User` | 需登入 |
| POST | `/api/auth/password` | `{current_password, new_password}` | `204` | 需登入 |
| POST | `/api/batches` | multipart:`kind`、`name`、`files`、`node?` | `201` `Batch` | 需登入 |
| GET | `/api/batches/{id}/download` | — | ZIP | 需登入(限本人) |
| POST | `/api/jobs/{id}/cancel` | — | `Job` | 需登入(限本人) |
| POST | `/api/jobs/{id}/retry` | — | `Job` | 需登入(限本人) |
| GET | `/api/jobs/{id}/input` | — | 原始檔案 | 需登入(限本人) |
| GET | `/api/artifacts/{id}` | — | 成果檔案 | 需登入(限本人) |
| GET | `/api/tasks` | — | `{tasks, workspaces}` | 公開 |
| POST | `/api/pairing-codes` | — | `{code, expires_at}` | 管理員 |
| PATCH | `/api/nodes/{id}` | `{name?, sharing?, allow_rental?, revoked?, quarantined?, schedule_start?, schedule_end?, utc_offset_minutes?}` | `Node` | 管理員(任一管理員可調整任一設備) |
| GET | `/api/usage/summary` | `?hours=`(1–72) | 見 §4.2 | 需登入 |
| GET | `/api/usage/nodes/{id}` | `?hours=` | `{node, series}` | 需登入 |
| GET | `/api/usage/export` | `?days=`(1–365)、`?node=` | CSV | 需登入 |
| GET | `/api/rentals` | — | `{rentals, workspaces, limits, nodes_open_to_rental, queue_length}` | 需登入 |
| POST | `/api/rentals` | `{workspace, minutes, purpose?}` | `201` `Rental` | 需登入 |
| POST | `/api/rentals/{id}/cancel` | — | `Rental` | 需登入(限本人) |
| GET | `/api/admin/overview` | — | 見 §4.12 | 管理員 |
| PATCH | `/api/admin/users/{id}` | `{is_active?, is_admin?, role?, max_running?, daily_limit?}` | `User` | 管理員 |
| POST | `/api/admin/batches/{id}/approve` | `{note?}` | `Batch` | 管理員 |
| POST | `/api/admin/batches/{id}/reject` | `{note?}` | `Batch` | 管理員 |
| POST | `/api/agent/pair` | `{code, name, gpu_uuid, gpu_name, memory_mb, capabilities, environment}` | `{node_id, token}` | 配對碼 |
| POST | `/api/agent/heartbeat` | `{attempt_id?, rental_id?, local_enabled, capabilities?, environment?, telemetry?, stage?, progress?}` | `{stop, lease_seconds, sharing, within_schedule}` | 節點 token |
| POST | `/api/agent/claim` | — | `{assignment}` 或 `{assignment: null}` | 節點 token |
| GET | `/api/agent/attempts/{id}/input` | — | 原始檔案 | 節點 token |
| POST | `/api/agent/attempts/{id}/complete` | multipart:`files`、`metrics` | `200` | 節點 token |
| POST | `/api/agent/attempts/{id}/fail` | `{reason}` | `200` | 節點 token |
| POST | `/api/agent/rentals/claim` | — | `{rental}` 或 `{rental: null}` | 節點 token |
| POST | `/api/agent/rentals/{id}/ready` | `{connect_url, connect_token?, connection?}` | `{status, expires_at}` | 節點 token |
| POST | `/api/agent/rentals/{id}/ended` | `{reason?}` | `200` | 節點 token |
| POST | `/api/ai/assist` | `{message}` | `{reply, batch}` | 需登入 |

* 路徑結尾不加斜線;無法對應的 `/api/` 路徑一律回 JSON 404。
* **需登入**:Django session,寫入類請求須附 `X-CSRFToken`(由 `api.js` 處理)。
* **節點 token**:`Authorization: Bearer <token>`,由 `agent pair` 取得,只存雜湊,撤銷後立即失效。
* 存取他人的工作、成果或設備一律回 `404 NOT_FOUND`。
* `claim` 的 `assignment` 欄位:`{attempt_id, job_id, kind, profile, input_url, input_bytes, lease_seconds}`。
* `rentals/claim` 的 `rental` 欄位:`{rental_id, workspace, kind, image, entry, prepare, minutes, lease_seconds}`。
* 心跳的 `stop` 針對該次回報的項目:帶 `attempt_id` 時指工作,帶 `rental_id` 時指租借容器。
  設備收回時進行中的工作照常續約;`sharing`(隔離期間亦為 false)與 `within_schedule` 只決定是否領取新工作。
* `PATCH /api/nodes/{id}` 的 `quarantined` 只接受 `false`(解除隔離),隔離只由平台在設備失聯時設定。
* `POST /api/batches` 的 `node` 為設備 UUID,須為未撤銷且已通過該任務自我測試的設備,否則回 `VALIDATION_ERROR`;省略代表由平台分配。

## 4.4 錯誤回傳格式

```json
{ "detail": "這次執行已結束,結果不予採用", "code": "ATTEMPT_NOT_ACTIVE" }
```

```python
from core.exceptions import ApiError

raise ApiError("超過每日上限", code="QUOTA_EXCEEDED", status_code=429)
```

| code | HTTP | 說明 |
|---|---|---|
| `VALIDATION_ERROR` | 400 | 欄位驗證失敗(含檔案大小、數量、圖片尺寸) |
| `ARTIFACT_MISMATCH` | 400 | 成果檔名與任務類型不符 |
| `LOGIN_FAILED` | 403 | 學號或密碼不正確 |
| `ACCOUNT_INACTIVE` | 403 | 帳號已停用或尚未經管理者核可 |
| `REGISTRATION_CLOSED` | 403 | 目前未開放自行註冊 |
| `INVITE_CODE_INVALID` | 403 | 管理邀請碼不正確 |
| `NOT_AUTHENTICATED` | 403 | 未登入,或 Agent 未附 token |
| `AUTHENTICATION_FAILED` | 403 | 節點 token 無效或已撤銷 |
| `PERMISSION_DENIED` | 403 | 權限不足(含 CSRF 驗證失敗) |
| `PAIRING_CODE_INVALID` | 403 | 配對碼無效、已使用或已過期 |
| `NOT_FOUND` | 404 | 資源不存在,或非本人 / 非本機台的資源 |
| `ATTEMPT_NOT_ACTIVE` | 409 | 該次執行已結束,結果不予採用 |
| `JOB_NOT_ACTIVE` / `JOB_NOT_RETRYABLE` | 409 | 工作已結束 / 不可重送 |
| `BATCH_NOT_PENDING` | 409 | 批次沒有待核准的工作(已核准或已駁回) |
| `NODE_EXISTS` | 409 | 這張 GPU 已登錄過 |
| `RENTAL_TOO_LONG` | 400 | 租借時數超過單次上限(§4.10) |
| `RENTAL_ALREADY_OPEN` | 409 | 已有一段進行中的租借 |
| `RENTAL_NOT_ACTIVE` | 409 | 該段工作階段已結束 |
| `ENVIRONMENT_NOT_READY` | 400 | 該工作環境的映像尚未建置完成 |
| `QUOTA_EXCEEDED` | 429 | 超過每日檔案上限或每日租借時數上限 |
| `THROTTLED` | 429 | 登入嘗試次數過多 |
| `SERVER_ERROR` | 500 | 未預期錯誤(DEBUG 關閉時不含細節) |

## 4.5 派工協定

派工、續約、回報與逾時處理集中在 `core/services.py`,view 只負責驗證與序列化。
行為以 `tests/test_dispatch.py` 為準。

```python
# ---- backend/core/services.py(後端負責人維護,全員唯讀參照)----
"""派工協定。所有狀態轉換都在交易內完成,並以租約與 attempt 識別避免延遲結果覆蓋新狀態。"""

from datetime import datetime, timedelta, timezone as dt_timezone

from django.conf import settings
from django.db import transaction
from django.db.models import Count, Max, Q
from django.utils import timezone

from core.exceptions import ApiError
from core.models import Attempt, Batch, Event, Job, Node, Rental
from core.profiles import capability_verified


def record(kind: str, message: str, *, user=None, node=None, job=None) -> None:
    Event.objects.create(kind=kind, message=message[:300], user=user, node=node, job=job)


def within_schedule(node: Node, now=None) -> bool:
    """節點設定的每日開放時段;未設定時視為全天開放。"""
    if not node.schedule_start or not node.schedule_end:
        return True
    now = now or timezone.now()
    local = now.astimezone(dt_timezone(timedelta(minutes=node.utc_offset_minutes)))
    current = local.strftime("%H:%M")
    if node.schedule_start <= node.schedule_end:
        return node.schedule_start <= current < node.schedule_end
    return current >= node.schedule_start or current < node.schedule_end   # 跨午夜


def node_accepts_work(node: Node) -> bool:
    """是否派「新」工作給這台節點。已在執行的工作不受影響,見 renew_lease。"""
    return bool(
        node.sharing and node.local_enabled and not node.revoked and not node.quarantined
        and within_schedule(node)
    )


def needs_review(user) -> bool:
    """送出的工作是否須先經管理者核准。管理員自己送出的工作免核准。"""
    return bool(settings.JOB_REQUIRE_APPROVAL and not user.is_staff)


def quarantine_node(node: Node, reason: str) -> None:
    """隔離設備:不再派工或租借,直到管理者核對後於管理台解除。"""
    Node.objects.filter(pk=node.pk).update(quarantined=True, quarantine_reason=reason[:200])
    record("node", f"{node.name} 已隔離:{reason}", user=node.owner, node=node)


def end_attempt(attempt: Attempt, outcome: str, error: str = "", *, now=None) -> None:
    attempt.ended_at = now or timezone.now()
    attempt.outcome = outcome
    attempt.error = error[:400]
    attempt.save(update_fields=["ended_at", "outcome", "error"])


def requeue_or_fail(job: Job, reason: str) -> None:
    """Agent 回報失敗(容器已停止並移除)時使用:未達上限則重新排隊,達上限標為失敗。"""
    if job.attempt_count >= settings.MAX_JOB_ATTEMPTS:
        job.status = Job.Status.FAILED
        job.error = reason[:400]
        job.completed_at = timezone.now()
        job.stage = "已結束"
    else:
        job.status = Job.Status.RETRYING
        job.error = reason[:400]
        job.stage = "等待可用設備"
        job.progress = None
    job.save(update_fields=["status", "error", "stage", "progress", "completed_at"])
    record("job", f"{job.filename}:{reason}", user=job.user, job=job)


@transaction.atomic
def claim_job(node: Node) -> Attempt | None:
    """為節點取出一件工作並建立 attempt。節點未開放、已有進行中的 attempt 或無合適工作時回傳 None。"""
    node = Node.objects.select_for_update().get(pk=node.pk)
    if not node_accepts_work(node):
        return None
    if Attempt.objects.filter(node=node, ended_at__isnull=True).exists():
        return None
    if Rental.objects.filter(node=node, status__in=Rental.ON_NODE).exists():
        return None   # 互動式租借期間整台設備由租借者使用(§4.10)

    kinds = [kind for kind in node.capabilities if capability_verified(kind, node.capabilities[kind])]
    if not kinds:
        return None

    over_limit = [
        row["user"]
        for row in Job.objects.filter(status__in=Job.ACTIVE)
        .values("user", "user__max_running")
        .annotate(running=Count("id"))
        if row["running"] >= row["user__max_running"]
    ]

    # 指定設備的批次只派給該設備;指定的設備已撤銷時改由其他設備接手。
    # 篩選會關聯到 Batch,以 of 限定只鎖工作與使用者,避免鎖住整批而讓其他設備無法同時領取同批工作
    job = (
        Job.objects.select_for_update(skip_locked=True, of=("self", "user"))
        .filter(status__in=Job.PENDING, kind__in=kinds)
        .filter(
            Q(batch__node_id__isnull=True) | Q(batch__node_id=node.pk)
            | Q(batch__node_id__in=Node.objects.filter(revoked=True).values("pk"))
        )
        .exclude(user_id__in=over_limit)
        .select_related("user")
        .order_by("user__last_dispatch", "created_at")
        .first()
    )
    if job is None:
        return None

    now = timezone.now()
    attempt = Attempt.objects.create(
        job=job, node=node, lease_until=now + timedelta(seconds=settings.LEASE_SECONDS),
    )
    job.status = Job.Status.LOADING
    job.stage = "下載輸入"
    job.attempt_count += 1
    job.progress = None
    job.save(update_fields=["status", "stage", "attempt_count", "progress"])

    next_turn = (Job.objects.aggregate(top=Max("user__last_dispatch"))["top"] or 0) + 1
    type(job.user).objects.filter(pk=job.user_id).update(last_dispatch=next_turn)
    record("dispatch", f"{job.filename} 派給 {node.name}", user=job.user, node=node, job=job)
    return attempt


@transaction.atomic
def renew_lease(node: Node, attempt_id, stage: str | None, progress: float | None) -> bool:
    """續約成功回傳 True;attempt 已結束(例如使用者取消)時回傳 False,Agent 應立即停止容器。

    設備收回(關閉分享、機台 stop、離開開放時段)只停止派新工作,進行中的工作照常續約,完成後才釋放設備。
    """
    attempt = (
        Attempt.objects.select_for_update()
        .filter(pk=attempt_id, node=node, ended_at__isnull=True)
        .select_related("job")
        .first()
    )
    if attempt is None:
        return False

    attempt.lease_until = timezone.now() + timedelta(seconds=settings.LEASE_SECONDS)
    attempt.save(update_fields=["lease_until"])

    job = attempt.job
    updates = []
    if stage and job.stage != stage:
        job.stage = stage
        updates.append("stage")
    if job.status != Job.Status.RUNNING and stage in ("GPU 運算中", "CPU 運算中", "上傳結果"):
        job.status = Job.Status.RUNNING
        updates.append("status")
    if progress is not None:
        job.progress = progress
        updates.append("progress")
    if updates:
        job.save(update_fields=updates)
    return True


@transaction.atomic
def complete_attempt(node: Node, attempt_id, artifacts: list, metrics: dict) -> None:
    """只接受仍持有租約的 attempt 回報,避免逾時後的舊結果覆寫重新派工的工作。"""
    attempt = (
        Attempt.objects.select_for_update()
        .filter(pk=attempt_id, node=node, ended_at__isnull=True)
        .select_related("job")
        .first()
    )
    if attempt is None:
        raise ApiError("這次執行已結束,結果不予採用", code="ATTEMPT_NOT_ACTIVE", status_code=409)

    attempt.metrics = metrics
    attempt.gpu_verified = bool(metrics.get("cuda_verified"))
    attempt.save(update_fields=["metrics", "gpu_verified"])
    end_attempt(attempt, "succeeded")

    job = attempt.job
    for artifact in artifacts:
        artifact.job = job
        artifact.save()
    job.status = Job.Status.COMPLETED
    job.stage = "已完成"
    job.progress = 1.0
    job.error = ""
    job.completed_at = timezone.now()
    job.save(update_fields=["status", "stage", "progress", "error", "completed_at"])
    record("job", f"{job.filename} 已完成", user=job.user, node=node, job=job)


@transaction.atomic
def fail_attempt(node: Node, attempt_id, reason: str) -> None:
    attempt = (
        Attempt.objects.select_for_update()
        .filter(pk=attempt_id, node=node, ended_at__isnull=True)
        .select_related("job")
        .first()
    )
    if attempt is None:
        raise ApiError("這次執行已結束", code="ATTEMPT_NOT_ACTIVE", status_code=409)
    end_attempt(attempt, "failed", reason)
    requeue_or_fail(attempt.job, reason)


def expire_leases() -> int:
    """由排程器每秒呼叫。租約逾時代表設備失聯,平台無法確認工作是否已停止、容器是否已清除:
    工作標為失敗且不自動重跑,設備隔離至管理者核對後解除。使用者可在確認後自行重送。
    """
    now = timezone.now()
    expired = list(
        Attempt.objects.filter(ended_at__isnull=True, lease_until__lt=now).select_related("job", "node__owner")
    )
    for attempt in expired:
        with transaction.atomic():
            fresh = Attempt.objects.select_for_update().filter(pk=attempt.pk, ended_at__isnull=True).first()
            if fresh is None:
                continue
            end_attempt(fresh, "expired", "租約逾時")
            job = Job.objects.select_for_update().select_related("user").get(pk=attempt.job_id)
            job.status = Job.Status.FAILED
            job.error = "設備失去聯繫,無法確認執行狀態,平台未自動重跑;可確認後重新送出"
            job.stage = "已結束"
            job.progress = None
            job.completed_at = now
            job.save(update_fields=["status", "error", "stage", "progress", "completed_at"])
            record("job", f"{job.filename}:設備失去聯繫,未自動重跑", user=job.user, node=attempt.node, job=job)
            quarantine_node(attempt.node, f"執行 {job.filename} 時失去聯繫,待管理者核對容器已清除")
    return len(expired)


def mark_offline_nodes() -> int:
    """心跳中斷的節點不再視為線上;進行中的工作由租約逾時處理。"""
    deadline = timezone.now() - timedelta(seconds=settings.NODE_OFFLINE_SECONDS)
    return Node.objects.filter(
        Q(last_seen__lt=deadline) | Q(last_seen__isnull=True), local_enabled=True,
    ).update(local_enabled=False)


@transaction.atomic
def cancel_job(user, job_id) -> Job:
    job = Job.objects.select_for_update().filter(pk=job_id, user=user).first()
    if job is None:
        raise ApiError("找不到這件工作", code="NOT_FOUND", status_code=404)
    if job.status in Job.FINISHED:
        raise ApiError("這件工作已結束", code="JOB_NOT_ACTIVE", status_code=409)

    active = Attempt.objects.select_for_update().filter(job=job, ended_at__isnull=True).first()
    if active is not None:
        end_attempt(active, "cancelled", "使用者取消")
    job.status = Job.Status.CANCELLED
    job.stage = "已取消"
    job.completed_at = timezone.now()
    job.save(update_fields=["status", "stage", "completed_at"])
    record("job", f"{job.filename} 已取消", user=user, job=job)
    return job


@transaction.atomic
def retry_job(user, job_id) -> Job:
    """重送失敗或已取消的工作。批次尚未經管理者核准時,重送後回到待核准。"""
    job = Job.objects.select_for_update().filter(pk=job_id, user=user).select_related("batch").first()
    if job is None:
        raise ApiError("找不到這件工作", code="NOT_FOUND", status_code=404)
    if job.status not in (Job.Status.FAILED, Job.Status.CANCELLED):
        raise ApiError("只有失敗或已取消的工作可以重送", code="JOB_NOT_RETRYABLE", status_code=409)

    review = job.batch.approved_at is None and needs_review(user)
    job.status = Job.Status.REVIEW if review else Job.Status.QUEUED
    job.attempt_count = 0
    job.error = ""
    job.stage = "等待管理者核准" if review else "等待可用設備"
    job.progress = None
    job.completed_at = None
    job.save(update_fields=["status", "attempt_count", "error", "stage", "progress", "completed_at"])
    record("job", f"{job.filename} 重新送出", user=user, job=job)
    return job


@transaction.atomic
def review_batch(admin, batch_id, approve: bool, note: str = "") -> Batch:
    """管理者核准或駁回一個批次中所有待核准的工作。核准後進入派工佇列,駁回後不可重送。"""
    batch = Batch.objects.select_for_update().filter(pk=batch_id).select_related("user").first()
    if batch is None:
        raise ApiError("找不到這個批次", code="NOT_FOUND", status_code=404)
    jobs = Job.objects.select_for_update().filter(batch=batch, status=Job.Status.REVIEW)
    count = len(jobs)
    if not count:
        raise ApiError("這個批次沒有待核准的工作", code="BATCH_NOT_PENDING", status_code=409)

    now = timezone.now()
    batch.review_note = note[:200]
    if approve:
        batch.approved_at = now
        Job.objects.filter(pk__in=[job.pk for job in jobs]).update(
            status=Job.Status.QUEUED, stage="等待可用設備",
        )
        message = f"{batch.name} 經管理者 {admin.student_id} 核准,{count} 件工作進入佇列"
    else:
        Job.objects.filter(pk__in=[job.pk for job in jobs]).update(
            status=Job.Status.REJECTED, stage="已結束", completed_at=now,
            error=f"管理者未核准:{note}"[:400] if note else "管理者未核准",
        )
        message = f"{batch.name} 未獲管理者 {admin.student_id} 核准" + (f":{note}" if note else "")
    batch.save(update_fields=["approved_at", "review_note"])
    record("review", message, user=batch.user)
    return batch


def check_daily_quota(user, file_count: int) -> None:
    since = timezone.now() - timedelta(days=1)
    used = Job.objects.filter(user=user, created_at__gte=since).count()
    if used + file_count > user.daily_limit:
        raise ApiError(
            f"超過每日上限({user.daily_limit} 個檔案)", code="QUOTA_EXCEEDED", status_code=429,
        )
```

重點:

* 同一節點、同一工作各自只能有一個未結束的 `Attempt`(資料庫條件式唯一索引)。
* 派工在交易內鎖定節點;排序依 `User.last_dispatch`、建立時間,達到同時執行上限的使用者跳過。
* 租約 20 秒,Agent 每 5 秒續約。
* Agent 回報失敗(`fail`)時容器已確認移除,工作重新排隊,含首次最多 `MAX_JOB_ATTEMPTS` 次。
* 租約逾時代表設備失聯,平台無法確認工作已停止、容器已清除:工作標為 `failed` 且不自動重跑,
  設備設為 `quarantined`,由管理者核對後於管理台解除;使用者可自行重送。
* 設備收回(關閉分享、機台 `stop`、離開開放時段)只停止派新工作,進行中的工作照常續約直到完成;
  機台 `stop --now` 立即停止容器並以 `fail` 回報,工作重新排隊。
* `JOB_REQUIRE_APPROVAL`(預設 `1`)開啟時,一般使用者送出的工作先為 `review`,管理者核准整批後才進入佇列(§4.12)。
* 指定設備的批次只派給該設備;指定的設備撤銷後由其他設備接手。派工以 `select_for_update(of=("self", "user"))`
  只鎖工作與使用者,不鎖批次,同一批的工作仍可由多台設備同時領取。
* 能力判斷用 `profiles.capability_verified`:GPU 任務看 `cuda_verified`,CPU 任務看 `cpu_verified`。
* 完成與失敗回報都會再次確認租約仍有效,逾時後送達的結果回 `ATTEMPT_NOT_ACTIVE`。
* 節點上有進行中的互動式租借時不派工(§4.10);租借流程本身實作於 `core/rentals.py`,不改動本協定。

## 4.6 Agent 通道

Agent 只發出 outbound 請求,機台零 inbound port。流程:

1. `agent prepare` 下載模型、建置容器映像、實跑 CUDA 自我測試,固定 image ID、模型 SHA-256、GPU UUID 與驅動版本。
2. 使用者於 `/nodes/` 取得一次性配對碼(10 分鐘有效),機台執行 `agent pair` 取得節點 token。
3. `agent run` 每 5 秒送心跳;心跳回傳 `stop` 為 true 時立即停止容器。
4. 機台 `agent enable` 且網站分享開啟時才會 `claim`;取得工作後下載輸入、執行容器、上傳成果。
5. 本機 `stop` 只停止領取新工作,進行中的工作完成後才釋放;`stop --now` 或程式結束時 watchdog 立即停止容器,
   確認本機沒有殘留的工作容器後以 `fail` 回報,工作重新排隊。
6. 續約失敗時 watchdog 立即停止容器但不回報,平台端依租約逾時處理(工作不重跑、設備隔離);
   容器無法確認已移除時同樣不回報。

只有 `capabilities` 通過驗證的任務類型會被接受:模型版本相符,且 GPU 任務的 `cuda_verified`、
CPU 任務的 `cpu_verified` 為 true。未通過自我測試的設備無法配對,也無法在心跳中宣稱能力。

**沒有獨立顯卡的設備(`--cpu`)**:`doctor`、`prepare`、`pair` 加上 `--cpu` 時不讀取 GPU,只準備 CPU 任務。
設備識別碼存在 Agent 資料夾的 `cpu_id`,`gpu_name` 以 `CPU` 開頭,記憶體為系統記憶體。
CPU 任務的容器不掛載 GPU,其他隔離參數與 GPU 任務相同;自我測試為加總 0 至 1023,結果須為 523776。

**互動式租借共用同一條通道(§4.10)**

* 管理單位開啟 `allow_rental` 後,Agent 另行呼叫 `POST /api/agent/rentals/claim`;
  該節點有進行中的工作或租借時一律回 `{"rental": null}`。
* 領取後啟動租借映像並備妥連線通道,以 `POST /api/agent/rentals/{id}/ready` 回報 `connect_url`
  與 `connect_token`;逾 `RENTAL_START_SECONDS`(預設 180 秒)未回報即退回佇列。
* 心跳改帶 `rental_id` 續約,`stop` 為 true 時立即停止容器並以
  `POST /api/agent/rentals/{id}/ended` 回報。
* 心跳同時依取樣間隔留存一筆用量紀錄(§4.9),Agent 端無須額外呼叫。

> Agent 端的租借容器啟動與連線通道尚未實作(§1.4),此節定義的是平台端已就緒的介面。

**Agent 端環境變數**

| 變數 | 說明 |
|---|---|
| `AGENT_CPU_LIMIT` | 每個工作容器可用的 CPU 核心數 |
| `AGENT_MEM_LIMIT_GB` | 每個工作容器可用的記憶體(GB) |

容器的隔離參數(無網路、唯讀根檔案系統、移除 capabilities、限制 PID)見 `agent/runtime.py` 與
[架構文件](docs/architecture.md)。

## 4.7 AI 助理函式簽章

```python
# ---- backend/core/ai_assistant.py(後端 / AI 負責人)----
from dataclasses import dataclass

from core.models import Batch, User


@dataclass
class AIAssistResult:
    reply: str                 # 給使用者的自然語言回覆
    batch: Batch | None        # 助理代為送出批次時帶回


def handle_ai_request(user: User, message: str) -> AIAssistResult:
    """用 LLM function calling 解析 message,可呼叫下列工具函式:

      describe_queue(user) -> dict
          目前排隊、執行中與已完成的工作數,以及可用設備數。

      submit_batch(user, kind, name, files) -> Batch
          以使用者已上傳的檔案建立批次;kind 只能是 core.profiles.PROFILES 的鍵。

    助理不得自行指定模型、容器或參數;任務類型以外的需求一律以自然語言回覆說明。
    由 AIAssistView 以 AIAssistResponseSerializer 序列化後回傳。
    """
    ...


def generate_usage_summary(batch: Batch) -> str:
    """把一個批次的執行結果轉成摘要,內容須包含檔案數、各次執行的 GPU 秒數與參與設備。
    若加入估算值(例如相較單機的節省時間),須註明計算方式與量測來源。"""
    ...
```

## 4.8 前端 API 呼叫方式

```js
import { api, ApiError, pollState } from "./api.js";

pollState((state) => render(state));          // 每 2 秒輪詢 /api/state,未登入時導向 /login/

const form = new FormData();                   // 上傳批次
form.append("kind", "asr");
form.append("name", "課堂錄音");
form.append("files", file);
try {
  await api("/api/batches", { method: "POST", body: form });
} catch (err) {
  if (err instanceof ApiError && err.code === "QUOTA_EXCEEDED") { /* 顯示額度訊息 */ }
}
```

`api()` 統一處理:附帶 session cookie、非 GET 請求加上 `X-CSRFToken`(每次從 cookie 讀取,
登入後 token 更換也不受影響)、JSON 與 `FormData` 兩種 body、`204` 回傳 `null`、
非 2xx 拋出含 `status`、`detail`、`code` 的 `ApiError`。

**各頁面的資料來源**

| 頁面 | 模組 | 端點與更新頻率 |
|---|---|---|
| 工作台 `/workbench/` | `workbench.js` | 每 3 秒同時取 `/api/state` 與 `/api/rentals`;環境選單由 `workspaces` 中帶 `kind` 者產生(各項一致呈現,尚未建置完成者於選單下方說明,送出時由後端擋下),並顯示建置進度與連線資訊 |
| 校內設備 `/nodes/` | `nodes.js` | `pollState()`;管理員以 `PATCH /api/nodes/{id}` 切換 `sharing` 與 `allow_rental`,一般使用者只看狀態 |
| 儀表板 `/dashboard/` | `dashboard.js` | 每 5 秒 `/api/usage/summary`;曲線以內嵌 SVG 繪製,不使用外部圖表套件 |
| 管理台 `/manage/` | `manage.js` | 每 10 秒 `/api/admin/overview`;`PATCH /api/admin/users/{id}` 核可與調整配額;`PATCH /api/nodes/{id}` 調整設備分享、租借、開放時段與撤銷(編輯時段時暫停重繪) |
| 自由租借 `/rentals/` | `rentals.js` | 每 5 秒 `/api/rentals`;只列 `kind` 為 null 的通用環境,並顯示所有工作階段紀錄 |
| 即時看板 `/display/` | `display.js` | `pollState()`,大螢幕用 |
| 服務說明 `/` | 無 | 公開頁面,純靜態內容 |

## 4.9 用量取樣與儀表板

> §4.9 與 §4.10 為初步版本,尚未納入凍結範圍(§4.1–§4.8 已凍結)。
> 這兩節的欄位在機台端與容器方案確定前仍可能調整,變更時同樣須於群組公告。

閒置算力儀表板的資料分兩層保存,實作於 `core/usage.py`,行為以 `tests/test_usage.py` 為準。

| 層級 | 模型 | 寫入時機 | 保留期間 |
|---|---|---|---|
| 即時取樣 | `UsageSample` | Agent 心跳,每台節點最多每 `USAGE_SAMPLE_SECONDS`(預設 60 秒)一筆 | `USAGE_RETENTION_DAYS`(預設 14 天) |
| 每日彙整 | `NodeDailyUsage` | 排程器每 `USAGE_ROLLUP_SECONDS`(預設 300 秒)重算當日,或 `aggregate_usage` 指令 | 永久 |

* 取樣的 `state` 由平台判定(§4.1),不採信機台自述;`interval_seconds` 為距上一筆的秒數,
  上限 15 分鐘,避免離線空窗灌入統計。
* `busy_seconds` 只在 `busy` 與 `rented` 時累計;`NodeDailyUsage.gpu_seconds` 取自
  `Attempt.metrics.gpu_seconds`(worker 實測),兩者意義不同,不可互相取代。
* 彙整為冪等運算:同一天重算結果相同,可安全重跑。
* 取樣清除後每日彙整仍保留,長期統計不受影響。
* `GET /api/usage/export` 以串流輸出 CSV,欄位固定為
  `day,node,gpu,busy_seconds,rented_seconds,idle_seconds,offline_seconds,gpu_seconds,jobs_completed,avg_utilization,peak_utilization`。

## 4.10 工作環境(互動式)

平台的**預設使用方式**:使用者選環境,平台自動建置,使用者進容器自行執行。
工作台建立的任務環境與自由租借的通用環境共用同一套狀態機,實作於 `core/rentals.py`,
行為以 `tests/test_rentals.py` 為準。

**環境目錄**(`core/profiles.py` 的 `WORKSPACES`)

| 鍵 | 對應任務 | 映像 | 進入方式 | 狀態 |
|---|---|---|---|---|
| `asr` | `asr` | `workspace-asr` | JupyterLab | 已開放 |
| `upscale` | `upscale` | `workspace-upscale` | JupyterLab | 已開放 |
| `render` / `animate` | 同名任務 | `workspace-blender` | 終端機 | 規劃中 |
| `dataset` | `dataset` | `workspace-datasci` | JupyterLab | 規劃中 |
| `train` | `train` | `workspace-pytorch` | JupyterLab | 規劃中 |
| `pytorch` / `datasci` / `blender` | 無(通用) | 同上 | 依映像 | 規劃中 |

帶 `kind` 的環境會出現在工作台;`kind` 為 `null` 的通用環境只出現在自由租借頁。
未建置完成的環境送出時回 `ENVIRONMENT_NOT_READY`。

**自動建置**

* 領取時若該機台已通過對應任務的 CUDA 自我測試(`capabilities`),`prepared` 為 `true`,直接啟動容器。
* 否則 `prepared` 為 `false`,派工內容帶 `prepare: true`,Agent 須先拉映像、下載模型並完成自我測試。
* 建置與啟動進度由心跳的 `stage`/`progress` 回報,依序為
  `建置環境` → `下載模型` → `自我測試` → `啟動容器` → `可以連線`,前端即時顯示。
* 派工時**優先選擇已備妥該環境的工作階段**,使用者不必等待重新建置。

| 項目 | 平台代跑(§4.5) | 工作環境 |
|---|---|---|
| 送出內容 | 檔案 | 環境與時數 |
| 執行內容 | 平台定義的流程 | 使用者自行於容器內操作 |
| 結束條件 | 工作完成 | 時數到期、使用者結束或設備收回 |
| 中斷處理 | 回報失敗時重新排隊(最多三次);失聯時不重跑並隔離設備 | 建置中退回佇列;使用中標記 `failed`(容器狀態無法轉移) |
| 設備範圍 | 所有分享中的設備 | 另行開啟 `allow_rental` 的設備 |

**限制**(`backend/config/settings.py`)

| 設定 | 預設 | 意義 |
|---|---|---|
| `RENTAL_MAX_MINUTES` | 120 | 單次租借時數上限 |
| `RENTAL_DAILY_MINUTES` | 240 | 每人每日租借時數合計上限 |
| `RENTAL_START_SECONDS` | 180 | 設備領取後須在此秒數內回報可連線 |

* 每人同時只能有一段未結束的工作階段(含工作台與自由租借)。
* 時數自 `ready` 回報起算,**不含建置與啟動環境的時間**。
* 結束時清除 `connect_url` 與 `connect_token`,權杖不再保留。
* 工作階段期間該節點不再接受代跑的工作(`services.claim_job` 於領取時檢查)。

**尚未完成**:機台端的自動建置與對外連線通道尚未實作。
`workers/workspace-asr.Dockerfile` 與 `workspace-upscale.Dockerfile` 已定義映像內容(JupyterLab + 既有套件版本),
但尚未於實機建置與實測;Agent 端仍需實作 `prepare: true` 時的建置流程與進度回報。
校園機台位於 NAT 後方(§2.3),平台不會主動連入機台,連線須由機台端自行建立對外通道;
候選方案與取捨見 [架構文件](docs/architecture.md)。在此之前,申請會停留在 `queued`。

## 4.11 帳號與註冊

登入識別為**學號**(教職員為員工編號),不使用電子郵件。信箱為選填的聯絡欄位,填了才要求不重複。

| 欄位 | 規則 |
|---|---|
| `student_id` | 學生為 **8 碼數字**(例:`13173207`);教職員的員工編號放寬為 4–20 碼英數字。輸入時可夾帶空白或 `-`,一律去除並轉大寫後儲存與比對 |
| `name` | 2–100 字,中文或英文字母(可含空白、`·`、`-`),不接受數字與其他符號 |
| `role` | `student` 或 `staff`,**使用者自行申報**,決定學號格式,配額仍由管理者調整 |
| `password` | 至少 6 碼(`PASSWORD_MIN_LENGTH`),**須包含英文大寫字母與數字**,另經 Django 內建檢核(與帳號相似、常見密碼) |
| `email` | 選填;未填為空字串,填寫時以條件式唯一索引確保不重複 |
| `invite_code` | 選填的管理邀請碼,正確時建立為管理員(見下) |

規則實作於 `backend/core/validators.py`,行為以 `tests/test_auth.py` 為準。

**兩種帳號來源**

1. 自行註冊 `/register/` → `POST /api/auth/register`
2. 管理者批次建立 `python manage.py import_users accounts.csv --output <路徑>`(欄位 `student_id,name,role[,email]`)

**設定**(`backend/config/settings.py`,可由環境變數覆寫)

| 設定 | 預設 | 意義 |
|---|---|---|
| `REGISTRATION_OPEN` | `1` | 設為 `0` 時關閉自行註冊,只接受管理者建立的帳號 |
| `REGISTRATION_REQUIRE_APPROVAL` | `1` | 註冊的帳號先停用,由管理者於管理台或 Admin 核可後啟用;設為 `0` 則註冊後立即可用 |
| `PASSWORD_MIN_LENGTH` | `6` | 密碼最短長度;大寫與數字為必要條件,不受此設定影響 |
| `ADMIN_INVITE_CODE` | 空字串 | 設定後,註冊時填入相同的碼即建立為管理員;留空代表關閉此管道 |

**成為管理員的兩種方式**

1. 於 `.env` 設定 `ADMIN_INVITE_CODE`,團隊成員註冊時填入該碼(建立為 `is_staff` 且 `is_superuser`,並略過審核)。
2. 由既有管理員以 `python manage.py grant_admin <學號>` 指派,或於管理台(§4.12)、Django Admin 調整。

> 邀請碼等同管理權限,請使用長隨機字串、私下傳遞,並在團隊成員都完成註冊後清空該設定。
> 邀請碼錯誤時回 `INVITE_CODE_INVALID`,不會建立帳號。

* 註冊成功且無須核可時直接建立 session 並回傳 `User`;須核可時回傳 `{"status": "pending"}`,不建立 session。
* 停用中的帳號登入回 `ACCOUNT_INACTIVE`,與密碼錯誤的 `LOGIN_FAILED` 區分,以免使用者反覆嘗試密碼。
* 註冊依來源位址節流(每小時 5 次),登入依學號節流(每分鐘 10 次)。
* `AbstractUser.username` 保留但一律填入相同的學號,由 `UserManager` 與 Admin 表單處理。

> 本節與 §4.9、§4.10 同為初步版本,尚未納入凍結範圍。
> 學號與身分目前為自行申報,正式上線前應串接校內帳號系統驗證(§5、§9)。

## 4.12 管理台

管理員(`is_staff`)專用,供管理單位審核帳號、管理校內設備並查看全平台使用情形,實作於 `core/views/manage.py`,
行為以 `tests/test_admin.py` 為準。

| 方法 | 路徑 | 內容 |
|---|---|---|
| GET | `/api/admin/overview` | `summary`(帳號、設備、工作、租借統計,含 `jobs_review`、`nodes_quarantined`)、`pending_users`、`pending_batches`(待核准的批次)、`users`(含每人工作數與設備數)、`nodes`(所有未撤銷的設備)、`jobs`(最近 50 件)、`rentals`、`events`、`usage`、`days` |
| PATCH | `/api/nodes/{id}` | `{sharing?, allow_rental?, revoked?, quarantined?, schedule_start?, schedule_end?}`(§4.3) |
| POST | `/api/admin/batches/{id}/approve` | `{note?}`,批次中待核准的工作進入派工佇列 |
| POST | `/api/admin/batches/{id}/reject` | `{note?}`,批次中待核准的工作標為 `rejected`,`note` 顯示給使用者 |
| PATCH | `/api/admin/users/{id}` | `{is_active?, is_admin?, role?, max_running?, daily_limit?}` |

* 非管理員存取一律回 `PERMISSION_DENIED`;`/manage/` 頁面的連結只對管理員顯示。
* 管理員不能移除自己的管理權限或停用自己的帳號,避免平台沒有任何管理者。
* 帳號調整會寫入事件紀錄(`kind="admin"`),設備的分享、租借、開放時段、撤銷、隔離與解除隔離寫入 `kind="node"`,
  工作的核准與駁回寫入 `kind="review"`,可於管理台的近期事件查看。
* 工作核准:`JOB_REQUIRE_APPROVAL`(預設 `1`,可由環境變數覆寫)開啟時,一般使用者送出的批次先為 `review`;
  管理員送出的工作免核准。設為 `0` 則送出後直接排隊。行為以 `tests/test_review.py` 為準。
* 設備隔離:執行中失聯的設備標為 `quarantined`,管理者確認機台上的工作容器已停止並移除後,
  以 `PATCH /api/nodes/{id}` 帶 `{"quarantined": false}` 解除。
* 設備由校方統一管理:配對碼只有管理員能產生,任一管理員都能調整任一設備,不限當初配對的帳號。
* 這裡只呈現設備與工作的中繼資料(檔名、狀態、時間),不提供其他使用者的成果檔案下載。

> 本節與 §4.9–§4.11 同為初步版本,尚未納入凍結範圍。

## 4.13 檔案保存期限

使用規範訂定上傳檔與運算成果保存一個月(暫定)。實作於 `core/retention.py`,行為以 `tests/test_retention.py` 為準。

| 設定 | 預設 | 意義 |
|---|---|---|
| `FILE_RETENTION_DAYS` | `30` | 工作結束後保存的天數 |
| `FILE_PURGE_SECONDS` | `3600` | 排程器檢查逾期檔案的間隔 |

* 對象為已結束(完成、失敗、取消)且結束超過保存天數的工作;未記錄結束時間者以送出時間計算。排隊中或執行中的工作不受影響。
* 刪除輸入檔與成果檔(含整批 ZIP 的來源),`Job` 與 `Batch` 紀錄保留;每個批次寫入一筆 `kind="retention"` 事件,
  使用者與管理台的近期事件都查得到。
* 清除後下載原始檔回 `NOT_FOUND`,重送回 `JOB_NOT_RETRYABLE`(訊息提示重新上傳)。
* 排程器依 `FILE_PURGE_SECONDS` 定期執行;排程器未執行時可用 `python manage.py purge_files` 手動清除。

> 本節為初步版本,尚未納入凍結範圍;保存天數待校方確認後調整設定即可。

* * *
# §5 資源安全與隔離設計

> 「讓別人的程式在我的電腦上跑」是本專案最常被質疑的部分,全員都要能說明本章內容。
> 完整版見 [架構與可靠性](docs/architecture.md)。

| 機制 | 做法 | 對外說明 |
|---|---|---|
| 平台代跑 | 任務類型與模型版本固定於任務目錄,使用者不能指定命令、映像或參數 | 代跑時執行的是平台自己的程式,不是使用者上傳的程式 |
| 工作環境 | 只提供平台定義的映像;管理單位須另行開啟 `allow_rental`;容器限時、到期自動回收,結束時清除連線權杖 | 使用者只能在平台準備的環境內操作,且有時間上限 |
| 容器隔離 | 無網路、唯讀根檔案系統、移除 Linux capabilities、禁止提權、限制 CPU/RAM/PID | 工作容器碰不到主機系統,也無法對外連線 |
| GPU 分配 | 以 `--gpus` 指派整張 GPU 給單一工作獨占 | Docker 無法限制 GPU 使用率與顯示記憶體,因此不與他人共用同一張卡 |
| 設備來源 | 配對碼限管理員產生,設備一律由校方管理單位登錄,不開放個人出租 | 不會有來路不明的個人電腦處理使用者的檔案 |
| 收回控制 | 每日開放時段外不接單;網站分享開關與機台 `stop` 停止派新工作,進行中的工作完成後釋放;機台 `stop --now` 立即停止容器,工作重新排隊 | 管理單位隨時可以收回設備,急用時不必等工作結束 |
| 失聯隔離 | 執行中失去心跳時不自動重跑,設備隔離至管理者確認容器已清除後解除 | 狀態不明時不冒然重啟,避免重複運算與資源衝突 |
| 工作核准 | 一般使用者送出的工作須經管理者核准才排隊(`JOB_REQUIRE_APPROVAL`) | 每件代跑工作在執行前都經過人工確認 |
| 自我測試 | 只有通過自我測試(GPU 任務為 CUDA 實跑,CPU 任務為固定資料加總)、模型版本相符的設備能登錄與接單 | 不會把工作派給沒有能力完成的機器 |
| 網路方向 | 全部由機台主動 outbound,機台零 inbound port | 不需要在校園網路開放任何連接埠 |
| 節點驗證 | 每台設備一把 token,只存雜湊,配對碼一次性且 10 分鐘有效,可撤銷 | 無法冒用其他設備的身分接單 |
| 帳號發放 | 以學號自行註冊(學生 8 碼數字),或由管理者批次建立;密碼至少 6 碼且須含大寫與數字 | 每位使用者的操作可個別追溯 |
| 管理權限 | 管理員由邀請碼或既有管理員指派;管理台只呈現中繼資料,不提供他人成果下載 | 管理權限不會因為註冊表單被自行取得 |
| 註冊控管 | 預設須管理者核可,亦可關閉自行註冊;註冊依來源位址節流 | 需要時可只接受配發帳號 |
| 登入保護 | 每學號每分鐘最多 10 次登入嘗試 | 降低密碼遭暴力破解的風險 |
| 資料範圍 | 使用者只能存取自己的輸入與成果;租借的連線資訊只回傳給租借者本人 | 成果不會被其他使用者看到 |
| 檔案保存 | 上傳檔與成果於工作結束後保存 30 天,到期自動清除並寫入事件紀錄(§4.13) | 檔案不會無限期留在平台上 |
| 用量紀錄 | 只記錄設備層級的狀態與使用率,不含使用者上傳內容 | 儀表板看得到機器忙不忙,看不到別人處理什麼檔案 |
| 錯誤資訊 | 對外環境關閉 DEBUG,錯誤只回代碼 | 不外洩原始碼、路徑與連線字串 |

**帳號的限制**:註冊時的學號與身分為使用者自行申報,平台未與校內帳號系統或學籍資料核對,
也未寄送信箱驗證信。對外開放前應改為串接校內帳號登入,或關閉自行註冊改由承辦單位配發帳號(§4.11)。

**誠實說明的限制**:本版以受管理且信任的校內設備為前提。Agent 回報的 CUDA 與硬體佐證
無法抵抗設備端遭竄改後的偽造;設備管理單位技術上可接觸其設備處理中的檔案;管理者可查看全平台資料。
試用請使用公開或已取得同意的素材。

互動式租借的風險高於固定任務:容器內由使用者自行操作,隔離參數(是否給網路、可用資源、
可掛載的目錄)與稽核方式尚未定案,正式開放前須與設備管理單位確認,並於 §4.10 補上結論。

* * *

# §6 分工任務與驗收

> 平台端的派工協定、Agent 通道與使用者流程已實作並有測試(`pytest` 全數通過)。
> 下表為各模組接下來的工作;「已完成」項目列出對應的驗收證據,供回歸檢查。

## 6.1 後端 / API / AI 助理負責人 — 擁有 `backend/`

| # | 工作項目 | 驗收條件 | 降級方案 |
|---|---|---|---|
| 1 | 維護 §4 契約 | `models.py`、`serializers.py`、`urls.py`、`services.py` 與 migration 與本文件一致 | 無 |
| 2 | 派工協定(已完成) | `tests/test_dispatch.py` 全數通過 | — |
| 3 | Agent 通道(已完成) | `tests/test_agent.py` 全數通過 | — |
| 4 | 使用者流程(已完成) | `tests/test_jobs.py` 全數通過 | — |
| 5 | AI 助理 `/api/ai/assist` | 輸入「把這幾個錄音轉成逐字稿」能建立對應批次;無法處理的需求以自然語言說明 | function calling 不穩定時,先以關鍵字判斷任務類型 |
| 6 | AI 使用報告 | `generate_usage_summary()` 產出含檔案數、GPU 秒數與參與設備的摘要;估算值註明計算方式 | 先以固定模板填入數值 |
| 7 | 管理者報表 | Django Admin 可查詢各設備的執行次數與成功率 | 以 Admin 既有清單與篩選代替 |
| 8 | 節點開放時段 | `schedule_start` / `schedule_end` 於網站可設定,超出時段不派工 | 僅提供分享開關,不做時段 |
| 9 | 用量取樣與彙整(初步完成) | `tests/test_usage.py` 全數通過;排程器每 5 分鐘彙整,`aggregate_usage` 可手動重算 | — |
| 10 | 互動式租借狀態機(初步完成) | `tests/test_rentals.py` 全數通過;逾時、到期與設備收回均正確結束 | — |
| 11 | 租借配額與稽核 | 每人時數上限可由管理者依單位調整;租借的開始與結束皆留存事件 | 先以 `settings` 常數固定 |
| 12 | 註冊與學號登入(初步完成) | `tests/test_auth.py` 全數通過;可切換關閉註冊或須核可 | — |
| 14 | 管理台 API(初步完成) | `tests/test_admin.py` 全數通過;非管理員一律 403 | — |
| 13 | 校內帳號整合 | 以學校既有帳號系統驗證身分,取代自行申報 | 維持自行註冊,並由管理者抽查學號 |

## 6.2 機台 Agent / 容器負責人 — 擁有 `agent/`、`workers/`

| # | 工作項目 | 驗收條件 | 降級方案 |
|---|---|---|---|
| 1 | 環境檢查 | `agent doctor` 在實機讀出 GPU、驅動與 Docker 版本 | — |
| 2 | 模型與映像準備 | `agent prepare --kind asr` 與 `--kind upscale` 通過 CUDA 自我測試,記錄 image ID 與模型 SHA-256 | 先完成一種任務類型 |
| 3 | 配對與接單 | `agent pair` 後 `run` + `enable`,網站可見設備在線並取得工作 | — |
| 4 | 實跑兩種任務 | 送出 `demo-assets/` 的素材,成果可下載且內容正確 | 先完成一種任務類型,另一種列為待辦並登記於驗收表 |
| 5 | 設備收回 | 網站 OFF 與本機 `stop` 後不再接新工作、進行中的工作完成後釋放;`stop --now` 數秒內停止容器,工作由其他設備接手 | — |
| 6 | 資源限制 | `docker stats` 可見容器受限於 `AGENT_CPU_LIMIT` 與 `AGENT_MEM_LIMIT_GB` | 手動 `docker run` 驗證參數 |
| 7 | 多 GPU 主機 | 每張卡以不同 `--dir` 與 `--gpu` 各自接單 | 單卡即可,多卡列為後續 |
| 8 | 新增任務類型 | 依 §1.2 目錄補上容器與模型固定作業,`prepare` 通過自我測試後把 `status` 改為 `available` | 先完成一種(建議 `render`),其餘維持 `planned` |
| 9 | 環境自動建置與通道 | Agent 實作 `rentals/claim` → (`prepare` 為 true 時)建置環境並回報 `stage`/`progress` → 啟動映像 → `ready` → 心跳續約 → `ended`;決定對外通道方式並記錄於 §4.10 | 先於校內網路直連測試,對外通道列為待辦 |
| 10 | 互動式映像建置 | `workspace-asr` 與 `workspace-upscale` 於實機建置成功,JupyterLab 可用且能讀到掛載的模型 | 先完成一種環境 |

## 6.3 前端 / 儀表板負責人 — 擁有 `frontend/`

| # | 工作項目 | 驗收條件 | 降級方案 |
|---|---|---|---|
| 1 | 工作台(初步完成) | 可建立任務環境、顯示建置進度與連線資訊、結束環境;另保留上傳批次與成果下載 | — |
| 2 | 設備頁(已完成) | 可取得配對碼、開關分享、查看平台設備狀態 | — |
| 3 | 大螢幕(已完成) | 顯示各設備即時使用率與佇列統計 | — |
| 4 | 上傳體驗 | 顯示上傳進度、拖放檔案、超過限制時即時提示 | 僅顯示送出後的結果 |
| 5 | 開放時段設定 | 管理員可於管理台設定每日開放時段 | 由管理者於 Django Admin 設定 |
| 6 | AI 助理對話框 | 顯示 AI 回覆與助理代為送出的批次 | — |
| 7 | 使用報告頁 | 批次完成後顯示摘要與各設備的執行紀錄 | 先顯示原始數值 |
| 8 | 閒置算力儀表板(初步完成) | `/dashboard/` 顯示各機台狀態、使用率曲線與每日用量,可匯出 CSV | — |
| 9 | 自由租借頁(初步完成) | `/rentals/` 可申請、顯示排隊與連線資訊、結束租借 | — |
| 11 | 註冊與登入頁(初步完成) | `/register/` 可建立帳號,登入改用學號 | — |
| 12 | 管理台頁面(初步完成) | `/manage/` 可核可帳號、調整配額並查看全平台使用情形 | — |
| 10 | 儀表板細節 | 可切換時間範圍、點選單一機台查看細節(`/api/usage/nodes/{id}`) | 維持固定 6 小時範圍 |

## 6.4 測試 / 整合 / 部署負責人 — 擁有 `tests/`、`docker-compose.yml`、`scripts/`

| # | 工作項目 | 驗收條件 | 降級方案 |
|---|---|---|---|
| 1 | 契約與協定測試(已完成) | `pytest` 全數通過 | — |
| 2 | Docker Compose | `docker compose up --build` 啟動 db、migrate、web、scheduler,首頁與 JavaScript 正常載入 | 本機 SQLite 執行 |
| 3 | 對外測試部署 | 依 §3.4 設定,經固定網域的 HTTPS tunnel 完成一次「登入 → 上傳 → 取得成果」 | 臨時網域,每次重啟更新設定 |
| 4 | 三機同時派工 | 兩個帳號同時送件,三台設備同時執行,大螢幕可見 | 兩台設備亦可,於報告註明 |
| 5 | 效能量測 | `scripts/benchmark.py` 以相同檔案比較單機與三機,JSON 存於 `docs/measurements/` | 記錄單機基準,三機列為待辦 |
| 6 | 驗收表維護 | [`docs/acceptance.csv`](docs/acceptance.csv) 每週更新,區分已驗證與待驗證 | — |
| 7 | 異常演練 | 執行中拔網路線 / 關閉 Agent,工作於租約逾時後由其他設備完成 | 以關閉分享模擬 |
| 8 | 用量資料驗證 | 連續執行數小時後,`aggregate_usage` 的每日數字與 `Attempt` 紀錄一致 | 以測試資料比對 |

## 6.5 使用者測試負責人 — 擁有使用者測試的計畫、紀錄與數據

| # | 工作項目 | 驗收條件 | 降級方案 |
|---|---|---|---|
| 1 | 測試計畫 | 10/5 前定稿:受測任務(登入 → 上傳 → 取回成果)、成功標準、量測指標(任務完成率、完成時間、SUS 問卷)與訪談題綱 | — |
| 2 | 招募與同意 | 10/12 前確認 15 位校內受測者並取得知情同意 | 以實際招募人數進行,並於結果註明 |
| 3 | 受測帳號 | 以 `import_users` 建立個人帳號,密碼檔不進 repo | — |
| 4 | 測試執行 | 10/13–10/19 完成測試,記錄完成情形、耗時與問題 | 無法到場者改線上進行 |
| 5 | 數據整理 | 10/23 前彙整量化與質化結果,缺陷回報對應模組 | — |
| 6 | 素材同意 | 受測者上傳的音訊或圖片取得使用同意,測試後依約定清除 | 僅使用平台提供的展示素材 |

* * *

# §7 整合驗收(全員)

```
1. 以學號註冊帳號並登入(或使用管理者配發的帳號)
     ↓
2. 管理員於 /nodes/ 或管理台開啟分享,機台 agent enable
     ↓
3. 於 /dashboard/ 確認設備狀態為「閒置可用」
     ↓
4. 上傳一批音訊與圖片
     ↓
5. 大螢幕與儀表板可見工作分別派給不同設備,GPU 使用率上升
     ↓
6. 關閉其中一台的分享 → 該檔案回到排隊,由另一台接手完成
     ↓
7. 下載逐字稿、字幕與放大後的圖片
     ↓
8. 於 /dashboard/ 確認當日用量已累計,並匯出 CSV
     ↓
9. 管理員開啟「接受租借」→ 使用者於 /workbench/ 建立任務環境 → 看到建置進度 → 取得連線資訊 → 進去執行 → 結束
     ↓
10. 檢視 AI 生成的使用報告
```

第 9 步須待機台端的租借容器與連線通道完成(§4.10);在此之前只驗收到申請進入佇列為止。

| 驗收項 | 條件 | 降級方案 |
|---|---|---|
| 派工與重試 | 重疊送件、回報失敗、失聯隔離、設備收回四種情境行為正確 | 以 `pytest` 結果佐證,實機補測 |
| GPU 實跑 | 成果由具 CUDA 的容器產生,`metrics.cuda_verified` 為 true | — |
| 設備收回 | 關閉分享後不再派新工作,進行中的工作完成後釋放;`stop --now` 數秒內停止容器並重新排隊 | — |
| 多機同時執行 | 兩個帳號送件時三台設備同時執行 | 兩台設備,於報告註明 |
| 對外部署 | 經 HTTPS tunnel 完成一次完整流程 | — |
| 用量與儀表板 | 執行後儀表板的狀態、使用率與當日用量正確,CSV 可匯出 | 以測試資料驗證彙整邏輯 |
| 工作環境 | 建立 → 自動建置(進度可見)→ 連線 → 到期回收全程正確 | 僅驗收平台端(建立、排隊、進度、配額),機台端列為待辦 |
| 任務目錄 | 規劃中的任務在前端標示「準備中」且無法送出 | — |
| 誠實標示 | 驗收表區分已驗證與待驗證,模擬素材有標示 | — |

* * *

# §8 風險與因應方案

| 風險 | 問題描述 | 因應方案 |
|---|---|---|
| 設備端信任 | 設備管理單位可能接觸設備處理中的檔案 | 明確告知使用者;試用使用公開或已同意的素材;檔案保存 30 天後自動清除(§5、§4.13) |
| 設備端偽造回報 | Agent 佐證無法遠端認證 | 限受管理的校內設備;成果異常可回報並重送 |
| GPU 環境差異 | 驅動、CUDA、WSL2 設定不一致導致 `prepare` 失敗 | `agent doctor` 先檢查;失敗機台不登錄,不影響平台 |
| 模型下載量大 | 首次 `prepare` 需數 GB 流量 | 提前於各機台完成,展示當天不需連外 |
| 設備數量不足 | 借不到三台 GPU | 以團隊筆電加一台 GPU 機台驗證流程,報告註明台數 |
| 對外部署設定 | tunnel、CSRF 或 DEBUG 設定錯誤 | 依 §3.4 設定,測試前實際演練 |
| 資料保存 | 使用者上傳內容的保存與清除未定 | 測試期間明訂保存期限,結束後清除 |
| 測試數據混雜 | 受測者共用帳號會混淆數據 | 每人個人帳號(§6.5) |
| 冒用學號註冊 | 學號為自行申報,可能被冒用或亂填 | 需要時關閉自行註冊或改為須核可;正式上線串接校內帳號(§4.11、§5) |
| 管理邀請碼外流 | 取得邀請碼即可註冊為管理員 | 使用長隨機字串、私下傳遞,團隊註冊完成後清空該設定(§4.11) |
| Migration 衝突 | 多人同時改模型 | 僅後端負責人產生 migration(§0 規範 6) |
| 證據被誤用 | 模擬測試被當成實機成果 | 驗收表與 §0 規範 8 |
| 租借容器濫用 | 容器內可自行操作,可能被用於非授權用途 | 限時、管理單位決定是否開放、保留操作紀錄;隔離參數未定前不對外開放(§5) |
| 租借通道未定 | 機台位於 NAT 後方,連線方式尚未確認 | 先完成平台端流程,通道方案確定前申請停留在排隊中(§4.10) |
| 任務目錄過度承諾 | 目錄列出的規劃中任務被誤認為可用 | 目錄以 `status` 標示,送出時由後端擋下,前端一律標註「準備中」 |
| 用量資料膨脹 | 取樣筆數隨設備與時間成長 | 每台每分鐘最多一筆,逾期自動清除,長期只保留每日彙整(§4.9) |

* * *

# §9 未來擴充方向

* **互動式租借的完整化** — 機台端容器與對外通道、資料保存策略、時段預約(平台端流程見 §4.10)
* **更多任務類型** — 完成目錄中規劃中的任務,並依課程需求持續擴充(例如影像去背、模型推論)
* **用量分析** — 由每日彙整推估尖峰時段與可節省的等待時間,供管理單位調整開放時段
* **收費與線上繳費** — 依使用分鐘扣點、成本回收(費率與繳費方式待校方確認);校外開放與身分審核
* **斷點續跑與跨機合併** — 訓練存檔定時回傳平台,接手設備從最近的存檔續跑;長工作分段處理
* **閒置時間預測** — 以 `NodeDailyUsage` 的歷史紀錄推薦送件時段
* **碳足跡統計** — 以可查證的電力碳排係數估算
* **帳號系統整合** — 串接學校既有帳號(取代目前自行申報的學號註冊,見 §4.11)

* * *

# §10 參考案例

| 案例 | 參考重點 |
|---|---|
| [Vast.ai](https://vast.ai) / [RunPod](https://www.runpod.io) / [Salad](https://salad.com) | 去中心化 GPU 市場的媒合模式 |
| [BOINC](https://boinc.berkeley.edu) | 志願提供閒置算力的分散式運算 |
| [國網中心 TWCC](https://www.twcc.ai) | 學術運算資源的使用與額度制度 |
| [faster-whisper](https://github.com/SYSTRAN/faster-whisper) / [Real-ESRGAN](https://github.com/xinntao/Real-ESRGAN) | 本專案採用的模型與授權(見 [THIRD_PARTY.md](THIRD_PARTY.md)) |

* * *

# 附錄 A:週次執行矩陣

| 週次 | 後端 / AI | Agent / 容器 | 前端 | 測試 / 整合 | 使用者測試 |
|---|---|---|---|---|---|
| **W1** 09/15–09/21 | 契約與派工協定(已完成) | 取得 GPU 機台,`doctor` 檢查 | 工作台與設備頁(已完成) | pytest 與 Compose 骨架 | 擬定測試計畫大綱 |
| **W2** 09/22–09/28 | AI 助理雛形 | `prepare` 通過自我測試 | 上傳體驗與開放時段設定 | Compose 實際啟動 | 設計受測任務與問卷 |
| **W3** 09/29–10/05 | AI 使用報告 | `pair` + `run` 實機接單 | AI 對話框 | §3.4 對外部署(10/5 檢查點) | 10/5 測試計畫定稿 |
| **W4** 10/06–10/12 | 管理者報表 | 兩種任務實跑成功 | 使用報告頁 | 三機派工與 benchmark,10/12 可測版本 | 招募與建立受測帳號 |
| **W5** 10/13–10/19 | 修正測試回報的缺陷 | 同左 | 同左 | 測試期間監控 | 執行使用者測試 |
| **W6** 10/20–10/26 | 10/23 起功能凍結 | 同左 | 同左 | 異常演練、驗收表更新 | 10/23 前完成數據整理 |
| **W7** 10/27–10/30 | 最終檢查 | 最終檢查 | 最終檢查 | 最終檢查 | 測試結果歸檔 |

* * *

# 附錄 B:AI coding assistant 使用方式

| 工作內容 | 提供的段落 |
|---|---|
| 實作後端 API | §4.1–§4.5 + §6.1 對應項目 |
| 實作 Agent 或容器 | §4.6 + §6.2 + §5 + [docs/architecture.md](docs/architecture.md) |
| 實作前端 | §4.2 + §4.3 + §4.8 + §6.3 對應項目 |
| 撰寫測試 | §4.3 + §4.4 + §4.5 + §7 |

**提示詞範例:**

> 以下是專案的介面契約(貼上 §4.1–§4.5),請實作 `core/ai_assistant.py` 的 `handle_ai_request()`,
> 以 function calling 判斷任務類型並呼叫既有的批次建立流程。
> **不得變更契約中任何欄位名稱或型別,也不得修改 `models.py`、`serializers.py` 與 `services.py`,
> 並確認 `pytest` 全數通過。**

最後一句為必要條件,否則模型可能自行變更欄位或派工邏輯,導致與其他模組的實作不一致。
