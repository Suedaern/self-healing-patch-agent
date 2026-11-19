# faz8c1c-reliability-1: FAZ 8C-1C deterministik geliştirme değerlendirmesi

- **Belge:** `docs/faz8c1c-reliability.md`.
- **Üreten betik:** `scripts/reliability_eval.py`.
- **Yapılmayanlar:** LLM çağrısı, test çalıştırması veya onarım denemesi yok.
- **Arşiv erişimi:** arşiv `mode=ro&immutable=1` ile salt okunur açıldı. Arşivde ve
  benchmark'larda hiçbir dosya değişmedi.
- **Uyarı:** FAZ 8B vakaları daha önce incelendi; bu bir **geliştirme ölçümüdür**, bağımsız
  doğrulama değildir.

## İçerik

| Dosya | Açıklama |
|---|---|
| `budget.json` | Vaka bazında analiz istemi (SHPA-v1, v2-B, v2-C) ve patch istemi token ölçümleri, azaltma adımları, kritik satırlar |
| `analysis_validation.json` | Arşivdeki her ilk ham analiz çıktısı: analysis-validation-v1 ve v2 kararları, FAZ 8C-0 elle verilmiş kod |
| `patch_replay.json`, `patch_replay.csv` | Arşivdeki her patch önerisinin exact-v1 ve safe-v2 ile yeniden uygulanması |
| `summary.json` | Bütün özet sayılar |
| `SHA256SUMS` | Bu dizindeki dosyaların SHA-256 değerleri |

## Girdiler

- **Benchmark'lar:** `benchmark/validation-v1` (12 desteklenen vaka, 11'inde bağlam oluşuyor)
  ve `benchmark/v1` (49 desteklenen vaka).
- **FAZ 8B arşivi:** `experiment.db`, `patch_diagnostics.jsonl`. Ayrıca FAZ 8C-0
  denetiminde SHA-256 ile listelenen çalışma artefaktları: analiz istemleri, ham çıktılar ve
  patch istemleri.
- **Tokenizer:** yerelde kurulu `qwen2.5:3b-instruct-q4_K_M` GGUF dosyası, salt okunur. Yolu
  kaydedilmez; yalnızca sözlük karması (`summary.json`) kaydedilir.

Bütün sayılar deterministiktir.

## Yeniden üretim

```text
python scripts/reliability_eval.py --tokenizer-gguf <yerel Qwen2.5 GGUF> --out <dizin>
```
