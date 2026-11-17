# Dondurulmuş plan: `model-pilot-7b-v1` (FAZ 7D-0 donanım uygunluk pilotu)

Bu plan, 7B pilotu çalıştırılmadan **önce** commit edilmiştir.

- **Amaç:** başarı karşılaştırması değildir. Pilot şunları ölçer: kararlılık, yükleme süresi,
  CPU/GPU dağılımı, token hızları ve deneme başına süre.
- **Kapsam:** 6 vaka × `qwen2.5:7b-instruct-q4_K_M` × `retry_no_feedback` × 1 tekrar = 6 deneme.
- **Vaka seçimi (sonuçlardan bağımsız):** `scripts/select_pilot_cases.py`, salt
  `model-pilot-7b-v1`, n = 6. Sonradan eklenen 4 vaka aday listesinden çıkarıldı. Kurallar:
  - Kategoriler `sha256("model-pilot-7b-v1|category|<kategori>")` değerine göre sıralanır ve
    ilk 6 kategori alınır.
  - Her kategoride `sha256("model-pilot-7b-v1|case|<vaka>")` değeri en küçük olan vaka seçilir.

  Seçimde hiçbir başarı sonucu kullanılmadı. Sonuç `case_selection.json` dosyasındadır;
  DEPENDENCY_CONFLICT kategorisi seçilmedi.
- **Yapılandırma:** `experiments/configs/model-pilot-7b-v1.yaml`. Model ve vaka listesi dışında
  `strategy-ablation-v1` ile aynıdır.
- **Plan kimliği:** `schedule_sha256` =
  `5bd81d63d88ff6bcc95aaf7ec0665dec33e7b686bdf43707ff2fa11cb70514d9`.

Çalıştırma komutu:

    python scripts/run_benchmark.py --config experiments/configs/model-pilot-7b-v1.yaml \
        --experiment-run-id model-pilot-7b-v1-1 \
        --expect-schedule-sha256 5bd81d63d88ff6bcc95aaf7ec0665dec33e7b686bdf43707ff2fa11cb70514d9

Kaynak örnekleyici (`scripts/sample_host_resources.ps1`) deneme boyunca ayrı bir süreçte çalışır.
