"""CPU 流程驗證任務:讀取上傳的整數清單,輸出總和、執行摘要與中繼資料。不使用 GPU。

固定路徑與 GPU worker 相同:輸入 /input/source,輸出 /output。輸入格式錯誤時以非零狀態結束,
錯誤訊息寫到 stderr,由 Agent 讀取後回報平台。
"""
import json
import os
import platform
import re
import sys
import time
from pathlib import Path

OUT = Path('/output')
SOURCE = Path('/input/source')
PROFILE = 'cpu-sum-v1'
MAX_NUMBERS = 1_000_000


def stage(value):
    temporary = OUT / 'stage.tmp'
    temporary.write_text(json.dumps({'stage': value}), encoding='utf-8')
    temporary.replace(OUT / 'stage.json')


def parse(text):
    tokens = [token for token in re.split(r'[\s,]+', text.strip()) if token]
    if not tokens:
        sys.exit('檔案中沒有整數')
    if len(tokens) > MAX_NUMBERS:
        sys.exit(f'整數超過 {MAX_NUMBERS:,} 個')
    numbers = []
    for index, token in enumerate(tokens, 1):
        if not re.fullmatch(r'[+-]?\d{1,30}', token):
            sys.exit(f'第 {index} 個項目不是整數:{token[:30]}')
        numbers.append(int(token))
    return numbers


def main():
    stage('CPU 運算中')
    started = time.perf_counter()
    numbers = parse(SOURCE.read_bytes().decode('utf-8-sig', errors='replace'))
    total = sum(numbers)
    elapsed = time.perf_counter() - started

    result = {'count': len(numbers), 'sum': total, 'min': min(numbers), 'max': max(numbers)}
    (OUT / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    (OUT / 'execution-summary.txt').write_text(
        f'任務:整數加總(CPU 流程驗證,{PROFILE})\n'
        f'整數個數:{len(numbers):,}\n'
        f'總和:{total:,}\n'
        f'最小值:{min(numbers):,},最大值:{max(numbers):,}\n'
        f'計算時間:{elapsed * 1000:.2f} 毫秒\n'
        '執行裝置:CPU(容器無網路、唯讀根目錄,未使用 GPU)\n',
        encoding='utf-8',
    )
    metadata = {
        'profile': PROFILE, 'device': 'cpu', 'python': platform.python_version(),
        'machine': platform.machine(), 'cpu_count': os.cpu_count(), 'input_bytes': SOURCE.stat().st_size,
    }
    (OUT / 'metadata.json').write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding='utf-8')
    metrics = {
        'profile': PROFILE, 'cpu_verified': True, 'cpu_seconds': elapsed,
        'engine': 'Python ' + platform.python_version(), 'count': len(numbers),
        'timing': 'parse and sum wall time inside the container',
    }
    (OUT / 'metrics.json').write_text(json.dumps(metrics, ensure_ascii=False), encoding='utf-8')


if __name__ == '__main__':
    main()
