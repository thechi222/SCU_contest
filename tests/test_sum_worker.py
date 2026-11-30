"""CPU 流程驗證任務 workers/sum_worker.py 的測試:直接在本機執行,不需要 Docker。"""

import importlib.util
import json
from pathlib import Path

import pytest

WORKER = Path(__file__).resolve().parents[1] / "workers" / "sum_worker.py"


@pytest.fixture
def worker(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("sum_worker", WORKER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    out = tmp_path / "output"
    out.mkdir()
    monkeypatch.setattr(module, "OUT", out)
    monkeypatch.setattr(module, "SOURCE", tmp_path / "source")
    return module


def test_self_test_numbers_sum_to_523776(worker):
    worker.SOURCE.write_text("\n".join(str(n) for n in range(1024)), encoding="utf-8")

    worker.main()

    result = json.loads((worker.OUT / "result.json").read_text("utf-8"))
    assert result == {"count": 1024, "sum": 523776, "min": 0, "max": 1023}
    metrics = json.loads((worker.OUT / "metrics.json").read_text("utf-8"))
    assert metrics["profile"] == "cpu-sum-v1" and metrics["cpu_verified"] is True
    assert "523,776" in (worker.OUT / "execution-summary.txt").read_text("utf-8")
    assert json.loads((worker.OUT / "metadata.json").read_text("utf-8"))["device"] == "cpu"


def test_accepts_commas_spaces_and_signs(worker):
    worker.SOURCE.write_text("﻿1, 2 3\n-4,+5", encoding="utf-8")

    worker.main()

    assert json.loads((worker.OUT / "result.json").read_text("utf-8"))["sum"] == 7


@pytest.mark.parametrize("text", ["", "1, 2, x", "1.5"])
def test_rejects_non_integer_input(worker, text):
    worker.SOURCE.write_text(text, encoding="utf-8")

    with pytest.raises(SystemExit) as stop:
        worker.main()

    assert stop.value.code   # 非零結束並帶錯誤訊息,Agent 會把訊息回報平台
    assert not (worker.OUT / "metrics.json").exists()
