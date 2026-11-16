# Arşiv: `oracle-docker-1` (context builder v1, orijinal ölçüm)

Bu dizindeki sonuç dosyaları, FAZ 7A sırasında üretilen orijinal oracle ölçümünün
**değiştirilmemiş** kopyasıdır. Dosyalar çalışma dizininden byte düzeyinde kopyalanmıştır;
bütünlükleri `SHA256SUMS` ile doğrulanabilir (`sha256sum -c SHA256SUMS`). `.gitattributes`
bu dizin için satır sonu dönüşümünü kapatır.

## Provenance (olduğu gibi)

| Alan | Değer |
|---|---|
| `experiment_run_id` | `oracle-docker-1` |
| Yapılandırma | `experiments/configs/oracle-docker.yaml`, `config_sha256` = `6cd7688f95a06c4a7fd8a4d35def7afa49b83935d98ea391a5f0410cf22ee585` |
| Benchmark | `shpa-bench` 1.0.0, `7b50d1f3cb044193403291d85b38fc0a6cc4657476576d3f864144552bbd2241` |
| Kayıtlı git commit | `2405dc2589fdb8f03b01b0c666c023c1df3886b1` |
| `git_dirty` | **`True`** |
| Zaman (UTC) | 2026-11-15 19:56:19 → 20:09:29 |
| Test ortamı | Docker, `self-healing-test-runner:py3.13` (`sha256:6473efb1…`) |
| Sonuç | E2E RSR (desteklenen) 45/49 = 0,918 (her iki format) |

## Önemli not: kirli çalışma ağacı

Ölçüm, FAZ 6 commit'i (`2405dc2`) üzerinde **henüz commit edilmemiş FAZ 7A kodu** ile
yapılmıştır. Bu kod daha sonra `33e03eb` olarak commit edilmiştir; ancak ölçüm anındaki kodun
`33e03eb` ile byte düzeyinde aynı olduğu **kanıtlanamaz** (ölçümden sonra lint/biçim düzeltmeleri
yapılmıştır). Bu nedenle:

- Bu sonuçlar temiz bir commit üzerinde üretilmiş gibi gösterilmez ve değiştirilmez.
- Temiz `33e03eb` (yerel etiket `context-v1`) üzerinde ayrı kimlikli bir doğrulama çalışması
  (`oracle-docker-v1-confirm`) yapılmıştır; bkz. `../oracle-docker-v1-confirm/`.

## Arşive alınmayanlar

- `experiment.db` (1,4 MB SQLite; tüm alanlar CSV/JSONL dosyalarında mevcuttur)
- `runs/` (11 MB, deneme başına ham çalışma dizinleri)
