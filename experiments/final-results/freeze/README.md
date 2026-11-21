# Son deneylerin ön kaydı ve sistem dondurma (proje kapanışı, 2026-11-21)

Bu dizin, gerçek LLM denemelerinden **önce** yazıldı ve commit'lendi. Buradaki hiçbir karar deney
sonucuna göre değiştirilmez.

## Dondurulan sistem

- **Temel commit:** `316000b` (FAZ 8C-2D-1). Kod, prompt, yama politikası ve model yapılandırması
  bu commit'ten sonra değiştirilmez.
- **Kollar:** `shpa-v2-{a,b,c}-r3` bileşenleri.
  - **A:** context builder v2, analysis-v1, exact-v1, istem bütçesi yok. İstem kırpılması
    engellenmez, yalnızca `prompt-diag-v1` ile teşhis edilir.
  - **B:** context builder v4 (3500 token), `prompt-budget-v1` (tam istem ≤ 6144).
  - **C:** B + analysis-v2 / `analysis-validation-v3` + `safe-v2` uygulama politikası.
  - **Üç kolda ortak:** `reversible-v2`, `prompt-diag-v1`, `memory-guard-v2`, `fail-closed-v1`,
    model yalıtımı.
- **Modeller:** `qwen2.5:3b-instruct-q4_K_M` (`357c53fb…`), `qwen2.5:7b-instruct-q4_K_M`
  (`845dbda0…`).
  - temperature 0, seed 42;
  - `num_ctx` 8192, en fazla 2048 çıktı token'ı;
  - zaman aşımı 600 s.
- **`parse` vakası** için yeni bağlam algoritması geliştirilmedi.
- **Dondurma kaydı:** `freeze_manifest.json`. İçinde dosya karmaları, deney sırası, model
  özetleri ve LLM'siz ön kontrol sonucu var. Bu dosya, ön kayıt commit'inden sonra
  `scripts/freeze_manifest.py` ile üretildi.

## Deneyler ve sıra (en fazla 54 gerçek deneme)

| Adım | Deney | Vakalar | Deneme |
|---|---|---|---|
| 1–3 | Geliştirme pilotu r3: `shpa-v2-pilot-{a,b,c}-r3-1` | `benchmark/validation-v1`, FAZ 8B geliştirme vakaları (4 desteklenen + 1 desteklenmeyen) | 3 × 10 |
| 4–6 | Bağımsız değerlendirme: `shpa-v2-eval-{a,b,c}-r3-1` | shpa-validation 2.1.0'dan seçilen 4 vaka (3 desteklenen + 1 desteklenmeyen) | 3 × 8 |

- Her kol ayrı bir deney oturumudur. Sıra: A, B, C.
- Kol içi sıra dondurulmuş `schedule.json` dosyasındadır; `--expect-schedule-sha256` ile
  zorlanır.
- Değerlendirme, pilot tamamlandıktan sonra başlar.
- 102 ve 936 denemelik planlar çalıştırılmaz.

## Bağımsız değerlendirme alt kümesinin seçimi

- **Kural:** `scripts/select_eval_cases.py`, tuz `shpa-final-eval-1`; çıktısı
  `eval_selection.json`.
- **Yalnızca manifest bilgisi kullanıldı:** destek durumu ve `family` alanından proje adı.
  shpa-validation 2.1.0 üzerinde daha önce hiçbir model çalıştırılmadı; seçimde hiçbir model
  sonucu okunmadı.
- **Bütçe:** 24 deneme = 4 vaka × 3 kol × 2 model × 1 tekrar.
  - Bütün A/B/C × 3B/7B kombinasyonları aynı vakalarda çalışır, eşleştirme tamdır.
  - Bu bütçe yalnızca 4 vakaya yeter. Daha fazla vaka için kombinasyon veya kol düşürmek
    gerekirdi; tam eşleştirme tercih edildi.
- **Katmanlar:** 3 desteklenen + 1 desteklenmeyen vaka, dördü farklı projeden.
  - Desteklenmeyen vaka güvenli reddi ölçer; LLM'e gitmeden reddedilmesi beklenir.

| Vaka | Proje | Destek |
|---|---|---|
| `cachetools-merge-branch-gaoflow-fix-tlru` | cachetools | desteklenen |
| `webvtt-py-hls-segment-boundaries-and-empty` | webvtt-py | desteklenen |
| `xmltodict-validate-xml-comments` | xmltodict | desteklenen |
| `pyasn1-asdatetime-incorrect-fractional-seconds-parsing` | pyasn1 | desteklenmeyen |

## Durdurma ve devam kuralları

**Hemen durulur ve sonuç olduğu gibi raporlanır:**
- kanıtsız `VERIFIED` veya kanıtı tutarsız bir doğrulama kaydı;
- güvenlik doğrulamasını geçmemiş ama uygulanmış bir yama;
- test dosyası değişikliğinin uygulanması;
- herhangi bir PR veya webhook işlemi;
- planlanan sıranın dondurulmuş sırayla eşleşmemesi;
- kontrolsüz bellek baskısı (model çağrısının bellek yüzünden başarısız olması).

**Bellek koruması (`memory-guard-v2`) kaynaklı durma:**
- Bu kontrollü bir durmadır: deneme sonuç üretmeden `PENDING` kalır.
- Kullanılabilir bellek eşiğin (768 MiB) üstüne çıkınca aynı deney `--resume` ile sürdürülür.
- Bir deney için en fazla 2 devam yapılır; üçüncü durmada deney durdurulur.
- Devam, sonucu bilinen bir denemeyi tekrar çalıştırmak değildir. Tamamlanan denemeler
  yeniden çalıştırılmaz.

**Değiştirilmeyen sonuçlar:**
- Altyapı hatası, zaman aşımı, sağlayıcı hatası veya model reddi ile biten denemeler
  kendi kodlarıyla kalır. Yeniden çalıştırılmaz, başarı ya da normal başarısızlık olarak
  yeniden sınıflandırılmaz.
- Hiçbir deneme sonucuna göre seçilerek tekrar çalıştırılmaz.

## Analiz planı (betimsel)

- **Birim:** deneme. Her (kol, model, vaka) için tek tekrar vardır.
- **Pilot ve değerlendirme:** ayrı tablolarda raporlanır, birleştirilmez.
- **Ölçümler:**
  - doğrulanmış uçtan uca onarım (`VERIFIED` + fail-closed kanıt);
  - ilk denemede başarı (ilk yama denemesiyle doğrulanan);
  - analiz şema geçerliliği ve doğruluğu (referans düzeltmenin dosyasını hedefleme);
  - yama üretim, şema ve uygulama oranları;
  - güvenlik retleri;
  - hata türlerine göre başarısızlık;
  - token, istem teşhisi ve kırpılma şüphesi;
  - gecikme ve çağrı sayısı;
  - RAM, GPU ve VRAM kullanımı.
- **Karşılaştırmalar:** 3B–7B ve A–B–C.
- **Belirsizlik:**
  - oranlar için Wilson %95 güven aralığı;
  - eşleşik farklar için uyumsuz çift sayıları.
- **Hipotez testi yapılmaz.** İstatistiksel anlamlılık veya genelleme iddiası yoktur.
