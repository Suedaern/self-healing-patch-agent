# 04. Deneysel sonuçlar (doğrulanmış)

Bu belgedeki bütün sayılar `data/verified_metrics.csv` dosyasındadır (87 satır; metrik kimliği köşeli parantez içinde). Değerler arşivlerden `scripts/build_data.py` ile salt okunur olarak yeniden hesaplanmıştır. 19 çapraz kontrolün tamamı geçti (`data/verification_checks.json`). Yeni deney ya da LLM çağrısı yapılmadı.

**Terimler:**

- **E2E RSR:** desteklenen bütün denemeler içinde doğrulanmış onarım oranı (birincil ölçüt).
- **Strict RSR:** altyapı hatası, desteklenmeyen, yeniden üretilemeyen ve geçersiz çıktı sonuçlarını paydadan çıkarır (`docs/metrics-definition.md`).
- **İlk deneme başarısı:** ilk yama denemesinde doğrulanmış onarım.
- **Deneme:** bir (vaka, model, strateji, tekrar) çalıştırması.
- **Yama adımı:** bir deneme içindeki tek bir yama önerisi.

## 4.1 Yeniden deneme stratejileri: FAZ 7C-2 (`strategy-ablation-v1-1`)

**Tasarım:**

- Qwen2.5-3B; shpa-bench 1.0.0 (sentetik, 49 desteklenen vaka); 3 tekrar.
- Sistem: context v2, patch-v2, verify-v1.
- 441 deneme.

| Strateji | E2E | Strict | İlk deneme |
|---|---|---|---|
| Tek | 44/147 = 0,299 [M001] | 44/144 = 0,306 [M002] | 44/147 = 0,299 [M003] |
| YD (geri bildirimsiz) | 55/147 = 0,374 [M004] | 55/144 = 0,382 [M005] | 43/147 = 0,293 [M006] |
| YD+GB (geri bildirimli) | 48/147 = 0,327 [M007] | 48/146 = 0,329 [M008] | 39/147 = 0,265 [M009] |

Eşleşik farklar Tablo 6'da ve Şekil 5'te (fig06) verilir. Yöntem: vaka ortalamaları üzerinde tam işaret çevirme permütasyonu.

| Karşılaştırma | Ölçüt | Fark [%95 GA] | p | Holm p | Statü |
|---|---|---|---|---|---|
| YD − Tek | E2E | +0,0748 [0,0204; 0,1361] | 0,027 | 0,055 | Birincil |
| YD+GB − YD | E2E | −0,0476 [−0,1156; 0,0136] | 0,221 | 0,221 | Birincil |
| YD+GB − Tek | E2E | +0,0272 [−0,0476; 0,1020] | 0,629 | 0,629 | İkincil |
| YD − Tek | Strict | +0,0952 [0,0207; 0,1460] | 0,023 | 0,047 | Post hoc |
| YD+GB − YD | Strict | −0,0680 [−0,1241; 0,0000] | 0,102 | 0,102 | Post hoc |
| YD+GB − Tek | Strict | +0,0278 [−0,0490; 0,1127] | 0,629 | — | Post hoc |
| YD − Tek | İlk deneme | −0,0068 [−0,0340; 0,0136] | 1,000 | — | Post hoc |
| YD+GB − YD | İlk deneme | −0,0272 [−0,0884; 0,0204] | 0,516 | — | Post hoc |
| YD+GB − Tek | İlk deneme | −0,0340 [−0,0886; 0,0068] | 0,344 | — | Post hoc |

**Errata:**

- **E1:** sessiz HTTP yeniden denemeleri.
- **E2:** Strict analiz post hoc'tur.

Kaynak: `experiments/errata/strategy-ablation-v1-1/`.

## 4.2 Model karşılaştırması: FAZ 7D-2 (`model-comparison-v1-1`)

**Tasarım:**

- Qwen2.5-3B ve 7B; YD stratejisi; aynı benchmark ve sistem; 3 tekrar.
- 294 deneme.
- Sıra: model bloklu.

| Ölçüt | 3B | 7B | 7B − 3B [%95 GA], p |
|---|---|---|---|
| E2E (birincil) | 58/147 = 0,395 [M019] | 89/147 = 0,605 [M032] | +0,2109 [0,0474; 0,3810], p = 0,022 [M045] |
| İlk deneme | 43/147 = 0,293 [M020] | 83/147 = 0,565 [M033] | +0,2721 [0,1088; 0,4354], p = 0,004 [M046] |
| Strict | 58/141 = 0,411 [M021] | 89/147 = 0,605 [M034] | +0,1973 [0,0150; 0,3637], p = 0,030 [M047] |
| Deneme süresi medyanı | 31,0 s [M022] | 104,8 s [M035] | +85,40 s [77,50; 93,72] [M048] |
| LLM süresi medyanı | 21,68 s [M053] | 96,16 s [M054] | +86,49 s [78,65; 94,66] [M049] |
| Docker test medyanı | 1,41 s (n = 245) [M055] | 1,38 s (n = 270) [M056] | — |
| Çıktı hızı medyanı | 51,5 token/s [M023] | 5,7 token/s [M036] | — |
| İstem işleme hızı medyanı | 784,2 token/s [M024] | 287,4 token/s [M037] | — |
| Ollama süreç belleği / VRAM kısmı | 2211,3 / 2211,3 MiB [M025, M026] | 5158,5 / 2153,3 MiB [M038, M039] | — |
| GPU belleği medyanı | 2295 MiB [M027] | 2235 MiB [M040] | — |
| LLM mantıksal çağrı / başarısız | 475 / 6 [M030, M031] | 416 / 0 [M043, M044] | — |
| Başarılı onarım başına süre | 81,8 s [M028] | 194,3 s [M041] | — |
| Başarılı onarım başına token | 16 203,3 [M029] | 8764,2 [M042] | Token farkı (vaka ortalaması): −1086,9 [M050] |

**Notlar:**

- p değerleri Monte Carlo işaret çevirme permütasyonudur.
- İkincil ölçütler çoklu karşılaştırma için düzeltilmemiştir.
- 61 test koşusu kurulum hatası nedeniyle süre içermez [doğrulama kontrolü].
- Zaman aşımı yoktur: `llm_timeouts`, `test_timeouts` ve `install_timeouts` toplamı 0'dır.
- 3B'deki 4 sağlayıcı hatası Ollama HTTP 500'dür ("token repeat limit").
- Model yükleme süresi final r3'ten alınmıştır, n = 20 / model: 3B medyan 3,46 s [M057], 7B 9,11 s [M058]. Bunun nedeni 7D-2'de modellerin önceden yüklenmiş olmasıdır.

## 4.3 Gerçek dünya: FAZ 8B (`validation-v1-1`)

**Tasarım:**

- shpa-validation 1.0.0: gerçek OSS düzeltme commit'leri, 12 desteklenen vaka.
- 3B ve 7B, YD, 3 tekrar.
- Sistem 7D-2 ile aynıdır.

**Sonuçlar:**

- 3B: 0/36 [M059].
- 7B: 0/36 [M060].
- Vaka düzeyinde Wilson %95 üst sınırı: 0,2425 (0/12 vaka) [M082, M083].

**Uyarılar:**

- Bu vakalar 8B'den sonra geliştirme sırasında incelendi (FAZ 8C kök neden analizleri). Son sistem için bağımsız holdout değildir.
- Errata E3 (`experiments/errata/validation-v1-1-e3/`): 66 analiz isteminin 18'i 8192 token bağlam penceresini aştı (3 vaka). Bu 18 istemin hiçbiri tek çağrıda başarılı olmadı. 0/72 sonucu bu koşul altında elde edildi.

## 4.4 Final r3: geliştirme pilotu ve bağımsız değerlendirme

**Tasarım:**

- 3 kol (A/B/C, sistem yapılandırması) × vakalar × 2 model × 1 tekrar.
- YD stratejisi, `fail-closed-v1`.
- Kollar: Tablo 4 ve `experiments/final-results/02_model_ve_yapilandirma.md`.

| Ölçüt | Pilot (shpa-validation 1.0.0; 4 desteklenen vaka) | Değerlendirme (2.1.0; 3 desteklenen vaka) |
|---|---|---|
| Doğrulanmış E2E onarım | 0/24 [M061] | 0/18 [M070] |
| İlk deneme başarısı | 0/24 [M062] | 0/18 [M071] |
| Şema geçerli analiz | 20/24 [M063] | 11/18 [M072] |
| Analiz doğru dosya | 12/24 [M064] | 4/18 [M073] |
| ≥ 1 yama adımı olan deneme | 20/24 [M065] | 11/18 [M074] |
| ≥ 1 uygulanan yama olan deneme | 8/24 [M066] | 2/18 [M075] |
| Şema geçerli yama adımı | 57/58 [M067] | 33/33 [M076] |
| Uygulanan yama adımı | 13/58 [M068] | 2/33 [M077] |
| Başarılı onarım başına maliyet | **TANIMSIZ** (0 başarı) [M069] | **TANIMSIZ** (0 başarı) [M078] |

**Kol ayrıntısı.** Şekil 9 (fig11) ve `data/figure_data/fig11_stages.csv`.

Deneme düzeyinde doğru dosya:

| Kol | Pilot | Değerlendirme |
|---|---|---|
| A | 1/8 | 0/6 |
| B | 4/8 | 1/6 |
| C | 7/8 | 3/6 |

Yama adımı düzeyinde güvenlik reddi:

| Kol | Pilot | Değerlendirme |
|---|---|---|
| A | 6/13 | 5/12 |
| B | 6/24 | 6/12 |
| C | 0/21 | 0/9 |

**Desteklenmeyen vakalar (paydaya girmez):**

- `schema-tuple-key-message` (pilot): 6/6 denemede sınıflandırıcı LLM'den önce reddetti.
- `pyasn1-…` (değerlendirme): sınıflandırıcı reddetmedi.
  - A ve B kollarında LLM'e gitti.
  - C kolunda tam istem bütçesi (6291 > 6144 token) çağrıdan önce reddetti. Sistem bunu taksonomide `provider_error` olarak kaydetti.

**Yanlış ret.** Değerlendirmede desteklenen `xmltodict-validate-xml-comments` vakası 6/6 denemede sınıflandırıcı tarafından desteklenmeyen sayıldı (`unsupported_error_category`). Bu, 18 desteklenen denemenin 6'sının LLM'e hiç ulaşmaması demektir.

**Bellek koruması:**

- Baskı 4 denemede tespit edildi.
- Hepsinde bellek eşiğin üstüne döndü.
- Test iptali yoktur.

Kaynak: `experiments/final-results/06_gecikme_ve_kaynaklar.md`.

## 4.5 Sonuç dağılımı (fig12)

Son durum kodu dağılımı (`data/figure_data/fig12_outcomes.csv`):

| Deney | En sık başarısızlık kodları |
|---|---|
| 7D-2 3B | geçersiz/reddedilen yama 42, uygulanamadı 36, test başarısız 5 |
| 7D-2 7B | geçersiz 47, uygulanamadı 6, test başarısız 5 |
| 8B 3B | geçersiz 13, analiz şeması geçersiz 6, çıktı sınırı 5 |
| 8B 7B | geçersiz 11, uygulanamadı 10, çıktı sınırı 5 |
| Pilot r3 | geçersiz 9, uygulanamadı 8 |
| Değerlendirme r3 | uygulanamadı 6, sınıflandırıcı reddi 6, geçersiz 5 |

## 4.6 Çelişki ve tutarlılık denetimi

- **Kontrol sonuçları:** 19 çapraz kontrolün 19'u geçti. Önceki faz raporlarındaki değerlerle çelişki bulunmadı.
- **Aynı yapılandırmanın iki bağımsız koşusu:** 7C-2'deki YD ile 7D-2'deki 3B aynı sistem, model ve stratejiyle ayrı oturumlarda çalıştı.
  - E2E: 55/147 (0,374) ve 58/147 (0,395).
  - Strict: 55/144 ve 58/141.
  - İlk deneme: 43 ve 43.
  - Bu bir çelişki değil, tekrarlanabilirlik varyansıdır. temperature 0 ve sabit seed'e karşın çıktılar tam deterministik değildir. Farkın kaynağı bu pakette ayrıştırılmadı. Rapor iki değeri ayrı vermeli, birleştirmemelidir.
- **Adlandırma riski:** 7C-2 stratejileri (Tek / YD / YD+GB) ile final r3 kolları (A/B/C) farklı kavramlardır. Paket boyunca ayrı adlandırılmıştır.
