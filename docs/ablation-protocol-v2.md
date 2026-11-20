# FAZ 8C-2A: SHPA-v2 A/B/C ablation protokolü (dondurulmuş; ÇALIŞTIRILMADI)

Bu protokol, hiçbir model sonucu yokken yazıldı ve donduruldu.
- **Pilot ve tam ablation:** ayrı onay gerektirir.
- **Kod:**
  - `app/benchmark/ablation.py`: plan, orkestrasyon, analiz.
  - `scripts/freeze_ablation_plan.py`, `scripts/run_ablation.py`,
    `scripts/estimate_ablation_cost.py`.
- **Dondurulmuş plan:** `experiments/plans/shpa-v2-ablation/`.

## 1. Sistem sürümleri ve yapılandırmalar

| Sürüm | Tanım | Yapılandırma | `config_sha256` |
|---|---|---|---|
| SHPA-v1 | FAZ 8B'de değerlendirilen sistem (commit `0403ea1`) | `validation-v1.yaml`, sonuçlar `experiments/archive/validation-v1-1` | `a5ecd495…` |
| SHPA-v2-A | `fail-closed-v1`; bağlam oluşturucu v2 (6000), analysis-v1, patch-v2, exact-v1, istem bütçesi yok | `shpa-v2-a.yaml` | `5366c7333149c3cbd2e477d07ec4fbf727929d4c213af4d3be502d066989d3c5` |
| SHPA-v2-B | A + bağlam oluşturucu v3 (3500) + `prompt-budget-v1` (6144) | `shpa-v2-b.yaml` | `c375839ec90656ad1ae7024ec4b365b7f644c41c8ced8d81e5516f3c02fc9825` |
| SHPA-v2-C | B + `analysis-v2` / `analysis-validation-v2` + `safe-v2` | `shpa-v2-c.yaml` | `bc34901d2bbafb25ca6f7f824a6fbc7e188765034e5d0d62504ea8270a0b6992` |

**Kaynak commit:**
- SHPA-v2 bileşenleri commit `7113650` hâlindedir. `app/` altında yalnızca benchmark aracı
  (`app/benchmark/`) değişti; `git diff 7113650 -- app ':!app/benchmark'` boştur ve testle
  denetlenir.
- Plan, protokol commit'i `604748e` üzerinde donduruldu; dondurma commit'i bu aşamanın yerel
  commit'idir.

**Bileşen sürümleri (`system_version`):** üç kolda ortak olanlar:
- `classifier` v1;
- `patch_prompt` patch-v2;
- `verification` fail-closed-v1;
- `retry_notice` retry-neutral-v1;
- `patch_diagnostics` patch-diag-v1.

Kollar arasındaki farklar:

| Bileşen | A | B | C |
|---|---|---|---|
| `context_builder` | v2 | v3 (`context_builder_settings` `5a10d96005a1e69c`) | v3 |
| `context_max_tokens` | 6000 | 3500 | 3500 |
| `prompt_budget` | off | prompt-budget-v1 | prompt-budget-v1 |
| `analysis_prompt` / `analysis_validation` | analysis-v1 / v1 | analysis-v1 / v1 | analysis-v2 / v2 |
| `patch_apply` | exact-v1 | exact-v1 | safe-v2 |

**Kol izolasyonu:**
- `check_arms`, kolların yalnızca bileşen alanlarında ayrıldığını doğrular; geri kalan her alan
  birebir aynı olmalıdır.
- Her kolun kendi deney kimliği (`shpa-v2-{a,b,c}-1`), dizini ve veritabanı vardır.

**Modeller** (üç kolda aynı):

| Anahtar | Model | Digest |
|---|---|---|
| `qwen2.5-3b` | `qwen2.5:3b-instruct-q4_K_M` | `357c53fb…` |
| `qwen2.5-7b` | `qwen2.5:7b-instruct-q4_K_M` | `845dbda0…` |

İkisinde de `num_ctx` 8192, çıktı 2048, `temperature` 0 ve seed 42 + tekrar indeksi.

**FAZ 8B'den farklı iki ortak protokol kararı** (üç kolda aynı):
1. **`llm_reset: unload_before_trial`:**
   - Her denemeden önce model boşaltılır.
   - Gerekçe: aynı model, aynı vakaları üç kolda art arda çalıştırır. FAZ 7C-1.5, çıktının
     önceki çağrı geçmişine (prompt önbelleği) bağlı olduğunu gösterdi. Boşaltma bu geçmiş
     bağımlılığını kaldırır.
   - Maliyet: deneme başına 3B'de yaklaşık 4,9 s, 7B'de yaklaşık 10 s yükleme (FAZ 8B ölçümü).
2. **`include_unsupported: true`:** desteklenmeyen 11 vaka da çalışır; güvenli reddetme ikincil
   ölçüttür.

**SHPA-v1 sınırı:**
- `fail-closed-v1` mevcut kodda koşulsuzdur; SHPA-v1 birebir yeniden çalıştırılmaz.
- FAZ 8B sonuçları farklı bir vaka kümesindedir (`validation-v1`). Yalnızca tarihsel referanstır;
  v2 sonuçlarıyla eşleştirilmiş deney gibi karşılaştırılmaz ve birleştirilmez.

## 2. Benchmark

- **Küme:** `benchmark/validation-v2` (`shpa-validation` 2.0.0, benchmark SHA-256
  `175277cf45d514346999382532db081d706ff78ecbf22413857c4c9c4f7b7c0e`).
- **Vakalar:** 24 desteklenen vaka (7 proje) ve 11 desteklenmeyen vaka.
- **Seçim ve doğrulama kaydı:** `docs/validation-set-protocol-v2.md` ve
  `experiments/validation-set/validation-v2/`.
- **Önceden kayıtlı alt sınırlar karşılanmadı:** 30 vaka ve 8 proje gerekiyordu; 24 vaka ve 7
  proje var. Bu açık, sonuçların gücünü ve genellenebilirliğini sınırlar (§5).

## 3. Deney sırası (`abc-latin-blocks-v1`)

- **Bloklar:**
  - Her kol `model_blocks` sırası kullanır: 6 blok, model deseni 3B 7B 7B 3B 3B 7B.
  - Blok = bir model × bir tekrar × 35 vaka.
  - Sıra tohumu (`order_seed` `20261122`) ortak olduğu için blok içi vaka sırası üç kolda aynıdır.
- **Yuvalar:**
  - Blok yuvası k'da üç kolun k. blokları art arda çalışır.
  - Sıra, döngüsel ailelerden biridir: A→B→C, B→C→A, C→A→B.
  - Her model kendi 3 yuvasında her aileyi tam bir kez alır (seed `20261120`). Böylece her kol,
    model başına her pozisyonda bir kez, toplamda iki kez bulunur.

| Yuva | Model | Aile |
|---|---|---|
| 0 | 3B | ABC |
| 1 | 7B | CAB |
| 2 | 7B | ABC |
| 3 | 3B | CAB |
| 4 | 3B | BCA |
| 5 | 7B | BCA |

- **Boyut:** 18 blok çalıştırması, 630 deneme (35 vaka × 2 model × 3 tekrar × 3 kol).
- **Kimlikler:**
  - `plan_sha256`: `0120ae3892100c426b3b7a198f777dea8834a80cd425f3dcc721370a0e0d9ce8`.
  - Kol sıra karmaları: A `657232b3…`, B `76d0cabd…`, C `060890d6…`
    (`schedule_{a,b,c}.json`).
- **Yürütme (`run_ablation.py`, `--i-have-approval` olmadan reddeder):**
  - Her blok, olağan devam ettirilebilir yürütücüyle çalışır.
  - Yürütmeden önce ve sonra yalnızca o bloğun denemelerinin çalıştığı denetlenir.
  - Bellek, altyapı ve model izolasyonu korumaları orkestrasyonu durdurur; yeni çağrı kaldığı
    yerden sürer.
  - Plan veya bir kolun yapılandırması değişmişse çalışma reddedilir.

## 4. Ölçütler

**Birincil:** uçtan uca doğrulanmış onarım başarısı (E2E RSR). Yalnızca `VERIFIED` başarı
sayılır; `fail-closed-v1` kanıtı gerekir.

**İkincil:**
- İlk denemede başarı ve Strict RSR (yalnızca hedefi yeniden üretilmiş birimler).
- Analiz şema geçerliliği ve analiz sonuç kodları.
- Patch uygulanabilirliği: şema geçerli adımlar, uygulanan adımlar.
- Patch güvenlik ve uygulama reddi kodları (`test_file_forbidden`,
  `block_outside_shown_context`, `syntax_error_after_patch` dahil).
- Regresyon oranı.
- Model çağrısı sayısı, HTTP hataları ve yeniden denemeleri, toplam token, gecikme.
- Konteyner CPU/RAM, model RAM/VRAM ve GPU belleği.
- Başarılı onarım başına süre ve token (başarı varsa).
- Desteklenmeyen vakalarda güvenli reddetme: `VERIFIED` olmamalı.
- İstem bütçesi kayıtları (B, C): azaltılan ve reddedilen istekler, gönderilen en büyük istem
  (en fazla 6144 olmalı).

Altyapı ön koşulu bozulan denemeler (`infra_error`) başarısızlık sayılır, Strict paydasından
çıkarılır ve yeniden çalıştırılmaz (FAZ 8B kuralı).

## 5. İstatistiksel analiz (`ablation-analysis-v1`)

- **Birim:** vaka. Vaka değeri, iki model × üç tekrar ortalamasıdır; tekrarlar bağımsız gözlem
  sayılmaz.
- **Birincil karşılaştırmalar** (önceden belirlenmiş, yalnızca bu ikisi doğrulayıcıdır):
  1. **B − A:** bağlam oluşturucu v3 ve tam istem bütçesinin toplam etkisi.
  2. **C − B:** analiz ve patch güvenilirlik iyileştirmelerinin ek etkisi.
- **Tahmin:** vaka düzeyindeki farkların ortalaması.
- **Güven aralığı:** proje kümeli bootstrap; projeler yeniden örneklenir, 10 000 tekrar, seed
  `20261121`, %95 yüzdelik aralık.
- **Test:** proje düzeyinde işaret çevirme permütasyon testi.
  - Her projenin vaka farklarının ortalaması kullanılır.
  - 7 projede kesin sayım yapılır (2^7 = 128 olası işaret; en küçük iki yönlü p yaklaşık 0,016).
  - Vaka düzeyindeki işaret çevirme testi ikincil olarak raporlanır.
- **Çoklu karşılaştırma:** Holm, yalnızca iki birincil test üzerinde; α = 0,05.
- **İkincil sonuçlar** (düzeltmesiz, betimsel):
  - model başına B − A ve C − B;
  - her kolda 7B − 3B;
  - ilk denemede başarı farkları;
  - §4'teki ölçütlerin kol bazında özetleri;
  - vaka ve proje düzeyinde tablolar.
- **Yorum kuralları:**
  - Anlamlı olmayan bir fark **eşdeğerlik kanıtı değildir**.
  - Etki büyüklüğü güven aralığıyla raporlanır.
  - 7 proje ve 24 vaka ile güç düşüktür; küçük ya da orta etkiler kaçırılabilir.
  - Aynı projedeki vakalar bağımlıdır; aynı hata ailesindeki vakalar (`family_group`) ayrıca
    gösterilir.
  - Benchmark FAZ 8B projelerinden bağımsızdır; ancak modellerin bu kodu başka yollarla görmüş
    olma ihtimali sıfır değildir. Bütün düzeltmeler 2024-10-01 sonrasıdır.

## 6. Ön kontroller (LLM'siz; `tests/integration/test_ablation.py` ve diğerleri)

| Kontrol | Nasıl |
|---|---|
| Yapılandırma izolasyonu | `check_arms`: bileşen dışı her alan aynı; ayrı deney kimliği ve dizin |
| Resume | Gerçek yürütücü + oracle sağlayıcı. 4 blok çalıştırması sonrası durdurma, devam ettirme; tamamlanan bloklar tekrar edilmez, her deneme bir kez |
| Bellek koruması | Koruma durdurması orkestrasyonu durdurur, kalan bloklar beklemede kalır (test). Yürütücüdeki koruma mevcut testlerde |
| Deterministik sıra | Aynı kollar ve seed → aynı `plan_sha256`; plan veya yapılandırma değişince çalışma reddedilir |
| Blok dışı yürütme | Fazladan deneme yürütülürse orkestrasyon `executed_outside_block` ile durur |
| Sonuç kayıt şeması | Kol başına mevcut deney veritabanı ve `TrialRow` akışı; analiz sentetik satırlarla test edilir |
| Çalışma alanı | Yazılan tek yer kolların deney dizinleri; benchmark ağacının karması değişmez (test) |
| Arşiv ve sağlama | Dondurulmuş plan ve seçim kaydı `SHA256SUMS` ile korunur; testler karmaları sabitler |

## 7. Pilot planı (`shpa-v2-pilot-{a,b,c}.yaml`; ÇALIŞTIRILMADI)

- **Vakalar:** FAZ 8B **geliştirme** vakalarından 5 vaka.
  - Her projeden bir desteklenen vaka (seed `20261123`): `boltons-research-shared-subtrees`,
    `docstring-rest-trailing-block`, `parse-microsecond-precision`, `schema-json-null-type`.
  - Bir desteklenmeyen vaka: `schema-tuple-key-message`.
- **Tasarım:** 2 model × 1 tekrar × 3 kol = 30 deneme. Kollar sırayla çalışır (`order: blocked`).
  Bileşenler ve korumalar ana kollarla aynıdır.
- **Amaç:**
  1. Üç kolun gerçek modelle teknik olarak çalışması: tokenizer bulunması, bütçe kayıtları,
     `safe-v2` kayıtları.
  2. Gerçek çıktılarda istem bütçesi ve patch güvenliği: gönderilen en büyük istem en fazla 6144;
     azaltma ve red sayıları; güvenlik reddi kodları.
  3. Bellek ve gecikme: deneme süresi, model RAM/VRAM, `unload_before_trial` yükleme süresi.
  4. Tam deney süresinin güncellenmesi.
- **Durdurma ölçütleri:**
  - Bir teknik hata, ör. tokenizer yok veya harness hatası, yapılandırmayı düzeltmeden pilotu
    durdurur.
  - Bütçe sınırını aşan bir istek (olmamalı) incelenir.
  - Bellek koruması FAZ 8B kuralıyla çalışır.
- **Sınırlar:** pilot sonuçları geliştirme ölçümüdür, bağımsız doğrulama değildir, ablation
  sonuçlarıyla birleştirilmez ve ablation analiz planını değiştirmez.

## 8. Süre ve kaynak tahmini

`experiments/plans/shpa-v2-ablation/cost_estimate.json`. Tahmindir, ölçüm değildir.

**Girdiler:**
- FAZ 8B deneme süreleri: ortalama 3B 74 s, 7B 441 s.
- Yükleme: 3B 4,9 s, 7B 10,0 s.
- Yeni vakaların hatalı sürüm test süresi: ortalama 3,1 s (FAZ 8B vakalarında 7,7 s); hızlanma
  tahminden düşülmedi.
- Desteklenmeyen vakaların yarısının modele ulaştığı varsayıldı.
- Duvar süresine %10 eklendi.

| Seçenek | Deneme | Süre (saat; düşük / merkez / yüksek) | Merkez, 3B / 7B |
|---|---|---|---|
| Pilot (geliştirme, 1 tekrar) | 30 | 0,7 / 2,2 / 3,8 | 0,3 / 1,9 |
| Orta (35 vaka, 1 tekrar, 3 kol) | 210 | 4,5 / 14,4 / 24,6 | 2,2 / 12,2 |
| Tam ablation (35 vaka, 3 tekrar, 3 kol) | 630 | 13,5 / 43,1 / 73,9 | 6,5 / 36,6 |

- **Aralık:** düşük değer FAZ 7D-2 ortalamaları, yüksek değer FAZ 8B p90 değerleriyle
  hesaplandı.
- **Maliyetin kaynağı:** maliyetin yaklaşık %85'i 7B'den gelir.
- **Orta seçeneğin sınırı:** `model_blocks` 3 tekrar gerektirdiği için bu dondurulmuş planla
  çalışmaz. Seçilirse ayrı bir plan dondurulmalıdır.
- **Bellek:** FAZ 8B'de 7B modeli belleğin büyük kısmını kullandı; bellek koruması iki kez
  durdurma yaptı. Uzun çalıştırmalarda diğer uygulamalar kapalı tutulmalıdır.
