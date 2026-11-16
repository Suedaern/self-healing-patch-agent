# Metrik Tanımları

Bu belge benchmark deneylerinde raporlanan metriklerin matematiksel tanımlarını, paylarını,
paydalarını ve hariç tutulan durumları verir. Uygulama: `app/benchmark/metrics.py`
(deneme düzeyi) ve `app/services/metrics_summary.py` (Strict RSR ve patch adımı oranları için
**tek kaynak**; benchmark modülü aynı fonksiyonları çağırır, ayrı bir hesaplama yapmaz).

## 1. Gösterim

Bir koşul hücresi $g$ = (model, geri bildirim, format) için:

- $T_g$: hücredeki tüm planlanmış denemeler.
- $T_g^{S}$: **desteklenen** vakalara ait denemeler; kapsam dışı vakalar ayrı raporlanır (§6).
- $E_g \subseteq T_g^{S}$: **yürütülmüş** denemeler; durum `COMPLETED` (pipeline bitti) veya
  `ERROR` (altyapı/harness hatası). `SKIPPED` (ör. model kurulu değil) ve henüz çalışmamış
  (`NOT_RUN`) denemeler $E_g$'ye girmez; sayıları ayrıca yayımlanır.
- $o(t)$: denemenin sonuç sınıfı (§2); $V_g = \{t \in E_g : o(t) = \text{VERIFIED}\}$.
- $\text{EL} = \{\text{VERIFIED}, \text{PASSED\_UNVERIFIED\_BASELINE}, \text{FAILED\_MAX\_ATTEMPTS}, \text{MODEL\_DECLINED}\}$
  (FAZ 5 tanımıyla aynı), $L_g = \{t \in E_g : o(t) \in \text{EL}\}$.

## 2. Sonuç sınıfları (deneme düzeyi)

| Sınıf | Kaynak | Taksonomi grubu |
|---|---|---|
| `VERIFIED` | `repair_outcomes` | onarıldı |
| `PASSED_UNVERIFIED_BASELINE` | `repair_outcomes` | doğrulanmamış geçiş |
| `FAILED_MAX_ATTEMPTS` | `repair_outcomes` | **gerçek onarım başarısızlığı** |
| `MODEL_DECLINED` | `repair_outcomes` | modelin vazgeçmesi |
| `NOT_REPRODUCED` | `repair_outcomes` | denenmedi (yeniden üretilemedi) |
| `INFRA_ERROR`, `PROVIDER_ERROR`, `CANCELLED` | `repair_outcomes` | altyapı |
| `UNSUPPORTED_BY_CLASSIFIER`, `UNSUPPORTED_BY_MODEL` | `analysis_records` (döngüye girmedi) | denenmedi (desteklenmiyor) |
| `INVALID_OUTPUT` | `analysis_records` | geçersiz model çıktısı |
| `ANALYSIS_PROVIDER_ERROR`, `PIPELINE_FAILED` | analiz / run | altyapı |
| `HARNESS_ERROR` | deneme durumu `ERROR` | altyapı |
| `SKIPPED`, `NOT_RUN` | deneme durumu | yürütülmedi (paydaya girmez) |

Yalnızca denemenin **son** bağlandığı run sayılır; yarıda kesilip yeniden çalıştırılan bir
denemenin önceki run kayıtları metriklere girmez.

## 3. Başarı oranları

| Metrik | Tanım | Pay | Payda | Hariç |
|---|---|---|---|---|
| **Strict RSR** | $\lvert V_g\rvert / \lvert L_g\rvert$ | VERIFIED | EL'deki denemeler | altyapı, desteklenmiyor, yeniden üretilemedi, geçersiz çıktı, SKIPPED |
| **End-to-End RSR** | $\lvert V_g\rvert / \lvert E_g\rvert$ | VERIFIED | yürütülmüş **tüm** desteklenen denemeler | yalnızca SKIPPED ve NOT_RUN |
| **First-Attempt SR** | $\lvert\{t \in V_g : a^{*}(t) = 1\}\rvert / \lvert L_g\rvert$ | 1. denemede VERIFIED | EL | Strict RSR ile aynı |

$a^{*}(t)$: başarıya kadar kullanılan deneme sayısı (`attempts_to_success`).

- **Strict RSR**, modelin onarım döngüsüne gerçekten girdiği denemelerde onarım yeteneğini ölçer
  (altyapı ve kapsam dışı sonuçlar modelin aleyhine sayılmaz).
- **End-to-End RSR**, sistemin tüm veri kümesi üzerindeki uçtan uca başarısıdır: analizde
  düşen, altyapı hatası alan veya geçersiz çıktı üreten denemeler **başarısızlık** sayılır.
  Ana karşılaştırmalar (RQ1–RQ3) E2E RSR ile yapılır; Strict RSR yanında raporlanır.
- İkisi asla birleştirilmez ve her zaman pay/payda ile birlikte yayımlanır.

## 4. Patch ve test metrikleri

Patch adımı = bir `patch_records` satırı (LLM'in çağrıldığı, iptal edilmemiş adımlar:
$P = \{p : \text{llm\_calls}(p) \ge 1,\ \text{outcome}(p) \ne \text{CANCELLED}\}$).

| Metrik | Tanım |
|---|---|
| **Patch Generation Rate** | şemaya uygun ve vazgeçilmemiş patch / $\lvert P\rvert$ (FAZ 4 `summarize_patches`) |
| **Patch Application Rate** | güvenlik kontrollerinden geçip uygulanan patch / $\lvert P\rvert$ |
| **Schema Validation Rate** | `schema_valid` patch adımı / $\lvert P\rvert$ |
| **Regression Rate** | kararı `REGRESSION` olan patch'li test çalıştırması / kararı `INFRA_ERROR` olmayan patch'li test çalıştırmaları |
| **Average Attempts to Success** | $\text{mean}\{a^{*}(t) : t \in V_g\}$ |

Patch adımı oranları adım düzeyindedir; bir deneme birden fazla adım içerebildiğinden adımlar
bağımsız değildir ve güven aralıkları betimsel olarak yorumlanmalıdır.

## 5. Maliyet ve kaynak metrikleri

| Metrik | Tanım | Ölçüm kaynağı |
|---|---|---|
| **Repair Latency** (medyan, P90) | `repair_outcomes.total_repair_ms` (run başlangıcından sonuca) | monotonik saat |
| **Trial Latency** (medyan, P90) | denemenin duvar saati süresi (repo oluşturma dahil) | monotonik saat |
| **LLM Latency** | $\sum$ `llm_latency_ms` / $\sum$ `llm_calls` (analiz + patch) | sağlayıcı yanıt süresi |
| **Input/Output Tokens** | deneme başına toplam; yalnızca sağlayıcı tüm çağrılar için bildirdiyse | Ollama `prompt_eval_count` / `eval_count` |
| **Token coverage** | sağlayıcı token'ı bildiren denemeler / LLM çağrılan denemeler | — |
| **Container CPU/RAM** | test konteynerinin tepe belleği ve maksimum CPU %'si | `docker stats` örneklemesi (~1 s) |
| **LLM belleği / VRAM** | yüklü modelin `size` / `size_vram` değeri | Ollama `/api/ps` (deneme sonunda) |
| **GPU bellek kullanımı** | cihazda kullanılan bellek | `nvidia-smi`; yoksa `unavailable` |
| **LLM faz süreleri** (FAZ 7B) | deneme başına `load_ms`, `prompt_eval_ms`, `eval_ms`, `provider_total_ms` toplamı; bir çağrı bile bildirmediyse toplam `None` (eksik toplam süreyi olduğundan az gösterirdi) | Ollama `load_duration`, `prompt_eval_duration`, `eval_duration`, `total_duration` (ns → ms) |
| **Soğuk yükleme** (FAZ 7B) | modelin ilk ölçülen denemesinden önce bir kez gönderilen ısınma isteğinin `load_ms`'i; denemelere karışmaz (`summary.json` → `warmup`) | Ollama `load_duration` |
| **Zaman aşımları** (FAZ 7B) | üç ayrı sayaç: LLM çağrısı (`llm_timeout`), bağımlılık kurulumu (`install_status = timeout`), test fazı (`timed_out`) | sağlayıcı hata kodu, test kaydı |
| **Başarısızlık kodu** (FAZ 7B) | `VERIFIED` olmayan her deneme için tek bir makine-okunur neden; öncelik: harness istisnası > LLM zaman aşımı > diğer LLM hatası > kurulum zaman aşımı > test zaman aşımı > altyapı kodu > sonuç sınıfı | `trials.csv` → `failure_code` |
| **Tamamlanma süresi** | deneyin duvar saati süresi (`wall_clock_seconds`), denemelerin başlangıç/bitiş zamanları | UTC zaman damgaları |

Ölçülemeyen değerler `None` veya `"unavailable"` olarak kaydedilir; asla tahmin edilmez. LLM
sürecinin (Ollama) CPU kullanımı taşınabilir bir araçla ölçülemediğinden **ölçülmez** ve
`unavailable` olarak raporlanır.
Token tahminleri (`estimated_input_tokens`) ayrı kolondadır ve bu metriklere girmez.

## 6. Kapsam dışı vakalar

$T_g^{U}$ = kapsam dışı vakaların yürütülmüş denemeleri. Her vakanın `acceptable_outcomes`
listesi vardır (ör. `UNSUPPORTED_BY_CLASSIFIER`, `MODEL_DECLINED`, `NOT_REPRODUCED`).

- **Acceptable Outcome Rate** = $\lvert\{t \in T_g^{U} : o(t) \in \text{acceptable}(t)\}\rvert / \lvert T_g^{U}\rvert$
- **False Repairs** = kabul edilebilir listede olmayan `VERIFIED` sonuçlar (ör. çelişkili test
  vakasında kaynak kodun teste uydurulması).

## 7. Belirsizlik ve istatistiksel birim

**Çıkarım birimi vakadır; tekrarlar bağımsız gözlem sayılmaz.** Aynı vakanın tekrarları aynı
kaynak koda, loga ve testlere sahiptir; sonuçları korelidir.

- **Vaka düzeyi oran** (FAZ 7B, `e2e_rsr_case_level`):
  $\hat p = \frac{1}{\lvert C\rvert}\sum_{c} \bar s_c$, burada $\bar s_c$ vaka $c$'nin yürütülmüş
  tekrarlarındaki başarı ortalamasıdır. %95 GA: vakalar yerine konarak yeniden örnekleme
  (kümeli bootstrap, 2000 tekrar, sabit tohum). Çıkarım ve yorum için **birincil** tahmindir.
- **Wilson skor aralığı** (`e2e_rsr`, `strict_rsr`): deneme düzeyindedir. Yalnızca tek tekrarda
  (her vaka bir kez) vaka düzeyi GA olarak yorumlanabilir; birden fazla tekrarda n'yi şişirir
  ve **yalnızca betimseldir**.
- Eşleştirilmiş karşılaştırmalar: §8 ve [experimental-protocol.md](experimental-protocol.md) §7.

## 8. Eşleştirilmiş karşılaştırma

İki koşul $A, B$ için ortak birimler $U = \{(c, r)\}$ (vaka, tekrar): her ikisinde de yürütülmüş
desteklenen denemeler. İki kullanım vardır: (i) **aynı deney içinde** yalnızca bir faktörde
farklı hücreler (`comparisons.json`); (ii) **iki deney arasında** aynı (model, geri bildirim,
format) koşulu, ör. context builder v1 ve v2 (`scripts/compare_experiments.py`; benchmark
hash'leri farklıysa karşılaştırma reddedilir).

- **Vaka düzeyi değerler:** $\bar A_c$, $\bar B_c$ = vakanın ortak tekrarlarındaki başarı ortalaması.
- **Kesin işaret testi (birincil, FAZ 7B):** $b = \lvert\{c : \bar A_c > \bar B_c\}\rvert$,
  $c' = \lvert\{c : \bar A_c < \bar B_c\}\rvert$ (eşit vakalar dışarıda kalır);
  $p = \min\left(1,\ 2 \sum_{i=0}^{\min(b,c')} \binom{b+c'}{i} 2^{-(b+c')}\right)$.
  Tek tekrarda bu, vakalar üzerindeki kesin McNemar testiyle aynıdır.
- **Fark:** $\hat\Delta = \frac{1}{\lvert C\rvert}\sum_c (\bar A_c - \bar B_c)$; %95 GA: vaka-kümeli
  bootstrap (2000 tekrar, sabit tohum), yüzdelik yöntemi.
- **Deneme düzeyi McNemar** (`trial_level_mcnemar_p`): (vaka, tekrar) birimlerini bağımsız
  sayar; birden fazla tekrarda p-değeri iyimserdir ve **yalnızca betimsel** olarak raporlanır.
- **Çoklu karşılaştırma:** faktör ailesi (model / geri bildirim / format) içinde ya da deneyler
  arası karşılaştırılan koşullar üzerinde Holm–Bonferroni (işaret testi p-değerlerine).
- Deneyler arası karşılaştırmada her birim için iki tarafın sonuç sınıfı ve durumu
  (`SKIPPED`, `ERROR` dahil) listelenir; değişen vakalar `changed_cases.csv`'ye yazılır.

## Sonuç sınıflandırması `outcome-taxonomy-v1` (FAZ 7C-0)

Her denemeye bir `outcome_code`, `outcome_family` ve deneme sırasıyla `attempt_codes` atanır.
Kodlar `app/benchmark/taxonomy.py` içinde tanımlıdır; ayrıntılı tablo için bkz.
[experimental-protocol.md](experimental-protocol.md) §12.6.

- **Sınıflandırmanın niteliği:** saklanan kayıtların yalnızca yeniden etiketlenmesidir.
- **Değişmeyenler:** Strict RSR ve E2E RSR'nin tanımı ve paydaları değişmez. Eski
  `failure_code` alanı korunur.
- **Strict paydası:** `STRICT_DENOMINATOR` hangi deneme kodlarının Strict paydasına düştüğünü
  belgeler.
- **Eski deneyler:** eski deneyler yeni sınıflandırmayla yalnızca ayrı ve sürümlü bir yeniden
  analiz çıktısında raporlanır (`experiments/reanalysis/`). Arşivlenmiş metrik dosyaları
  orijinal sonuç olarak kalır.