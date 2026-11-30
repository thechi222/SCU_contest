import os
import platform
import subprocess
import uuid
from pathlib import Path
import psutil
try:
    import pynvml as nv
except ImportError:   # 沒有獨立顯卡的設備(--cpu 模式)可不安裝 nvidia-ml-py
    nv = None

def gpu(index=0):
    if nv is None:
        raise RuntimeError('未安裝 nvidia-ml-py，無法讀取 GPU；沒有獨立顯卡的設備請加上 --cpu')
    nv.nvmlInit()
    handle = nv.nvmlDeviceGetHandleByIndex(index)
    def decode(value):
        return value.decode() if isinstance(value,bytes) else value
    return {'gpu_uuid':decode(nv.nvmlDeviceGetUUID(handle)),
            'gpu_name':decode(nv.nvmlDeviceGetName(handle)),
            'memory_mb':int(nv.nvmlDeviceGetMemoryInfo(handle).total/1024**2),
            'driver':decode(nv.nvmlSystemGetDriverVersion()),'os':platform.platform()}

def cpu(directory):
    """沒有獨立顯卡的設備。識別碼存在 Agent 資料夾,同一個 --dir 重啟後不變;記憶體用系統記憶體。"""
    id_file = Path(directory) / 'cpu_id'
    if not id_file.exists():
        id_file.write_text(uuid.uuid4().hex, encoding='utf-8')
    name = platform.processor() or platform.machine() or 'CPU'
    return {'gpu_uuid':'CPU-'+id_file.read_text('utf-8').strip(),'gpu_name':('CPU '+name)[:120],
            'memory_mb':int(psutil.virtual_memory().total/1024**2),'driver':'cpu','os':platform.platform(),
            'cpu_count':os.cpu_count()}

def cpu_telemetry():
    battery=psutil.sensors_battery()
    return {'cpu_utilization':psutil.cpu_percent(interval=None),'on_ac':battery.power_plugged if battery else None}

def telemetry(index=0):
    result = {}
    if nv is None:
        return result
    try:
        nv.nvmlInit(); handle = nv.nvmlDeviceGetHandleByIndex(index)
        for key, read in {
            'gpu_utilization':lambda: nv.nvmlDeviceGetUtilizationRates(handle).gpu,
            'memory_used_mb':lambda: nv.nvmlDeviceGetMemoryInfo(handle).used/1024**2,
            'memory_free_mb':lambda: nv.nvmlDeviceGetMemoryInfo(handle).free/1024**2,
            'temperature_c':lambda: nv.nvmlDeviceGetTemperature(handle,nv.NVML_TEMPERATURE_GPU),
            'power_w':lambda: nv.nvmlDeviceGetPowerUsage(handle)/1000,
        }.items():
            try: result[key]=read()
            except nv.NVMLError: result[key]=None
    except nv.NVMLError:
        pass
    battery=psutil.sensors_battery()
    result['on_ac']=battery.power_plugged if battery else None
    return result

def docker(args, timeout=20, check=True):
    return subprocess.run(['docker',*args],capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=timeout,check=check,
                          creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
