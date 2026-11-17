# Host resource sampler for LLM experiments (Windows PowerShell 5.1).
#
# One JSON object per line, every -IntervalMs (default 1000 ms, measured from the start of the
# previous sample; the sampling work itself takes ~0.5 s) until -StopFile exists or -MaxSeconds:
#   ts                  UTC timestamp (ISO 8601)
#   ollama              per Ollama process: the API server (ollama.exe) and the model runner it
#                       starts (llama-server.exe in Ollama 0.40; "ollama app" tray excluded):
#                       pid, name, cpu_s (cumulative processor time), working_set, private_bytes
#   mem_available_kb    available physical memory (perf counter Memory\Available MBytes)
#   mem_total_kb        physical memory (Win32_OperatingSystem, read once)
#   commit_bytes / commit_limit_bytes   committed memory and the commit limit (RAM + page file)
#   pagefile_usage_mib  current page-file usage (Win32_PageFileUsage, all page files)
#   pages_input_per_s   hard page faults read from disk per second (Memory\Pages Input/sec)
#   pages_per_s         pages read from + written to disk per second (Memory\Pages/sec)
#   gpu                 nvidia-smi: memory_used_mib, memory_total_mib, utilization_pct
#   sample_ms           how long this sample took to collect
#
# Swap on Windows = the page file: its usage and the paging rates above are measured; how much
# of a particular process is paged out is NOT measured. Measurement only: the sampler never
# talks to the model or the experiment. Unreadable values are written as null, never estimated.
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
$session = New-CimSession
$os = Get-CimInstance -CimSession $session Win32_OperatingSystem -ErrorAction SilentlyContinue
$totalKb = if ($os) { [int64]$os.TotalVisibleMemorySize } else { $null }
$started = Get-Date
$clock = [System.Diagnostics.Stopwatch]::StartNew()
$writer = New-Object System.IO.StreamWriter($Out, $true, (New-Object System.Text.UTF8Encoding($false)))
$writer.AutoFlush = $true
try {
    while (-not (Test-Path $StopFile) -and ((Get-Date) - $started).TotalSeconds -lt $MaxSeconds) {
        $tick = $clock.ElapsedMilliseconds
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
        $mem = Get-CimInstance -CimSession $session Win32_PerfFormattedData_PerfOS_Memory -ErrorAction SilentlyContinue
        $pagefile = $null
        $pf = @(Get-CimInstance -CimSession $session Win32_PageFileUsage -ErrorAction SilentlyContinue)
        if ($pf.Count -gt 0) { $pagefile = [int64](($pf | Measure-Object -Property CurrentUsage -Sum).Sum) }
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
            ts                 = $ts
            ollama             = $procs
            mem_available_kb   = if ($mem) { [int64]$mem.AvailableMBytes * 1024 } else { $null }
            mem_total_kb       = $totalKb
            commit_bytes       = if ($mem) { [int64]$mem.CommittedBytes } else { $null }
            commit_limit_bytes = if ($mem) { [int64]$mem.CommitLimit } else { $null }
            pagefile_usage_mib = $pagefile
            pages_input_per_s  = if ($mem) { [int64]$mem.PagesInputPersec } else { $null }
            pages_per_s        = if ($mem) { [int64]$mem.PagesPersec } else { $null }
            gpu                = $gpu
            sample_ms          = $clock.ElapsedMilliseconds - $tick
        }
        $writer.WriteLine((ConvertTo-Json $sample -Compress -Depth 4))
        $wait = $IntervalMs - ($clock.ElapsedMilliseconds - $tick)
        if ($wait -gt 0) { Start-Sleep -Milliseconds $wait }
    }
}
finally {
    $writer.Close()
    Remove-CimSession $session -ErrorAction SilentlyContinue
}
