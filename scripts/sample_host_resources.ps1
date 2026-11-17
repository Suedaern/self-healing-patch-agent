# Host resource sampler for LLM experiments (Windows PowerShell 5.1).
#
# Writes one JSON object per line every -IntervalMs until -StopFile exists (or -MaxSeconds):
#   ts           UTC timestamp (ISO 8601)
#   ollama       per Ollama process: the API server (ollama.exe) and the model runner it starts
#                (llama-server.exe in Ollama 0.40; "ollama app" tray excluded):
#                pid, name, cpu_s (cumulative processor time), working_set, private_bytes
#   mem_free_kb / mem_total_kb   system physical memory (Win32_OperatingSystem)
#   gpu          nvidia-smi: memory_used_mib, memory_total_mib, utilization_pct (null if absent)
#
# Measurement only: it never talks to the model or the experiment. Values that cannot be read
# are written as null, never estimated. The sampler itself costs a little CPU (one nvidia-smi
# call per sample); this is reported with the results.
#
# Usage:
#   powershell -File scripts/sample_host_resources.ps1 -Out data/x/host.jsonl -StopFile data/x/stop
param(
    [Parameter(Mandatory = $true)][string]$Out,
    [Parameter(Mandatory = $true)][string]$StopFile,
    [int]$IntervalMs = 1000,
    [int]$MaxSeconds = 14400
)
$ErrorActionPreference = 'Continue'
$smi = (Get-Command nvidia-smi -ErrorAction SilentlyContinue)
$started = Get-Date
$writer = New-Object System.IO.StreamWriter($Out, $true, (New-Object System.Text.UTF8Encoding($false)))
$writer.AutoFlush = $true
try {
    while (-not (Test-Path $StopFile) -and ((Get-Date) - $started).TotalSeconds -lt $MaxSeconds) {
        $ts = (Get-Date).ToUniversalTime().ToString('o')
        $procs = @()
        # ollama.exe = API server; llama-server.exe = the model runner it starts (Ollama 0.40).
        foreach ($p in (Get-Process -Name ollama, llama-server, ollama_llama_server -ErrorAction SilentlyContinue)) {
            $cpu = $null
            try { $cpu = $p.TotalProcessorTime.TotalSeconds } catch { $cpu = $null }
            $procs += [ordered]@{
                pid           = $p.Id
                name          = $p.ProcessName
                cpu_s         = $cpu
                working_set   = $p.WorkingSet64
                private_bytes = $p.PrivateMemorySize64
            }
        }
        $os = Get-CimInstance Win32_OperatingSystem -ErrorAction SilentlyContinue
        $gpu = $null
        if ($smi) {
            $line = & nvidia-smi --query-gpu=memory.used,memory.total,utilization.gpu --format=csv,noheader,nounits 2>$null
            if ($line) {
                $parts = ($line | Select-Object -First 1).Split(',') | ForEach-Object { $_.Trim() }
                $gpu = [ordered]@{
                    memory_used_mib  = [int]$parts[0]
                    memory_total_mib = [int]$parts[1]
                    utilization_pct  = [int]$parts[2]
                }
            }
        }
        $sample = [ordered]@{
            ts           = $ts
            ollama       = $procs
            mem_free_kb  = if ($os) { [int64]$os.FreePhysicalMemory } else { $null }
            mem_total_kb = if ($os) { [int64]$os.TotalVisibleMemorySize } else { $null }
            gpu          = $gpu
        }
        $writer.WriteLine((ConvertTo-Json $sample -Compress -Depth 4))
        Start-Sleep -Milliseconds $IntervalMs
    }
}
finally {
    $writer.Close()
}
