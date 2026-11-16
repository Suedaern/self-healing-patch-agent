# Arşiv: `strategy-ablation-v1-1` (üç stratejili ana deney, FAZ 7C-2)

Bu arşiv, RQ2 ana deneyinin kaydıdır. Deney, önceden dondurulmuş plana göre çalıştırılmıştır.

- **Kapsam:** 49 vaka × 3 strateji × 3 tekrar = 441 deneme.
- **Stratejiler:**
  - A `single`: tek deneme.
  - B `retry_no_feedback`: 3 denemelik bütçe, nötr tekrar bildirimi `retry-neutral-v1`.
  - C `retry_with_feedback`: 3 denemelik bütçe, `patch-v2` test geri bildirimi.
- **Plan:** `frozen_plan/` dizini, `experiments/plans/strategy-ablation-v1/` içeriğinin bayt
  düzeyinde kopyasıdır. Yerel etiket: `strategy-ablation-v1-plan`.
- **Analiz planı:** `docs/experimental-protocol.md` §12.7 ve §12.12.
- **Kopyalama:** ham dosyalar `data/benchmarks/strategy-ablation-v1-1/` altından bayt düzeyinde
  kopyalanmıştır. `experiment.db-wal` kopyalama anında 0 bayttı, yani veritabanı eksiksizdir.
- **Dahil edilmeyenler:** `runs/` dizini (çalışma alanları, depolar, tam prompt artefaktları).
- **Türetilmiş dosyalar:** deney bittikten sonra salt okunur betiklerle üretilmiştir. Betikler
  `analysis_scripts/` altındadır.
  - `supplementary_analysis.json`: maliyet, dilim, önbellek durumu, tekrar değişkenliği,
    sonradan eklenen 4 vaka hariç duyarlılık analizi, Strict RSR ve ilk deneme için eşleştirilmiş
    karşılaştırmalar, etki büyüklükleri.
  - `case_outcomes.csv`: vaka × strateji × tekrar sonuçları (`V` doğrulandı, `-` başarısız).
  - `integrity_checks.json`: tamamlanma ve sıra denetimi.
- **Bütünlük:** tüm dosyalar `SHA256SUMS` ile korunur.

| Alan | Değer |
|---|---|
| `experiment_run_id` | `strategy-ablation-v1-1` |
| Yapılandırma | `config.yaml` (= `experiments/configs/strategy-ablation-v1.yaml`), `config_sha256` = `1f0defde86d5bb5762706a219392183c9dc3c6d83682fbce823f36008e9513c1` |
| Benchmark | `shpa-bench` 1.0.0, `7b50d1f3cb044193403291d85b38fc0a6cc4657476576d3f864144552bbd2241` |
| Git commit | `75f28d95afd0e67d7cd9a2e762778e4ff7db0f5d`, `git_dirty` = `False` |
| Sistem sürümü | context builder v2, classifier v1, `analysis-v1` (`0c99ba14…`), `patch-v2` (`785cf041…`), `attempt-feedback-v1`, `retry-neutral-v1` (`a767fe3c…`), `patch-diag-v1` |
| Model | `qwen2.5:3b-instruct-q4_K_M`, digest `357c53fb659c5076de1d65ccb0b397446227b71a42be9d1603d46168015c9e4b` (441 kayıtta aynı); temperature 0; seed tekrara göre 42 / 43 / 44; num_ctx 8192; max_output_tokens 2048; timeout 600 s |
| Ollama | 0.40.15, `http://127.0.0.1:11434`, `llm_connection: per_request`, `llm_reset: none`; bağlantı ölçümü: taze bağlantı medyanı 1,2 ms |
| Docker | 29.9.2, `self-healing-test-runner:py3.13`, `sha256:6473efb1a24c0babb89a3adb79168716e858fddad2cc998a39567104de976b45` |
| Donanım | Intel64 Family 6 Model 165, 8 mantıksal çekirdek, 15,9 GiB RAM, NVIDIA GeForce GTX 1650 (4 GiB) |
| Sıra | `interleaved-v1`, `order_seed` 20261116, `min_case_gap` 3. `schedule_sha256` = `28e611b739dd47986f92919ac33b18436c54a89d5098b75ae106639553e5cc64`; planlanan ve gerçek sıra aynı (`executions.csv`) |
| Zaman (UTC) | 2026-11-16 16:18:26 → 20:04:20 (13 554 s); ısınma 4,5 s (yükleme 4,0 s) |
| Kesinti / resume | Yok. 441/441 `COMPLETED`, tek oturum, her deneme bir kez yürütüldü |
| PR / GitHub | `.env` yok, PR yayınlama kapalı |

## Sonuç özeti

Çıkarım birimi vakadır: 3 tekrarın ortalaması alınır, 49 vaka üzerinden hesaplanır.

| Strateji | E2E RSR | Strict RSR | İlk deneme başarısı | Ortalama deneme süresi |
|---|---|---|---|---|
| A `single` | 44/147 (0,299) | 44/144 (0,306) | 44 | 23,3 s |
| B `retry_no_feedback` | 55/147 (0,374) | 55/144 (0,382) | 43 | 31,1 s |
| C `retry_with_feedback` | 48/147 (0,327) | 48/146 (0,329) | 39 | 37,7 s |

Önceden kayıtlı karşılaştırmalar (E2E, vaka düzeyinde eşleştirilmiş; Holm düzeltmesi iki birincil
karşılaştırma üzerinde):

| Karşılaştırma | Fark | %95 GA (vaka kümesi bootstrap) | p (işaret çevirme) | p (Holm) |
|---|---|---|---|---|
| B − A | +0,075 | [0,020; 0,136] | 0,027 | 0,055 |
| C − B | −0,048 | [−0,116; 0,014] | 0,221 | 0,221 |
| C − A (ikincil) | +0,027 | [−0,048; 0,102] | 0,629 | — |

## Bilinen ölçüm boşlukları ve olaylar

- **Başarısız LLM çağrıları:** 6 çağrı başarısız oldu; hiçbiri altyapı hatası değildir.
  - 4 çağrı Ollama HTTP 500 döndü ("prediction aborted, token repeat limit reached"). Bunlar
    `mnf-03` A#0, A#2, C#1 ve `nam-02` B#1 denemeleridir. İstemci bir kez yeniden denedi ve aynı
    sonuç alındı; deneme `provider_error` olarak bitti.
  - 2 çağrı `num_predict` 2048 sınırında kesildi (`imp-07` B#1 ve B#2): `output_truncated`.
  - Protokol gereği bu denemeler tekrar çalıştırılmamış, model sonucu olarak sayılmıştır.
- **cgroup:** test kayıtlarında cgroup değeri, pytest'in çalışmadığı 62 baseline ve 38
  `INSTALL_FAILED` kaydında boştur. Docker stats değerleri boştur (`null`).
- **LLM süreci CPU'su:** ölçülmüyor.
- **Ollama önbelleği:** doğrudan ölçülmüyor; çağrı başına `prompt_eval` süresinden çıkarılıyor.
  Bu deneyde tam önek önbelleği çıkarımı yapılan analiz çağrısı yoktur (0/441).
