"""任務目錄與租借環境。須與後端 backend/core/profiles.py 一致(README §4.1)。

AVAILABLE_KINDS 之外的任務尚未建置容器,`prepare` 會拒絕;登記於此是為了讓機台端
與平台端的鍵值、模型版本保持同一份定義。
"""

PROFILES = {
    "asr": "whisper-small-v1",
    "upscale": "realesrgan-x2-v1",
    "sum": "cpu-sum-v1",
    "render": "blender-4.2-cycles-v1",
    "animate": "blender-4.2-frames-v1",
    "dataset": "datatools-v1",
    "train": "pytorch-2.7-train-v1",
}

AVAILABLE_KINDS = ["asr", "upscale", "sum"]

# 不使用 GPU 的任務(後端 TASKS 的 device="cpu");沒有獨立顯卡的設備以 --cpu 模式只準備這些任務
CPU_KINDS = ["sum"]

# 各任務的成果檔名,須與後端 TASKS 的 artifacts 一致
ARTIFACTS = {
    "asr": ["transcript.txt", "subtitles.srt"],
    "upscale": ["upscaled.png"],
    "sum": ["result.json", "execution-summary.txt", "metadata.json"],
}

# 互動式租借的映像(README §4.10);機台端啟動流程尚未實作
WORKSPACES = {
    "pytorch": "powershare/workspace-pytorch:2.7-cu128",
    "datasci": "powershare/workspace-datasci:1.0",
    "blender": "powershare/workspace-blender:4.2",
}
