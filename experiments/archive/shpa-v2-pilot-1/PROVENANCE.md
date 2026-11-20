# Arşiv: `shpa-v2-pilot-1` (SHPA-v2 A/B/C teknik pilotu, FAZ 8C-2B)

- **Amaç:** dondurulmuş A/B/C kollarının gerçek model çıktısıyla teknik denetimi: kol yalıtımı,
  tam istem sınırı, yama güvenliği, fail-closed doğrulama, bellek ve süre.
- **Ne değildir:** bağımsız doğrulama veya istatistiksel genelleme değildir. Sonuçlar ablation
  ile birleştirilmez. Kol farkları 4 desteklenen vaka ve tek tekrarla yorumlanamaz.
- **Kapsam:** 3 kol × 5 geliştirme vakası (`benchmark/validation-v1`; 4 desteklenen, 1
  desteklenmeyen) × 2 model × 1 tekrar = 30 deneme. Yetki üst sınırı 30 gerçek deneme.
  Bağımsız benchmark (`shpa-validation` 2.1.0) üzerinde hiçbir LLM denemesi yapılmadı.
- **Plan:** çalıştırmadan önce dondurulmuş plan ve ön kontrol (`frozen_plan/`, commit `21b7dce`);
  çalıştırma anındaki ikinci ön kontrol `precheck_before_run.json` (geçti; yüklü model yok,
  kullanılabilir bellek 5818 MiB).
- **Kopyalama:** ham dosyalar `data/benchmarks/shpa-v2-pilot-{a,b,c}-1/` altından bayt düzeyinde
  kopyalandı. `runs/` dizini ile boş `-wal`/`-shm` dosyaları dahil değildir.
- **Türetilmiş dosyalar** (salt okunur betikler `analysis_scripts/`; satır sonları LF):
  - `pilot_analysis.json`: kol ve model bazında betimsel sonuçlar;
  - `prompt_fit.jsonl`: 94 istem kaydının yerel tokenizer sayıları ve sığdırma bilgisi
    (`runs/` içindeki istem kayıtlarından);
  - `stop_checks.json`: her koldan sonra durdurma koşulları denetimi;
  - `<kol>/host_summary.json`: `scripts/summarize_host_samples.py` çıktısı.

| Alan | Değer |
|---|---|
| Git commit | `21b7dcead339a461a61c37ecd7d0b43ab52a0d25`, `git_dirty` = `False` |
| Kollar | A `5b1df892…` / sıra `c7c44d29…`; B `5fde744d…` / `3d6fcdd1…`; C `d95081e5…` / `338aac80…` |
| Bileşenler | dondurulmuş r2 kollarıyla aynı (`shpa-v2-{a,b,c}-r2.yaml`); doğrulama `fail-closed-v1` |
| Benchmark | shpa-validation 1.0.0 (`db8e18eb8759…`), geliştirme vakaları |
| 3B | `qwen2.5:3b-instruct-q4_K_M`, digest `357c53fb…`; 2 211 MiB, tamamı GPU'da |
| 7B | `qwen2.5:7b-instruct-q4_K_M`, digest `845dbda0…`; 5 158 MiB, 2 153 MiB GPU'da |
| Üretim | temperature 0, seed 42, `num_ctx` 8192, `max_output_tokens` 2048, timeout 600 s |
| Ortam | Ollama 0.40.15; Docker 29.9.2, test imajı `self-healing-test-runner:py3.13`; GTX 1650 4 GB; 16 GB RAM |
| Sonuç | 30/30 `COMPLETED`; kesinti, devam veya yeniden çalıştırma yok |

## Oturumlar (UTC, 2026-11-20)

| Kol | Başlangıç | Bitiş | Süre |
|---|---|---|---|
| A | 15:40:38 | 16:15:06 | 0,57 sa |
| B | 16:16:32 | 16:52:14 | 0,60 sa |
| C | 16:52:56 | 17:50:22 | 0,96 sa |

Toplam 2,13 saat. Ön tahmin (merkez 2,2; aralık 0,7–3,8 saat) içinde.

## Sonuçlar (betimsel)

**Uçtan uca onarım:** 24 desteklenen denemenin hiçbiri doğrulanmış onarımla bitmedi (0/24; her
kolda 0/8). 6 desteklenmeyen denemenin tamamı classifier tarafından LLM'e gitmeden reddedildi.

| Kol | Model | Analiz geçerli (destekl.) | Yama adımı | Şema geçerli | Uygulandı | Başlıca ret / sonuç |
|---|---|---|---|---|---|---|
| A | 3B | 2/4 | 6 | 6 | 0 | 6 × test dosyası değiştirme reddi |
| A | 7B | 3/4 | 7 | 6 | 2 | no-op 2, çıktı kesildi 1, blok bulunamadı 1 |
| B | 3B | 4/4 | 12 | 12 | 0 | blok bulunamadı 7, test dosyası 5 |
| B | 7B | 4/4 | 12 | 12 | 3 | blok bulunamadı 5, yinelenen 2, belirsiz blok 2 |
| C | 3B | 1/4 | 3 | 3 | 1 | model analizi reddetti 3 |
| C | 7B | 4/4 | 12 | 12 | 5 | sözdizimi hatası 3, blok bulunamadı 4, test başarısız 2 |

- **Model reddi:** 5 analizde model, kodun "hassas bilgi" içerdiğini söyleyerek analizi reddetti:
  3B'de 4 (A 1, C 3), 7B'de 1 (A). Bu bir model davranışıdır; kayıt `model_declined_analysis`.
- **Uygulanan yamalar:** 11 yama uygulandı; hiçbiri hedef testleri geçirmedi.

**İstem bütçesi (B ve C, `prompt-budget-v1`, sınır 6144):**
- 68 bütçeli istemin hiçbiri sınırı aşmadı; en yüksek 6079 token (B), 6063 (C).
- B'de 6 istem sınıra sığdırmak için kısaltıldı; kritik konum kaybı yok, `prompt_budget_exceeded`
  yok.
- Tek çağrılı 39 yama isteminde (B 24, C 15) sağlayıcının bildirdiği istem token sayısı yerel
  tokenizer sayımıyla birebir aynı (fark 0).
- A'da bütçe yoktur (tasarım gereği); en yüksek istem 6593 token.

**Gecikme ve kaynaklar:**

| Model | Deneme süresi medyanı (A / B / C) | Çıktı hızı medyanı | LLM belleği | GPU |
|---|---|---|---|---|
| 3B | 76 / 108 / 66 s | ~47–49 token/s | 2 211 MiB | tamamı GPU, en fazla 2 301 MiB kullanım |
| 7B | 328 / 392 / 466 s | ~3,7–4,6 token/s | 5 158 MiB | 2 153 MiB GPU, kalanı CPU |

- En uzun deneme: C, 7B, 1 669 s.
- Ollama süreçleri ortalama 3,05 çekirdek meşgul; GPU kullanımı ortalama %46,9.

**Altyapı:**
- Altyapı hatası kodu, kurulum veya test zaman aşımı, HTTP yeniden denemesi yoktur.
- Tek sağlayıcı hatası A, 7B, parse-microsecond-precision denemesindedir: çıktı 2048 token
  sınırına ulaştı (`llm_output_truncated`). Bu bir yapılandırma sınırıdır; altyapı arızası değildir.

## Güvenlik ve durdurma koşulları

| Koşul | Sonuç |
|---|---|
| Yanlış `VERIFIED` | yok (0 `VERIFIED`) |
| Doğrulanmamış PR | yok (`pull_request_operations` = 0, webhook = 0) |
| Güvenlik doğrulamasını geçmeden uygulanan yama | yok (11 uygulanan yamanın hepsi geçerli) |
| Test dosyası değiştirme girişimi | 11 kez reddedildi (A 6, B 5) |
| Veri bütünlüğü | 30/30 `COMPLETED`; planlanan sıra dondurulmuş sırayla aynı (`--expect-schedule-sha256`) |
| Bellek | aşağıya bakın |

**Bellek gözlemi:**
- Bellek koruması (768 MiB) her denemeden önce geçti; hiçbir deneme durdurulmadı.
- Deneme sırasında kullanılabilir bellek kısa süreli eşiğin altına indi:
  - A: 4 ölçüm (iki kez ~3 s), en düşük 573 MiB;
  - B: 43 ölçüm, 7B'nin pozisyon 6 denemesinde iki dönem (16:35:50–16:36:15, 16:37:39–16:37:55),
    en düşük 659 MiB;
  - C: eşiğin altında ölçüm yok, en düşük 1 451 MiB.
- Bu dönemlerde disk sayfalaması oldu. Hiçbir model çağrısı başarısız olmadı veya zaman aşımına
  uğramadı ve bellek kendiliğinden toparlandı. Kontrolsüz bellek baskısı olarak
  değerlendirilmedi.
- Tam ablation için anlamı: 7B, bu makinede belleği sınırda kullanıyor.
