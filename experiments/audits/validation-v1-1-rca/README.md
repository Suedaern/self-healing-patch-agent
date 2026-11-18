# Denetim: `validation-v1-1` kök neden analizi (FAZ 8C-0)

FAZ 8B çalıştırmasının (`experiments/archive/validation-v1-1`) salt okunur incelemesidir.

- LLM çağrısı, test çalıştırması veya sistem değişikliği yapılmadı.
- Arşiv değiştirilmedi.
- Yorum ve öneriler: `docs/faz8c0-root-cause-analysis.md`.

## Girdiler (yalnızca okundu)

- `experiments/archive/validation-v1-1/experiment.db` (`mode=ro&immutable=1`) ve
  `patch_diagnostics.jsonl`.
- `data/benchmarks/validation-v1-1/runs/artifacts/<run_id>/`: analiz bağlamı, prompt'lar,
  ham analiz çıktıları, baseline sonuçları. Bu dosyalar FAZ 8B arşivine alınmamıştı
  (`runs/` hariç tutulmuştu).
  - Burada `run_artifacts.tar.gz` olarak korunur. Arşiv deterministik biçimde oluşturuldu:
    ad sırası, mtime 0, `gzip -n`.
  - Dosya başına SHA-256 değerleri `artifacts_sha256.txt` içindedir (547 dosya). Açılmış
    dosyalar bu listeyle doğrulandı.
  - Kişisel bilgi ve gizli anahtar taramasında bulgu yok.
- `benchmark/validation-v1/cases/<vaka>/`: `case.yaml`, `repo/`, `reference/`.

## Dosyalar

| Dosya | İçerik |
|---|---|
| `rca_cases.json` | Vaka başına sınıflandırıcı bulguları, analiz bağlamı (parçalar, bütçe dağılımı), referans dosyalar ve değişen satırlar, satır kapsamı |
| `rca_trials.json` | 72 deneme: aşama sırası, ilk ve son hata aşaması, analiz özeti (etkilenen dosyalar, kök neden, önerilen düzeltme, ham `confidence`), baseline |
| `rca_attempts.json`, `rca_attempts.csv` | 138 patch denemesi: ret kodu, hedef yollar, patch aşamasında gösterilen dosya görünümleri ve referans kapsamı, `block_not_found` sınıfı (birebir, yalnızca boşluk, yakın kopya, kısmi, dosyada yok, log kopyası), uygulanan patch bölgeleri, test sonucu |
| `rca_summary.json` | Bileşen ve aşama özetleri; elle analiz geçerliliği kodlaması (ölçüt ve gerekçeler `scripts/rca_summary.py.txt` içinde) |
| `run_artifacts.tar.gz` | FAZ 8B çalıştırma artefaktları (ham kanıt) |
| `artifacts_sha256.txt` | Artefakt dosyalarının SHA-256 listesi |
| `scripts/*.py.txt` | Çıkarım ve özet betikleri |

## Yeniden üretim

Betikler `.txt` uzantısı olmadan bir çalışma dizinine kopyalanır, sonra proje kökünde
`PYTHONPATH=.` ile çalıştırılır:

```text
python scripts/rca_extract.py <çıktı_dizini>
python scripts/rca_summary.py <çıktı_dizini>
```

Artefaktlar silinmişse, `run_artifacts.tar.gz` önce
`data/benchmarks/validation-v1-1/runs/` altına açılmalıdır. Her iki betik de deterministiktir;
iki kez çalıştırıldı ve çıktılar bayt düzeyinde aynıydı.

## Sınırlılıklar

- **Elle kodlama:** analiz geçerliliği kodlaması (V/P/T/W/D) tek değerlendiricilidir.
- **Satır kapsamı ölçütü:** referans düzeltmeyi kullanır; yalnızca değerlendirme içindir.
- **Kesilen çıktılar:** sağlayıcı kesilen çıktıların içeriğini kaydetmemiştir; kesilme nedenleri
  belirlenemedi.
