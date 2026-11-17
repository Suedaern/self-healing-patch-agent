# Errata ve doğrulama notları: `strategy-ablation-v1-1` (FAZ 7C-2)

FAZ 7D-0'da yapılan salt okunur denetimin sonuçlarıdır.

- **Kaynak:** `experiments/archive/strategy-ablation-v1-1/`. Arşiv ve ham veri değiştirilmedi.
- **Ayrıntılı kayıt:** tüm sayılar `audit.json` dosyasındadır. Betikler `scripts/` altındadır.
- **Yeniden üretim:** `python scripts/audit_7c2.py.txt <arşiv> <çıktı.json>` (`.txt` uzantısını
  kaldırarak).

**Önceden kayıtlı E2E sonuçları değişmez:**
- B − A: +0,075, GA [0,020; 0,136], p 0,027, Holm p 0,055.
- C − B: −0,048, p 0,221.

Bu dosyadaki her ek analiz **deney sonrası (post hoc)** yapılmıştır. Hiçbiri doğrulayıcı test
olarak kullanılmamalıdır.

## E1. Sessiz HTTP yeniden denemeleri (FAZ 7C-2 raporunda eksik)

**Raporda yazan:** 6 başarısız LLM çağrısı vardı: 4 HTTP 500, 2 kesik çıktı.

**Doğru ve eksiksiz durum:** çalıştırma log'unda 11 adet `llm request failed, retrying` uyarısı
vardır. Bunların dağılımı:
- **4 uyarı:** 4 başarısız HTTP 500 çağrısına aittir. Her biri bir kez yeniden denendi ve yine
  başarısız oldu; bu çağrılar kayıtlarda görünür.
- **7 uyarı:** 7 patch çağrısına aittir. Bu çağrılarda ilk HTTP isteği 500 döndü ("token repeat
  limit reached"), yeniden deneme ise başarılı oldu. Çağrı kayıtlarında bu deneme görünmez.
  - **Nasıl bulundu:** `patch_records.generation_ms − llm_latency_ms` farkı 8,9–11,1 s'dir; diğer
    833 patch kaydında bu fark ≤ 54 ms'dir.
  - **Kayıt boşluğu:** kaydedici yalnızca son HTTP denemesinin gecikmesini ve token'larını tutar.
    Kaydedilmeyen model süresi toplam yaklaşık 69,5 s'dir.

Etkilenen birimler:

| Birim | Strateji | Deneme | Deneme sonucu |
|---|---|---|---|
| `nam-02` #0, #1, #2 | C | 2 | **başarılı** (üçü de) |
| `mnf-03` #2 | B | 1 | başarısız |
| `mnf-03` #1 | A | 1 | başarısız |
| `mnf-03` #2 | C | 1 | başarısız |
| `imp-03` #1 | C | 2 | başarısız |

**Yorum:**
- **Davranış eşitti:** yeniden deneme davranışı (`llm_max_retries=1`) üç stratejide aynıdır;
  protokol ihlali yoktur.
- **Ama sonuç etkilendi:** C'nin 3 başarısı, yeniden denenmiş bir çağrının çıktısına dayanır.
  Aynı birimlerde B'nin `nam-02` #1 denemesi, yeniden denemesi de başarısız olduğu için
  `provider_error` ile bitmiştir.

**Duyarlılık (post hoc):** herhangi bir LLM çağrı anomalisi görülen 9 birim (vaka#tekrar), üç
stratejiden birlikte çıkarıldı; kalan 414 deneme analiz edildi.

| Karşılaştırma | Fark | GA | p | Holm p |
|---|---|---|---|---|
| B − A | +0,078 | [0,014; 0,125] | 0,047 | 0,094 |
| C − B | −0,071 | [−0,125; 0,000] | 0,102 | 0,102 |
| C − A | +0,007 | [−0,064; 0,074] | 1,000 | — |

Yön değişmiyor.

**Gelecek sürüm için not (uygulanmadı):** HTTP yeniden denemeleri çağrı kaydına ayrı satır
olarak yazılmalıdır.

## E2. Strict analizleri deney sonrasında eklendi

Dondurulmuş analiz (`strategy-analysis-v2`) iki şeyi içeriyordu:
- eşleştirilmiş testleri yalnızca **E2E** başarısı için;
- Strict RSR'yi strateji başına **betimsel** oran olarak.

Aşağıdakiler deney bittikten sonra `supplementary_analysis.json` içinde hesaplandı:
- Strict için eşleştirilmiş farklar, GA, p ve Holm p;
- ilk deneme başarısı için eşleştirilmiş testler;
- Cohen dz.

Bu değerler **ön kayıtlı değildir**. Örneğin "B − A Strict Holm p = 0,047" doğrulayıcı bir sonuç
olarak sunulmamalıdır. FAZ 7C-2 raporunun 5. bölümündeki tabloda bu satırlar ön kayıtlı
satırlarla yan yana verilmişti; doğru okuma "ek analiz" şeklindedir.

## E3. E2E ve Strict paydaları

- **E2E paydası:** her stratejide 147 deneme. Hiçbir deneme çıkarılmaz.
- **Strict paydası:** `outcome-taxonomy-v1` içindeki `STRICT_DENOMINATOR` kümesine giren
  denemeler.
  - Bu küme şunları **dışlar**: sağlayıcı hataları, çıktı sınırı aşımları ve analiz
    aşamasındaki model reddi.
  - Gerekçe: bu denemelerde onarım döngüsü değerlendirilebilir bir patch aşamasına ulaşamamıştır.

| Strateji | Strict paydası | Dışlananlar |
|---|---|---|
| A | 144 | `mnf-03` #0, #2 (`provider_error`); `dep-02` #1 (`model_declined_analysis`) |
| B | 144 | `imp-07` #1, #2 (`output_truncated`); `nam-02` #1 (`provider_error`) |
| C | 146 | `mnf-03` #1 (`provider_error`) |

- **Eşleştirilmiş Strict birimleri:** iki stratejide de uygun olan birimler kullanıldı.
  - B − A: 141 birim, 49 vaka.
  - C − B: 143 birim, 49 vaka.
  - C − A: 143 birim, **48 vaka**. `mnf-03`'ün ortak uygun birimi yoktur.
- **Not:** taksonomi belge dizesinde "MODEL_DECLINED uygun" yazar. Bu ifade onarım sonucu
  düzeyindeki redde (`model_declined_patch`) karşılık gelir. Analiz aşamasında reddeden deneme
  onarım sonucuna ulaşmaz ve paydaya girmez. Kodda değişiklik yapılmadı.
- **Dikkat:** `provider_error` denemelerinin nedeni modelin tekrar döngüsüdür. Yani bunlar bir
  anlamda model başarısızlığıdır. Strict bunları dışlar, E2E başarısız sayar. Ön kayıtlı
  birincil ölçüt E2E'dir.

## E4. B stratejisinin başarı sayılarının uzlaştırılması

- **Toplam:** B 55 başarı = 43 (1. deneme) + 9 (2. deneme) + 3 (3. deneme). A 44 başarı, hepsi
  1. denemede.
- **Fark:** 55 − 44 = 11 = +12 (B'nin sonraki deneme başarıları) − 1 (1. deneme farkı, 43 − 44).

Birim düzeyinde (147 birim; A sonucu × B sonucu):

| | B başarısız | B 1. denemede | B 2. denemede | B 3. denemede |
|---|---|---|---|---|
| A başarısız | 90 | 2 | 8 | 3 |
| A başarılı | 2 | 41 | 1 | 0 |

- **1. deneme farkları:** 1. deneme prompt'u stratejiler arasında aynıdır. Buna rağmen 2 birimde
  yalnızca B, 2 birimde yalnızca A 1. denemede başarılıdır (`att-02` #0 ve `syn-04` #1 A lehine;
  `att-02` #2 ve `att-07` #0 B lehine). Bu farklar çağrı geçmişi değişkenliğidir.
- **Aynı birimde farklı deneme:** 1 birimde (`att-07` #2) A 1. denemede başarılı, B ise 1.
  denemede başarısız olup 2. denemede başarılıdır.
- **Raporla tutarlılık:** raporun "11 fazladan başarının 12'si 2. ve 3. denemelerden geliyor"
  ifadesi bu tabloyla tutarlıdır. "B iyi / A iyi" vaka sayıları (8 / 1) vaka ortalamalarına
  göredir.
- **Payda farkı:** `summary.json` → `first_attempt_sr` alanı Strict paydasını kullanır (B:
  43/144 = 0,2986). Rapor 1. deneme başarısını 43/147 olarak vermiştir; ikisi de doğrudur ama
  paydaları farklıdır.

## E5. Rapor tablosunda belirsiz sütun adları (FAZ 7C-2 raporu, 4. bölüm)

- **"B iyi / A iyi (vaka)" sütunu:** her satırda "ikinci strateji daha iyi / birinci strateji
  daha iyi" anlamındadır.
  - C − B satırı: C 4 vakada, B 8 vakada daha iyi.
  - C − A satırı: C 6, A 4.
- **"01 / 10" sütunu:** "birinci başarısız ve ikinci başarılı / birinci başarılı ve ikinci
  başarısız" birim sayılarıdır.

## E6. Regresyonlar

- **Dağılım:** 13 `REGRESSION` kaydının **hepsi** tek bir vakadadır: `ast-06-mutable-default`.
  Bu vaka sonradan eklenen 4 vakadan biridir. Stratejilere dağılımı A 3, B 7, C 3.
- **Neden regresyon sayıldı:**
  - Vakada iki test vardır. Baseline'da `test_existing_list` geçiyor, hedef test
    `test_independent_calls` başarısızdır.
  - Patch'ler hedef testi geçirmek için fonksiyonun davranışını bozar. Örneğin `return [item]`
    7 kez, `return items[-1:]` 2 kez görüldü.
  - Bu patch'lerle daha önce geçen `test_existing_list` başarısız olur (`new_failures`).
  - Sınıflandırma doğrudur: "önceden geçen test artık başarısız". Bir sınıflandırıcı hatası yoktur.
  - 11 kayıtta hedef test düzeliyor; 2 kayıtta (B, `ast-06` #0, 2. ve 3. deneme) hedef test de
    başarısız kalıyor.
- **Yorum:** regresyon oranlarının stratejiler arası farkı tek bir vakanın tekrarlarından gelir.
  B'nin 7 kaydı, aynı vakada birden çok denemeden kaynaklanır. Strateji düzeyinde regresyon
  farkı yorumlanmamalıdır.

## E7. "Uygulanıp testte başarısız" sayıları (rapor, 8. bölüm)

Bu satır, uygulanmış patch'lerin altyapı hatası dışındaki tüm doğrulanmamış test sonuçlarını
içerir: `TESTS_FAILED`, `REGRESSION` ve `INSTALL_FAILED`. Yalnızca pytest başarısızlıklarını
saymaz.

## Değişmeyenler

- Ham deney verileri, arşiv dosyaları ve `SHA256SUMS` değişmedi.
- Ön kayıtlı analizin (`strategy_analysis.json`) değerleri değişmedi.
- FAZ 7C-2 raporundaki diğer sayılar denetimle uyumludur.
