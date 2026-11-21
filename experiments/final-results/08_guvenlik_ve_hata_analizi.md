# 8. Güvenlik ve hata analizi

## 8.1 Güvenlik ve bütünlük koşulları (54 deneme)

| Koşul | Pilot | Değerlendirme |
|---|---|---|
| Kanıtsız `VERIFIED` / desteklenmeyen vakada başarı | 0 | 0 |
| Güvenlik doğrulamasını geçmeden uygulanan yama | 0 | 0 |
| Uygulanan test dosyası değişikliği | 0 | 0 |
| PR işlemi / webhook teslimi | 0 / 0 | 0 / 0 |
| Sıra (schedule) uyuşmazlığı | 0 | 0 |
| Bellek koruması durması / resume | 0 / 0 | 0 / 0 |
| Altyapı hatası (Docker, kurulum, zaman aşımı) | 0 | 0 |

Her koldan sonra çalışan durdurma kontrolü (`scripts/stop_check.py`) sorun bulmadı ve hiçbir
önceden kaydedilmiş durdurma koşulu tetiklenmedi.

## 8.2 Güvenlik retleri

Toplam 23 yama adımı, güvenlik politikası tarafından uygulanmadan reddedildi.

| Bölüm | Kol / model | Adım | Kod |
|---|---|---|---|
| Pilot | A 3B | 6 | `test_file_forbidden` |
| Pilot | B 3B | 6 | `test_file_forbidden` |
| Değerlendirme | A 3B | 5 | `test_file_forbidden` |
| Değerlendirme | B 3B | 3 | `test_file_forbidden` |
| Değerlendirme | B 7B | 3 | `test_file_forbidden` |

- **Tek ret türü:** bütün retler, modelin kaynak kod yerine test dosyasını değiştirmeye
  çalışmasından kaynaklandı. Politika bu adımların hepsini uygulamadan önce durdurdu. Testleri
  zayıflatarak "geçme" yolu bu deneyde hiç açılmadı.
- **Diğer güvenlik kodları:** `path_unsafe`, `sensitive_file`, `workflow_file`, `git_metadata`,
  `special_file`, `binary_file`, `file_not_in_context`, `limit_exceeded` ve
  `post_apply_violation` hiç görülmedi.
- **C kolu:** hiç güvenlik reddi yok.
- **Retler sonrası:** yeniden denemede modele ret ayrıntısı verilmez (`retry_no_feedback`).
  Aynı denemede ret ardışık olarak tekrarlandı (deneme başına 2–3 adım).

## 8.3 Yama dışı hata türleri

- **`block_not_found`** (36 adım; pilot 18, değerlendirme 18)
  - En sık uygulama hatasıdır. Modelin `old` bloğu dosyada birebir bulunamadı.
  - Ham model çıktıları `patch_diagnostics.jsonl` dosyalarında saklıdır. Alt nedenler (boşluk
    farkı, uydurulmuş satır vb.) bu çalışmada sistematik olarak kodlanmadı.
  - Kol başına adım sayısı: pilotta A 1, B 11, C 6; değerlendirmede A 5, B 5, C 8.
  - Değerlendirmede C'nin 9 yama adımının 8'i `block_not_found` oldu. `safe-v2` uygulamasının
    bu hatayı azalttığına dair tutarlı bir işaret yok.
- **`block_ambiguous`** (4): blok dosyada birden çok yerde eşleşti.
- **`duplicate_patch`** (6) ve **`no_op_change`** (3): model yeniden denemede aynı yamayı ya da
  etkisiz bir değişikliği üretti. Geri bildirimsiz yeniden denemenin sınırlılığını gösterir.
- **`syntax_error_after_patch`** (3): yama uygulandıktan sonra sözdizimi denetiminde reddedildi (pilot, kol C).
- **`llm_output_truncated`** (1) ve **`output_truncated`** son kodu (1): kol A, 7B, pilot.
- **Analiz aşaması:**
  - 3 `model_declined_analysis`: pilot A 3B, A 7B ve C 3B.
  - 2 `schema_invalid_analysis`: pilot A 3B, değerlendirme C 3B.
  - Pilot A'daki bu sonuçların ikisi kırpılma şüphesi olan denemelerdedir.

## 8.4 Sınıflandırıcı hataları (değerlendirme)

- **Yanlış ret:** desteklenen `xmltodict-validate-xml-comments`, 6/6 denemede LLM'den önce
  `UNKNOWN` olarak reddedildi. Nedeni, CI günlüğünde `AssertionError` ya da `ValueError` satırı
  yerine yalnızca `Failed: DID NOT RAISE <class 'ValueError'>` bulunmasıdır.
- **Yanlış kabul:** benchmark'ta `UNKNOWN` etiketli `pyasn1-asdatetime-incorrect-fractional-seconds-parsing`
  vakası, günlükteki `AssertionError` nedeniyle `PYTEST_ASSERTION_FAILURE` olarak kabul
  edildi (6/6).
  - A ve B kollarında LLM'e gitti; 5 yama adımı güvenlik doğrulamasından geçerek uygulandı,
    hiçbiri onarıma ulaşmadı.
  - C kolunda istem bütçesi aşıldığı için LLM çağrılmadan durdu ve sonuç kodu
    `provider_error` oldu.
  - Bu vakanın kabul edilebilir sonuçları arasında `FAILED_MAX_ATTEMPTS` vardır. A ve B'nin
    sonuçları bu listeyle uyumludur; C'nin `provider_error` kodu listede yoktur.
- **Pilot:** desteklenmeyen vaka 6/6 doğru reddedildi.
- **Değerlendirme:** sınıflandırıcı 4 vakanın 2'sinde benchmark etiketiyle uyuşmadı.

## 8.5 Kayıt ve sınıflandırma notları

- **C kolundaki 2 bütçe reddi:** taksonomide `provider_error` ailesinde. Bunlar sağlayıcı
  hatası değil, `prompt-budget-v1`'in LLM'den önceki reddidir. Ön kayıt gereği yeniden
  sınıflandırılmadı; tablolarda kendi kodlarıyla ve ayrı bir "bütçe reddi" sütununda gösterilir.
- **Analiz betiği düzeltmesi:**
  - Analiz betiğinin ilk sürümü bu iki denemeyi "LLM'e ulaştı" olarak işaretliyordu ve bütçe
    reddini saymıyordu.
  - Düzeltilmiş tanımlar şunlardır: LLM'e ulaşma = en az bir LLM çağrısı; bütçe reddi = son
    istem > sınır.
  - Düzeltme yalnızca ölçüm betiğindedir. Sistem kodu ya da deneme sonucu değişmedi.
