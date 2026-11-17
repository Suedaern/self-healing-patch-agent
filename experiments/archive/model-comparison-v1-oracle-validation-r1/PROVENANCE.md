# Arşiv: `model-comparison-v1-oracle-validation-r1` (sahte LLM ile 294 denemelik doğrulama, FAZ 7D-1)

**Araştırma sonucu değildir.** Bu arşiv, `model-comparison-v1` matrisinin ve sıralamasının yürütme
altyapısını doğrular. Modeller iki oracle oynatıcıdır (`oracle-a`, `oracle-b`), çalıştırıcı
yereldir. İki ayrı model anahtarı, model geçişlerinin de sınanmasını sağlar.

| Alan | Değer |
|---|---|
| Yapılandırma | `config.yaml` (= `experiments/configs/model-comparison-v1-oracle-validation.yaml`): ana deneyle aynı matris, `model_blocks`, `order_seed` 20261117, `min_case_gap` 3, `model_isolation`, bellek koruması |
| Kod | commit `855a25f`, `git_dirty` = `False` |
| Plan | `schedule_sha256` `36e4d44b2a898ceb1492c27d539b85a70b1eb563920fa6c69c461003a829bdb5`; iki oturum da `--expect-schedule-sha256` ile çalıştırıldı |
| Oturumlar | 1. oturum `--max-trials 100` (kesinti, 2. bloğun ortası); 2. oturum `--resume` ile kalan 194 deneme |
| Süre | 1 623,8 s |

## Sonuç (`validation_checks.json`, `validate_model_blocks.py.txt`)

- **Tamamlanma:** 294/294 `COMPLETED`.
  - 294 tekil (model, vaka, tekrar) birleşimi; tekrarlanan veya eksik birleşim yok.
  - Her deneme tam bir kez yürütüldü.
- **Sıra ve bloklar:**
  - Planlanan sıra gerçek sırayla birebir aynı.
  - Bloklar 0–5 sırasıyla yürütüldü; her deneme kendi bloğunun modeliyle çalıştı.
- **Model geçişleri:** 0, 49, 100, 147 ve 245. konumlarda.
  - 0, 49, 147, 245: model değişen blok sınırları.
  - 100: resume oturumunun başı; 2. blok aynı modelle sürdü.
  - Beklenen konumlarla birebir aynı.
- **Koruma olayları:** bellek koruması durdurması ve model izolasyonu hatası yok.
- **Model analizi** (`model_analysis.json`): iki oracle da 147/147. Fark 0; eksik deneme yok.
- **Yanlış plan hash'i:** ayrı bir denemede yanlış hash ile başlatılan çalıştırma hiçbir şey
  yazmadan reddedildi (çıkış kodu 2).

## Dahil edilmeyenler

- `runs/` dizini.
- `experiment.db` ve ham tablo dosyaları (`test.csv`, `patch.csv` ve diğerleri). Bunlar yerel
  çalıştırıcının geçici dizin yollarını (kullanıcı profili) içerir. Önceki doğrulama arşivinde
  (`oracle-validation-441-r2`) olduğu gibi yalnızca özet dosyaları tutuldu.
- Denetim, arşivlemeden önce veritabanı üzerinde salt okunur yapıldı; sonucu
  `validation_checks.json` dosyasındadır.

## İlk doğrulama (arşivlenmedi)

Aynı doğrulama bir kez de commit edilmemiş kodla çalıştırılmış ve tüm kontrollerden geçmişti
(`git_dirty` = `True`). Kayıt temiz olsun diye commit'ten sonra bu `r1` çalıştırması yapıldı.
