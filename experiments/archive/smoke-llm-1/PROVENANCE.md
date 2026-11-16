# Arşiv: `smoke-llm-1` (gerçek LLM altyapı smoke testi, Onay B)

**Bu bir altyapı smoke testidir, ana deney değildir.** 8 deneme (7 desteklenen vaka + 1 kapsam
dışı vaka, tek tekrar) istatistiksel genelleme için yetersizdir; buradaki oranlar yalnızca
gerçek model yolunun uçtan uca çalıştığını gösterir. Dosyalar `data/benchmarks/smoke-llm-1/`
çıktısından byte düzeyinde kopyalanmıştır (`SHA256SUMS`); `experiment.db` reddedilen
denemelerin doğrulama hatalarını ve test çıktılarını içerdiği için arşive eklenmiştir.

| Alan | Değer |
|---|---|
| `experiment_run_id` | `smoke-llm-1` |
| Yapılandırma | `experiments/configs/smoke-llm.yaml`, `config_sha256` = `1d9c1c6315f5260d6848de390b85c17e7c6648a687bbbd039b8df30efeed2a37` |
| Benchmark | `shpa-bench` 1.0.0, `7b50d1f3cb044193403291d85b38fc0a6cc4657476576d3f864144552bbd2241` |
| Git commit | `19b98760cc919575076d13ccf71a5aa1bece54ff` |
| `git_dirty` | `False` |
| Sistem sürümü | context builder **v2**, classifier v1, `analysis-v1`, `patch-v2` |
| Model | `qwen2.5:3b-instruct-q4_K_M`, digest `357c53fb659c5076de1d65ccb0b397446227b71a42be9d1603d46168015c9e4b` |
| Model ayarları | temperature 0.0, seed 42, num_ctx 8192, max_output_tokens 2048, timeout 600 s |
| Strateji | `feedback` (en fazla 3 patch denemesi), `block_replacement`, 1 tekrar |
| Ollama | 0.40.15 |
| Test ortamı | Docker 29.9.2, `self-healing-test-runner:py3.13` (`sha256:6473efb1…`), ağ kapalı, 1 GB / 1 CPU |
| Donanım | Intel 8 çekirdek, 16 GB RAM, NVIDIA GeForce GTX 1650 4 GB |
| Zaman (UTC) | 2026-11-16 08:57:32 → 09:03:31 (359,1 s; ısınma dahil) |
| PR / GitHub | PR yayınlama kapalı (`pull_requests="off"`), `pull_request_operations` tablosu boş |

## Sonuç (özet)

| case_id | kategori | durum | deneme | süre (s) | başarısızlık nedeni |
|---|---|---|---|---|---|
| syn-01-missing-colon | SYNTAX_ERROR | FAILED_MAX_ATTEMPTS | 3 | 52,9 | 3× `no_op_change` (ikinci değişiklik eskiyle aynı) |
| imp-01-renamed-function | IMPORT_ERROR | FAILED_MAX_ATTEMPTS | 3 | 55,6 | 3× `block_not_found` |
| mnf-02-module-renamed | MODULE_NOT_FOUND | FAILED_MAX_ATTEMPTS | 3 | 56,8 | 2 patch uygulandı, testler `COLLECTION_ERROR`; 3. deneme `duplicate_patch` |
| att-02-instance-attribute-typo | ATTRIBUTE_ERROR | FAILED_MAX_ATTEMPTS | 3 | 47,7 | 3× `block_not_found` |
| nam-06-renamed-helper | NAME_ERROR | VERIFIED | 1 | 32,8 | — |
| ast-05-integer-division | PYTEST_ASSERTION_FAILURE | FAILED_MAX_ATTEMPTS | 3 | 71,0 | 1. patch testi geçmedi; 2. `test_file_forbidden`; 3. `duplicate_patch` |
| dep-01-conflicting-pins | DEPENDENCY_CONFLICT | VERIFIED | 1 | 26,1 | — |
| uns-02-type-error | UNKNOWN (kapsam dışı) | UNSUPPORTED_BY_CLASSIFIER | 0 | 2,6 | beklenen davranış (LLM çağrılmadı) |

- Strict RSR = E2E RSR = First-Attempt SR = 2/7 = 0,286 (vaka-kümeli bootstrap %95 GA [0,000; 0,571]).
- Patch Generation Rate 17/17 = 1,000; Patch Application Rate 5/17 = 0,294; regresyon 0.
- LLM zaman aşımı, kurulum zaman aşımı, test zaman aşımı ve altyapı hatası: 0.
- Kapsam dışı vaka kabul edilebilir şekilde sonuçlandı (1/1).

## Bilinen ölçüm boşlukları

- Test konteynerinin CPU/RAM tepe değerleri tüm denemelerde `null` (testler ~1,4 s sürdü;
  `docker stats` örneği alınamadı). Uydurulmadı.
- LLM sürecinin CPU kullanımı ölçülmüyor (`unavailable`).
- Reddedilen patch'lerin ham önerisi (`old_block`) saklanmıyor; yalnızca ret kodu ve ayrıntısı
  var. Bu nedenle `block_not_found` vakalarının kesin kök nedeni arşivden doğrulanamaz.
- Geri bildirim metninin kendisi değil, yalnızca uzunluğu (`feedback_chars`) saklanıyor.
