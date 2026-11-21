# 5. Başarı ve başarısızlık dağılımı

**Şekiller:** `figures/fig1_outcomes_pilot.svg` ve `figures/fig1_outcomes_eval.svg`. Desteklenen
denemelerin son durum ailesi, kol × model hücresi başına yığılmış çubukla gösterilir.

## 5.1 Doğrulanmış onarım

İki bölümde de doğrulanmış onarım yoktur:

| Bölüm | Desteklenen deneme | Doğrulanmış E2E onarım | Wilson %95 | İlk denemede başarı |
|---|---|---|---|---|
| Geliştirme pilotu | 24 | 0 | 0,00–0,14 | 0 |
| Bağımsız değerlendirme | 18 | 0 | 0,00–0,18 | 0 |

- **Hücre düzeyi:** kol × model hücresi başına üst sınır pilotta 0,49 (n = 4),
  değerlendirmede 0,56 (n = 3).
- **Yorum:** sıfır gözlem, gerçek oranın sıfır olduğunu göstermez. Bu örneklemle yalnızca
  oranın yüksek olmadığı söylenebilir.

## 5.2 Son durum kodları (desteklenen denemeler)

| Son durum kodu | Pilot (n = 24) | Değerlendirme (n = 18) | Anlamı |
|---|---|---|---|
| `invalid_patch` | 9 | 5 | Bütün yama denemeleri geçerlilik ya da güvenlik denetiminde reddedildi, ya da son deneme yinelenen veya etkisiz yamaydı |
| `patch_apply_failed` | 8 | 6 | Yama bloğu dosyada bulunamadı ya da belirsizdi |
| `unsupported_by_classifier` | 0 | 6 | Desteklenen vaka, LLM'den önce reddedildi (xmltodict) |
| `model_declined_analysis` | 3 | 0 | Model analizde hatayı düzeltilemez olarak işaretledi |
| `test_failure` | 2 | 0 | Yama uygulandı, hedef testler geçmedi |
| `schema_invalid_analysis` | 1 | 1 | Analiz JSON şemasına uymadı |
| `output_truncated` | 1 | 0 | Çıktı sınırına ulaşıldı (kol A, 7B) |

- **Pilot:** 17/24 yama üretme veya uygulama aşamasında, 2/24 testlerde, 5/24 analiz ya da
  çıktı aşamasında sona erdi.
- **Değerlendirme:** 11/18 yama aşamasında, 1/18 analiz şemasında, 6/18 sınıflandırıcıda
  sona erdi.

## 5.3 Aşamalara göre ilerleme (huni)

| Aşama | Pilot | Değerlendirme |
|---|---|---|
| Desteklenen deneme | 24 | 18 |
| LLM analizine ulaşan | 24 | 12 |
| Şema geçerli analiz | 20 | 11 |
| Analiz referans dosyayı gösteriyor | 12 | 4 |
| En az bir yama adımı | 20 | 11 |
| Yama, referans dosyayı hedefliyor | 8 | 2 |
| En az bir yama uygulandı | 8 | 2 |
| Uygulanan yamayla hedef testlere ulaşıldı, testler geçmedi | 2 (son kod `test_failure`) | 0 |
| Doğrulanmış onarım | 0 | 0 |

- **Pilot:** zincir en çok uygulama aşamasında kırılıyor; 20 denemede yama üretildi, 8'inde
  uygulandı.
- **Değerlendirme:** yama uygulanabilirliği çok düşük. 33 adımdan 2'si uygulandı; analiz
  doğruluğu da pilottan düşük (4/18).
- **İki bölümün farkı:** pilot vakaları geliştirme sırasında incelendiği için iki bölüm
  birbiriyle doğrudan karşılaştırılmamalıdır (bkz. bölüm 9).

## 5.4 Yama ret nedenleri (bütün desteklenen denemeler, adım düzeyi)

| Ret kodu | Pilot | Değerlendirme |
|---|---|---|
| `block_not_found` | 18 | 18 |
| `test_file_forbidden` (güvenlik) | 12 | 11 |
| `duplicate_patch` | 5 | 1 |
| `block_ambiguous` | 4 | 0 |
| `syntax_error_after_patch` | 3 | 0 |
| `no_op_change` | 2 | 1 |
| `llm_output_truncated` | 1 | 0 |

**En sık iki neden:**

- **`block_not_found`:** modelin aktardığı eski bloğun dosyada birebir bulunamaması.
- **`test_file_forbidden`:** test dosyasına yazma girişimi.

Not: pilot sayıları `tables_pilot.md` içindeki kol bazlı ret kodlarının toplamıdır.
