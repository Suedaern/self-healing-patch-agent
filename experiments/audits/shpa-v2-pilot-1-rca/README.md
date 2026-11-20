# Denetim: `shpa-v2-pilot-1` kök neden analizi ve bellek koruması denetimi (FAZ 8C-2C)

FAZ 8C-2B pilotunun (`experiments/archive/shpa-v2-pilot-1`) salt okunur incelemesidir.

- LLM çağrısı, test çalıştırması veya SHPA bileşeni değişikliği yapılmadı.
- Pilot arşivi değiştirilmedi. Düzeltilen ifadeler: `experiments/errata/shpa-v2-pilot-1/`.
- Yorum ve öneriler: `docs/faz8c2c-pilot-root-cause-analysis.md`.

## Girdiler (yalnızca okundu)

- `experiments/archive/shpa-v2-pilot-1/<kol>/experiment.db` (`mode=ro&immutable=1`),
  `patch_diagnostics.jsonl`, `trials.csv`, `host/host_samples.jsonl`.
- `data/benchmarks/shpa-v2-pilot-<kol>-1/runs/artifacts/<run_id>/`: istemler, bağlam, ham analiz
  çıktıları, baseline sonuçları. Pilot arşivine alınmamışlardı (`runs/` hariç tutulmuştu).
  - Burada `run_artifacts.tar.gz` olarak korunur: ad sırası, mtime 0, uid/gid 0, gzip mtime 0.
  - Dosya başına SHA-256: `artifacts_sha256.txt` (217 dosya). Tar içeriği bu listeyle doğrulandı.
  - Yerel yol ve gizli anahtar taramasında bulgu yok.
- `benchmark/validation-v1/cases/<vaka>/`: `case.yaml`, `repo/`, `reference/`.
- Yerel Qwen2 tokenizer'ı (Ollama GGUF blob'undan salt okunur; model çağrısı yok).

## Dosyalar

| Dosya | İçerik |
|---|---|
| `rca_matrix.json`, `rca_matrix.csv` | 30 denemenin kök neden matrisi: analiz sonucu ve elle kodu (gerekçeli), hedef dosyalar, bağlam kapsamı, her patch denemesi (sonuç, eşleşme türü, U+200B, safe-v2 karşı-olgusu, test), ilk başarısızlık aşaması, çok etiketli başarısızlık sınıfları, token |
| `rca_summary.json` | Kol ve model bazında dağılımlar, patch darboğazları, safe-v2 karşı-olgu özeti |
| `rca_trials.json`, `rca_attempts.json`, `rca_attempts.csv`, `rca_cases.json` | Ham çıkarım: analiz kayıtları, 52 patch denemesi, vaka başına bağlam görünümü ve referans fark |
| `prompt_token_counts.json` | Her analiz isteminin kesin token sayısı ve sağlayıcının ilk çağrıda değerlendirdiği sayı |
| `apply_counterfactual.json` | Kayıtlı her patch önerisinin `exact-v1` ve `safe-v2` ile çevrimdışı yeniden oynatılması; eşleşmeyen bloklarda en yakın pencere ve ilk farklar |
| `memory_audit.json` | 768 MiB altı ölçümlerin zaman çizelgesi (deneme ve aşama eşlemesiyle), deneme başına koruma ölçümü ve deneme içi en düşük bellek |
| `run_artifacts.tar.gz`, `artifacts_sha256.txt` | Çalıştırma artefaktları (ham kanıt) |
| `scripts/*.py.txt` | Çıkarım, sayım, karşı-olgu, bellek ve matris betikleri |

## Yeniden üretim

Betikler `.txt` uzantısı olmadan bir çalışma dizinine kopyalanır ve proje kökünde
`PYTHONPATH=.` ile şu sırayla çalıştırılır:

```text
python rca_pilot_extract.py <çıktı>
python count_prompts.py <çıktı>/prompt_token_counts.json
python apply_counterfactual.py <çıktı>/rca_attempts.json <çıktı>/apply_counterfactual.json
python memory_audit.py <çıktı>/memory_audit.json
python rca_pilot_matrix.py <çıktı>
```

Artefaktlar silinmişse `run_artifacts.tar.gz` önce `data/benchmarks/` altına açılmalıdır.
Zincir iki kez çalıştırıldı; 11 çıktı dosyası bayt düzeyinde aynıydı.

## Sınırlılıklar

- **Elle kodlama:** analiz doğruluğu kodlaması (D/K/T/Y/R/G) tek değerlendiricilidir; ölçüt ve
  her kararın gerekçesi `scripts/rca_pilot_matrix.py.txt` içindedir.
- **Referans düzeltme:** satır kapsamı ve kodlama yalnızca değerlendirme içindir.
- **Karşı-olgu:** uygulama politikalarının yeniden oynatılması test çalıştırmaz; "uygulanırdı",
  "hatayı düzeltirdi" anlamına gelmez.
- **Küçük örnek:** 4 desteklenen vaka, 1 tekrar. Kol farkları için istatistiksel çıkarım yapılmaz.
