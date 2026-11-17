# Arşiv: `model-pilot-7b-v1-1` (7B donanım uygunluk pilotu, FAZ 7D-0)

- **Amaç:** Qwen2.5-7B'nin bu makinede kararlı çalışıp çalışmadığını ve maliyetini ölçmek.
  **Başarı oranı karşılaştırması değildir:** 6 deneme, tek tekrar.
- **Kapsam:** 6 vaka × `qwen2.5:7b-instruct-q4_K_M` × `retry_no_feedback` × 1 tekrar.
- **Vaka seçimi:** sonuçlardan bağımsız, önceden commit edilmiş kural (`frozen_plan/`, commit
  `7d1aae6`).
- **Yapılandırma:** model ve vaka listesi dışında `strategy-ablation-v1` ile aynıdır.
- **Kopyalama:** ham dosyalar `data/benchmarks/model-pilot-7b-v1-1/` altından bayt düzeyinde
  kopyalandı; `runs/` dizini dahil değildir.
- **Kaynak ölçümü:** `host/` dizini `scripts/sample_host_resources.ps1` çıktısıdır.
- **Türetilmiş dosyalar:** `pilot_analysis.json` (`analysis_scripts/`) ve `host/host_summary.json`
  (`scripts/summarize_host_samples.py`).

| Alan | Değer |
|---|---|
| Git commit | `7d1aae62027d8a2983e4888b215bc79bb9d9a51a`, `git_dirty` = `False` (deney başında); `config_sha256` `6e2347c2…` |
| Model | `qwen2.5:7b-instruct-q4_K_M`, digest `845dbda0ea48ed749caafd9e6037047aa19acfcfd82e704d7ca97d631a0b697e`; temperature 0, seed 42, num_ctx 8192, max_output_tokens 2048, timeout 600 s |
| Sıra | `schedule_sha256` `5bd81d63…`; planlanan ve gerçek sıra aynı |
| Zaman (UTC) | 2026-11-17 05:35:57 → 05:50:29 (871,6 s); ısınma 12,1 s (yükleme 10,4 s) |
| Sonuç | 6/6 `COMPLETED`; başarısız LLM çağrısı 0; zaman aşımı 0; HTTP yeniden deneme uyarısı 0 |
| Ollama çalıştırıcısı | `llama-server.exe`: `-c 8192 -np 1 --flash-attn auto -b 512 -ub 512` (`host/runner_command_line.json`; kullanıcı yolu maskelendi) |

**Deney sırasında yapılan değişiklik:** deney temiz bir ağaçla başladı. Pilot sürerken yalnızca
deney dışındaki örnekleyici betiği (`scripts/sample_host_resources.ps1`) değiştirildi; amaç
`llama-server` sürecini de ölçmekti. Değişiklik sonraki commit'tedir. Deney kodu, yapılandırma
ve prompt'lar değişmedi.

## Kaynak ölçümünde bilinen boşluk

- **Kaçırılan süreç:** örnekleyici ilk başlatıldığında yalnızca `ollama.exe` sürecini izliyordu.
  Model çalıştırıcısı `llama-server.exe` ayrı bir süreçtir.
- **Yeniden başlatma:** örnekleyici 05:37:52'de düzeltilip yeniden başlatıldı.
- **Etkisi:** 0. denemenin (`mnf-05`) ve tüm çalıştırmanın `host_summary.json` içindeki
  `ollama_cpu_*` değerleri **geçersizdir**. O ana kadar biriken çalıştırıcı CPU'su (yükleme
  dahil) pencereye yazılmıştır.
- **Geçerli değerler:**
  - çalıştırma düzeyinde `host/host_run_window.json` (05:37:52'den sonra);
  - deneme düzeyinde 1–5. denemeler.
- **Etkilenmeyenler:** bellek, GPU ve `/api/ps` değerleri.
