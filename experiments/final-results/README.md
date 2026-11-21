# Son deney ve makale sonuçları (SHPA-v2 r3)

Projenin son deney aşaması 2026-11-21'de yapıldı. Toplam **54 gerçek LLM denemesi** çalıştı:

- 30 denemelik geliştirme pilotu;
- 24 denemelik bağımsız değerlendirme.

Sistem kodu `316000b` ile aynıdır. Deneyden önceki son kaynak commit'i `8dd8499`'dur (ön kayıt).

## Belgeler

| # | Dosya | İçerik |
|---|---|---|
| 1 | [01_metodoloji.md](01_metodoloji.md) | Amaç, hat, kollar, vakalar, tasarım, ölçümler, analiz, durdurma kuralları, ortam |
| 2 | [02_model_ve_yapilandirma.md](02_model_ve_yapilandirma.md) | Modeller, digest'ler, bileşen sürümleri, yapılandırma ve sıra karmaları |
| 3 | [03_pilot_sonuclari.md](03_pilot_sonuclari.md) | Geliştirme pilotu tabloları |
| 4 | [04_degerlendirme_sonuclari.md](04_degerlendirme_sonuclari.md) | Bağımsız değerlendirme tabloları |
| 5 | [05_basari_ve_basarisizlik_dagilimi.md](05_basari_ve_basarisizlik_dagilimi.md) | Sonuç kodları, aşama hunisi, ret nedenleri |
| 6 | [06_gecikme_ve_kaynaklar.md](06_gecikme_ve_kaynaklar.md) | Süre, token, bellek, GPU; şekiller |
| 7 | [07_ablation_karsilastirmasi.md](07_ablation_karsilastirmasi.md) | A/B/C ve 3B/7B eşleşik karşılaştırmalar |
| 8 | [08_guvenlik_ve_hata_analizi.md](08_guvenlik_ve_hata_analizi.md) | Güvenlik koşulları, retler, sınıflandırıcı hataları |
| 9 | [09_gecerlilik_tehditleri.md](09_gecerlilik_tehditleri.md) | Geçerlilik tehditleri ve sınırlılıklar |
| 10 | [10_bulgular_ve_tartisma.md](10_bulgular_ve_tartisma.md) | Bulgular ve Tartışma metni (Türkçe, İngilizce özetli) |

## Klasörler

- **`freeze/`**
  - Ön kayıt (`README.md`), çalıştırmadan önce donmuş seçim (`eval_selection.json`) ve
    dondurma kaydı (`freeze_manifest.json`).
  - Dondurma kaydı; kod, yapılandırma ve sıra dosyalarının SHA-256 değerlerini içerir.
- **`scripts/`**: LLM çağırmayan betikler.
  - Vaka seçimi: `select_eval_cases.py`.
  - Dondurma kaydı: `freeze_manifest.py`.
  - Durdurma kontrolü: `stop_check.py`.
  - Analiz, tablo ve şekiller: `final_analysis.py`, `final_tables.py`, `final_figures.py`.
  - Arşiv: `archive_raw.py`.
- **`results/`**
  - `results.json`: bütün ölçümler.
  - `trials_long.csv`: deneme başına bir satır.
  - `tables.md`, `tables_pilot.md`, `tables_eval.md`.
- **`figures/`**: bağımlılıksız SVG şekiller.
  - `fig1_outcomes_{pilot,eval}.svg`
  - `fig2_trial_duration.svg`
  - `fig3_host_resources.svg`
  - `fig4_prompt_tokens.svg`
- **`raw/`**: ham veri, bayt bayt korunur (`-text`). İçinde `SHA256SUMS` vardır.
  - Altı deney dizini `shpa-v2-{pilot,eval}-{a,b,c}-r3-1/`. Her birinde CSV ve JSONL
    çıktıları, `experiment.db`, `config.yaml` ve `runs/artifacts` bulunur. Artifacts; analiz ve
    yama JSON'ları, istemler ve test sonuçlarıdır.
  - `host/`: 1 s makine örneklemesi, ön kontroller, çalıştırma günlükleri, durdurma
    kontrolleri.

## Yeniden üretim (LLM çağrısı olmadan)

```bash
python experiments/final-results/scripts/archive_raw.py --verify
PYTHONPATH=. python experiments/final-results/scripts/final_analysis.py /tmp/out \
    experiments/final-results/raw experiments/final-results/raw/host/host_samples.jsonl
python experiments/final-results/scripts/final_tables.py /tmp/out
python experiments/final-results/scripts/final_figures.py /tmp/out /tmp/fig \
    experiments/final-results/raw/host/host_samples.jsonl
```

## Ana sonuç

**Doğrulanmış onarım:** pilotta 0/24, değerlendirmede 0/18 desteklenen deneme.

**Güvenlik ve bütünlük:**

- Güvenlik ihlali, kanıt tutarsızlığı ve PR işlemi olmadı.
- Bellek koruması durması olmadı.
- Hiçbir deneme yeniden çalıştırılmadı ve hiçbiri yeniden sınıflandırılmadı.
