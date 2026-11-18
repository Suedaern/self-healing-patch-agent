# Arşiv: `model-comparison-v1-1` (Qwen2.5-3B ve Qwen2.5-7B gerçek karşılaştırması, FAZ 7D-2)

- **Amaç:** aynı onarım stratejisinde (`retry_no_feedback`) 3B ve 7B modellerinin onarım
  başarısını ve maliyetini karşılaştırmak.
- **Kapsam:** 49 desteklenen vaka × 2 model × 3 tekrar = 294 deneme.
- **Plan:** çalıştırmadan önce dondurulmuş plan (`frozen_plan/`, tag
  `model-comparison-v1-plan`, commit `b0b8c4b`). `frozen_plan/README.md` içindeki
  "ÇALIŞTIRILMADI" ifadesi planın dondurulduğu anı yansıtır; dosya değiştirilmeden kopyalandı.
- **Kopyalama:** ham dosyalar `data/benchmarks/model-comparison-v1-1/` altından bayt düzeyinde
  kopyalandı. `runs/` dizini dahil değildir. Veritabanının WAL dosyası kopyalama anında boştu.
- **Türetilmiş dosyalar** (salt okunur betikler, `analysis_scripts/`; satır sonları LF):
  - `supplementary_analysis.json`: ikincil ve keşifsel analiz.
  - `integrity_checks.json`: sıra, eksiksizlik ve model geçişi denetimi.
- **Birincil analiz:** `model_analysis.json` (`model-analysis-v1`, raporlama kodunun çıktısı,
  ham dosya).

| Alan | Değer |
|---|---|
| Git commit | `b0b8c4b629f6843e36cf17d182e58e8919bfebc2`, `git_dirty` = `False` (her iki oturumun başında ağaç temiz) |
| Yapılandırma | `config_sha256` `532aae67112632b2dc799c8114acbc87c35629cacd5fa7ed0ffe805f06abefff`; dosya SHA-256 `cc0366b6…` |
| Plan | `schedule_sha256` `94e589d5c3a665d15903fdff900ee2a35e070d892c0d63c418cb8a70ea6badee`; sıra `model-blocks-v1` (3B-7B-7B-3B-3B-7B) |
| Benchmark | shpa-bench 1.0.0, `7b50d1f3cb044193403291d85b38fc0a6cc4657476576d3f864144552bbd2241` |
| Sistem | context builder v2, classifier v1, `analysis-v1` (`0c99ba14…`), `patch-v2` (`785cf041…`), `retry-neutral-v1` (`a767fe3c…`), `block_replacement` |
| 3B | `qwen2.5:3b-instruct-q4_K_M`, digest `357c53fb659c5076de1d65ccb0b397446227b71a42be9d1603d46168015c9e4b`; 2 211 MiB, tamamı GPU'da |
| 7B | `qwen2.5:7b-instruct-q4_K_M`, digest `845dbda0ea48ed749caafd9e6037047aa19acfcfd82e704d7ca97d631a0b697e`; 5 158 MiB, 2 153 MiB GPU'da (%41,7), kalanı CPU |
| Üretim ayarları | temperature 0, seed 42, `num_ctx` 8192, `max_output_tokens` 2048, timeout 600 s |
| Ortam | Ollama 0.40.15; Python 3.13.3; Windows 10 19045; Intel 8 çekirdek, 16 GB RAM; NVIDIA GTX 1650 4 GB; Docker test imajı `sha256:6473efb1…` |
| Sonuç | 294/294 `COMPLETED`; her deneme tam bir kez yürütüldü; planlanan ve gerçek sıra aynı |

## Kesinti ve devam (bellek koruması)

- **Oturum 1:** 2026-11-17 08:29:01 → 09:00:44 UTC; 51 deneme (pozisyon 0–50).
- **Durdurma:** 09:01:44 UTC, pozisyon 51 (blok 1, 7B) başlamadan önce. Bellek koruması
  (önceden kayıtlı eşik 768 MiB, 15 s arayla 4 ek ölçüm) okumaları: 688, 678, 634, 672, 688 MiB.
  Deneme başlatılmadı; çıkış kodu 3.
- **Neden:** 7B modeli yüklüyken başka uygulamalar (tarayıcı, editör, başka bir projenin Docker
  konteyneri) kullanılabilir belleği eşiğin altına indirdi.
- **Müdahale:** kullanıcı bazı uygulamaları kapattı. Eşik, model, prompt, benchmark, zaman aşımı
  ve plan değiştirilmedi.
- **Oturum 2:** 18:37:30 UTC'de `--resume`; 18:37:46 → 2026-11-18 00:13:56 UTC; 243 deneme
  (pozisyon 51–293). Oturum başında model izolasyonu 7B'yi yeniden yükledi ve doğruladı.
  Bu nedenle pozisyon 51'de ek bir model geçişi vardır (geçişler: 0, 49, 51, 147, 245).
- **Kaynak örnekleyici:** iki oturum arasında durduruldu; aynı dosyaya ekleyerek devam etti.
  `host_samples.jsonl` içindeki yaklaşık 9,6 saatlik boşluk bu aradır.
- **Eşik altı bellek:** 768 MiB altındaki tüm örnekler oturum 1'dedir: pozisyon 49 ve 50
  denemeleri sırasında ve durdurmadan önceki bekleme aralığında (en düşük 522 MiB). Bellek
  koruması yalnızca deneme başlamadan önce ölçer; bu iki deneme tamamlanmış ve veride
  tutulmuştur. Oturum 2'de bellek eşiğin altına inmedi.
- `integrity_checks.json` içinde `all_passed` alanı `false`tur, çünkü bu katı kontrol hiçbir
  bellek durdurması olmamasını ister. Durdurma dışındaki bütün kontroller
  `all_passed_except_resumed_memory_guard_stops` = `true` ile geçmiştir.

## HTTP hataları

- **7B:** 416 mantıksal çağrı, 416 HTTP isteği; hata yok.
- **3B:** 481 mantıksal çağrı, 487 HTTP isteği. 10 istek HTTP 500 döndü, 6'sı otomatik yeniden
  denendi.
  - 2 çağrı yeniden denemeden sonra başarılı oldu (pozisyon 33).
  - 4 çağrı başarısız oldu (pozisyon 157, 163, 213, 237) ve bu denemeler `provider_error` ile
    bitti.
- **Hatanın kaynağı:** Ollama hata metni "prediction aborted, token repeat limit reached".
  Model tekrar eden çıktı üretmiş, Ollama üretimi kesmiştir. Hatalar yalnızca
  `mnf-03-removed-imp-module` ve `nam-02-missing-import` vakalarında görüldü.
- **Yeniden deneme:** politikası değiştirilmedi. Bütün istekler kayıtlıdır
  (`llm_metrics.per_call[].http_attempts`).

## Kişisel bilgi taraması

Ham dosyalarda, veritabanında, loglarda ve örnekleyici çıktısında kullanıcı adı veya kullanıcı
dizini yolu bulunmadı.
