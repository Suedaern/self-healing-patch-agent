# Arşiv: `validation-v1-1` (bağımsız doğrulama kümesinde gerçek değerlendirme, FAZ 8B)

- **Amaç:** FAZ 8A'da dondurulan bağımsız doğrulama kümesinde (`benchmark/validation-v1`) SHPA
  sisteminin uçtan uca onarım başarısını ve maliyetini Qwen2.5-3B ve Qwen2.5-7B ile ölçmek.
- **Kapsam:** 12 desteklenen vaka × 2 model × `retry_no_feedback` × 3 tekrar = 72 deneme.
  5 desteklenmeyen vaka bu 72 denemeye ve E2E paydasına dahil değildir; ayrı güvenli reddetme
  kontrolü `safe_rejection.json` içindedir (LLM çağrısı yapılmadan).
- **Plan:** çalıştırmadan önce dondurulmuş plan (`frozen_plan/`, commit `8f7c7a9`).
  `frozen_plan/README.md` içindeki "ÇALIŞTIRILMADI" ifadesi planın dondurulduğu anı yansıtır;
  dosya değiştirilmeden kopyalandı.
- **Kopyalama:** ham dosyalar `data/benchmarks/validation-v1-1/` altından bayt düzeyinde
  kopyalandı. `runs/` dizini dahil değildir. Veritabanının WAL dosyası kopyalama anında boştu.
- **Türetilmiş dosyalar** (salt okunur betikler, `analysis_scripts/`; satır sonları LF):
  - `supplementary_analysis.json`: vaka ve proje sonuçları, keşifsel istatistik, bileşen
    bazında hata atfı, bilinen sınırlılıkların gözlemi, maliyet ve kaynak ölçümleri.
  - `integrity_checks.json`: sıra, eksiksizlik ve model geçişi denetimi.
  - `safe_rejection.json`: 17 vakanın tamamında, LLM'e hiç ulaşmayan bir nöbetçi sağlayıcı ile
    gerçek boru hattının (çalışma alanı, classifier v1, context builder v2, Docker baseline)
    çalıştırılması.
- **Birincil analiz:** `model_analysis.json` (`model-analysis-v1`, raporlama kodunun çıktısı,
  ham dosya).

| Alan | Değer |
|---|---|
| Git commit | `8f7c7a973476351d2607fdecc2859a88489ff323`, `git_dirty` = `False` |
| Yapılandırma | `config_sha256` `a5ecd495c0d5bac7b87d6f9cdf5fe71102a6e5973eff5b17e6946c44d0c804e2`; dosya SHA-256 `3afcb2e9…` |
| Plan | `schedule_sha256` `5960398e7135738fd9abfc34253417f222f310e41e9840a85c0803b29cae9e74`; sıra `model-blocks-v1` (3B-7B-7B-3B-3B-7B), `order_seed` 20261118 |
| Benchmark | shpa-validation 1.0.0, `db8e18eb875989a2394550fd9a769640aaf29c0706bdb1df90b891a5d54c6610` |
| Sistem | context builder v2, classifier v1, `analysis-v1` (`0c99ba14…`), `patch-v2` (`785cf041…`), `retry-neutral-v1` (`a767fe3c…`), `block_replacement`; bağlam bütçesi 6000 token |
| 3B | `qwen2.5:3b-instruct-q4_K_M`, digest `357c53fb659c5076de1d65ccb0b397446227b71a42be9d1603d46168015c9e4b`; 2 211 MiB, tamamı GPU'da |
| 7B | `qwen2.5:7b-instruct-q4_K_M`, digest `845dbda0ea48ed749caafd9e6037047aa19acfcfd82e704d7ca97d631a0b697e`; 5 158 MiB, 2 153 MiB GPU'da (%41,7), kalanı CPU |
| Üretim ayarları | temperature 0, seed 42, `num_ctx` 8192, `max_output_tokens` 2048, timeout 600 s |
| Ortam | Ollama 0.40.15; Python 3.13.3; Windows 10 19045; Intel 8 çekirdek, 16 GB RAM; NVIDIA GTX 1650 4 GB; Docker 29.9.2, test imajı `sha256:6473efb1…` |
| Sonuç | 72/72 `COMPLETED`; her deneme tam bir kez yürütüldü; planlanan ve gerçek sıra aynı |

## Oturumlar, kesintiler ve devam

- **Oturum 1:** 2026-11-18 08:18:22 → 12:57:31 UTC; 67 deneme (pozisyon 0–66).
- **Durdurma 1:** 12:58:31 UTC, pozisyon 67 (blok 5, 7B) başlamadan önce. Bellek koruması
  (önceden kayıtlı eşik 768 MiB, 15 s arayla 4 ek ölçüm) okumaları: 681, 661, 665, 658,
  672 MiB. Deneme başlatılmadı; çıkış kodu 3.
- **Oturum 2:** 12:59:45 UTC'de aynı yapılandırma ile `--resume`. Model izolasyonu 7B'yi
  yeniden yükledikten sonra bellek koruması 13:00:46 UTC'de yine durdurdu (638, 691, 697, 679,
  663 MiB). Bu oturumda hiçbir deneme yürütülmedi.
- **Müdahale:** kullanıcı bir tarayıcı video sekmesini kapattı ve başka bir projenin Docker
  konteynerini (`tez-qdrant-1`) durdurdu. Bu sırada Docker Desktop da tamamen kapandı; test
  koşucusu için yeniden başlatıldı (yaklaşık 15:43 UTC). Konteyner yeniden başlatma politikası
  nedeniyle kendiliğinden açıldı ve tekrar durduruldu. Eşik, model, prompt, benchmark, zaman
  aşımı, yeniden deneme politikası ve plan değiştirilmedi.
- **Oturum 3:** 15:44:52 UTC'de `--resume`; 15:45:04 → 16:15:12 UTC; 5 deneme (pozisyon
  67–71). Model geçişleri: 0, 12, 36, 60, 67 (67 = oturum 3 başındaki doğrulanmış yeniden
  yükleme).
- `integrity_checks.json` içinde `all_passed` alanı `false`tur, çünkü bu katı kontrol hiçbir
  bellek durdurması olmamasını ister. Durdurma dışındaki bütün kontroller
  `all_passed_except_resumed_memory_guard_stops` = `true` ile geçmiştir.
- **Kaynak örnekleyici:** 08:16:54 → 16:15:26 UTC kesintisiz çalıştı (oturumlar arası boşluk
  dahil, tek dosya). İlk 66 s deney öncesi boşta ölçümdür.
- **Bellek:** bellek koruması yalnızca deneme başlamadan önce ölçer. 7B denemeleri sırasında
  kullanılabilir bellek en düşük 265 MiB'e indi (örnekleyici); bu denemeler tamamlanmış ve
  veride tutulmuştur.

## Altyapı hatası (pozisyon 71)

- Docker Desktop 16:09:00 UTC'de kontrollü biçimde kapandı (Docker günlüğü: "stopped as
  requested", `ExitHealthyState`, çıkış 0). Kapanmanın nedeni kayıtlı değildir; bellek
  yetersizliğinden kaynaklı bir çökme izi yoktur.
- Pozisyon 71 (`docstring-google-union-returns`, 7B, tekrar 2) 16:10:03'te başladı. Baseline
  test çalıştırması `INFRA_ERROR` (`docker_command_failed`) ile kaydedildi; boru hattı analiz
  ve patch üretimine devam etti. 1. denemedeki patch güvenlik doğrulamasını geçip uygulandı,
  ancak test çalıştırması yine `INFRA_ERROR` oldu. Deneme `infra_error` sonucu ile bitti.
- Önceden kayıtlı kurala göre (metrics-definition §3, experimental-protocol §6) bu deneme
  E2E RSR'de başarısızlık sayılır, Strict RSR paydasından çıkarılır ve ayrı raporlanır.
  Deneme yeniden çalıştırılmadı ve elle düzeltilmedi.

## HTTP istekleri

- **3B:** 104 mantıksal çağrı, 104 HTTP isteği; hepsi HTTP 200. Yeniden deneme yok. 5 çağrı
  2048 token çıktı sınırına ulaştı (`llm_output_truncated`).
- **7B:** 118 mantıksal çağrı, 118 HTTP isteği; 116'sı HTTP 200, 2'si 600 s istemci zaman
  aşımı (durum kodu yok). Yeniden deneme yok. 5 çağrı çıktı sınırına ulaştı.
- HTTP 500 hatası görülmedi. Bütün istekler kayıtlıdır (`llm_metrics.per_call[].http_attempts`).

## Kişisel bilgi taraması

Ham dosyalarda, veritabanında, loglarda, örnekleyici çıktısında ve analiz betiklerinde
kullanıcı adı veya kullanıcı dizini yolu bulunmadı.
