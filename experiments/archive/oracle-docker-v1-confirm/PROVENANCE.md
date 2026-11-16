# Arşiv: `oracle-docker-v1-confirm` (context builder v1, temiz commit doğrulaması)

Orijinal v1 ölçümü (`../oracle-docker-v1/`) kirli çalışma ağacında yapıldığı için, aynı
yapılandırma temiz commit üzerinde **ayrı deney kimliğiyle** yeniden çalıştırılmıştır. Orijinal
sonuçlar değiştirilmemiştir. Dosyalar çıktı dizininden byte düzeyinde kopyalanmıştır
(`SHA256SUMS`).

| Alan | Değer |
|---|---|
| `experiment_run_id` | `oracle-docker-v1-confirm` |
| Yapılandırma | `experiments/configs/oracle-docker.yaml` (değiştirilmeden), `config_sha256` = `6cd7688f95a06c4a7fd8a4d35def7afa49b83935d98ea391a5f0410cf22ee585` |
| Benchmark | `shpa-bench` 1.0.0, `7b50d1f3cb044193403291d85b38fc0a6cc4657476576d3f864144552bbd2241` |
| Git commit | `33e03eb968c83e93c728d02486da31923913e79f` (yerel etiket `context-v1`) |
| `git_dirty` | `False` |
| Çalıştırma | Ayrı `git worktree` (etiketten, temiz), `PYTHONPATH` worktree köküne ayarlı |
| Zaman (UTC) | 2026-11-16 03:12:23 → 03:25:01 |
| Test ortamı | Docker, `self-healing-test-runner:py3.13` (aynı imaj) |
| Sistem sürümü | context builder v1, classifier v1, `analysis-v1` + `patch-v2` prompt'ları |

## Sonuç

- E2E RSR (desteklenen): 45/49 = 0,918 (`block_replacement` ve `unified_diff`); vaka-kümeli
  bootstrap %95 GA [0,837; 0,980]. Strict RSR 1,0. Kapsam dışı 5/5 kabul edilebilir.
- 108 birimin (vaka × format) **108'inde de** sonuç sınıfı orijinal ölçümle aynıdır.
  Onarılamayan desteklenen vakalar yine `ast-04`, `ast-06`, `ast-07`, `dep-06`.

## Arşive alınmayanlar

`experiment.db` ve ham `runs/` dizini (tüm alanlar CSV/JSONL dosyalarında mevcuttur).
