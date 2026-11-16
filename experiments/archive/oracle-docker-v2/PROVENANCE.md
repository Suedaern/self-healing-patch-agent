# Arşiv: `oracle-docker-v2` (context builder v2)

Bağlam oluşturucu v2 ile oracle tavanı. v1 ölçümleriyle aynı benchmark, aynı Docker imajı, aynı
test zaman aşımı ve aynı değerlendirme ölçütleri kullanıldı; yalnızca sistem sürümü
(`context_builder: v2`) ve yapılandırma adı farklıdır. Dosyalar byte düzeyinde kopyalanmıştır
(`SHA256SUMS`).

| Alan | Değer |
|---|---|
| `experiment_run_id` | `oracle-docker-v2` |
| Yapılandırma | `experiments/configs/oracle-docker-v2.yaml`, `config_sha256` = `0d470d7ea4c30109bdd5eba718350db74bae167b653ce5231f1d0dbfe1024b8a` |
| Benchmark | `shpa-bench` 1.0.0, `7b50d1f3cb044193403291d85b38fc0a6cc4657476576d3f864144552bbd2241` |
| Git commit | `be79fa84d4e5828b84bd3134a97d3ab4709e2c53` |
| `git_dirty` | `False` |
| Sistem sürümü | context builder **v2**, classifier v1, `patch-v2` |
| Zaman (UTC) | 2026-11-16 03:50:46 → 04:03:56 (790 s) |
| Test ortamı | Docker, `self-healing-test-runner:py3.13` (aynı imaj) |

## Sonuç

- E2E RSR (desteklenen): **49/49 = 1,000** (`block_replacement` ve `unified_diff`); Strict RSR
  1,000; kapsam dışı 5/5 kabul edilebilir (v1 ile aynı sonuç sınıfları).
- v1 doğrulama çalışmasına göre değişen birimler yalnızca `ast-04`, `ast-06`, `ast-07`
  (kural R1) ve `dep-06` (kural R3): `UNSUPPORTED_BY_MODEL` → `VERIFIED`; kötüleşen birim yok.
  Eşleştirilmiş karşılaştırma: `../comparison-v1-confirm-vs-v2/`.
- **Post-hoc:** v2 kuralları bu dört vaka incelenerek tasarlanmıştır; sonuç bir pipeline
  doğrulamasıdır, bağımsız bir başarı kanıtı değildir (`docs/experimental-protocol.md` §4.3, §9).
