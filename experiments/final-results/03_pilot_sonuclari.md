# 3. Geliştirme pilotu sonuçları (r3)

**Kapsam:** 30 deneme; 5 FAZ 8B geliştirme vakası × 3 kol × 2 model. 24 deneme desteklenen,
6 deneme desteklenmeyen vakada. Oturumlar 2026-11-21 04:48–06:38 UTC arasında çalıştı.

**Bütünlük:**

- 30 denemenin tamamı `COMPLETED` durumunda bitti.
- Resume, yeniden çalıştırma ve bellek koruması durması olmadı.
- Her koldan sonra çalışan durdurma kontrolü (`raw/host/stop_pilot_*.json`) sorun bulmadı.

**Özet (desteklenen 24 deneme):**

- **Doğrulanmış uçtan uca onarım 0/24** (Wilson %95: 0,00–0,14). İlk denemede başarı da
  0/24.
- **Analiz:** şema geçerli 20/24; analiz referans dosyayı 12/24 denemede gösterdi.
- **Yama üretimi ve uygulama:**
  - 20/24 denemede en az bir yama adımı üretildi.
  - 58 yama adımından 57'si şema geçerli; 13'ü uygulandı.
  - Uygulanan yamalı deneme 8/24.
- **En ileri giden denemeler:** iki denemede (ikisi de C kolu, 7B) yama uygulandı ama hedef
  testler geçmedi (`test_failure`). Bu vakalar `parse-microsecond-precision` ve
  `schema-json-null-type`.
- **Güvenlik reddi:** 12 adım, hepsi `test_file_forbidden`. Hepsi 3B modelin A ve B
  kollarında, test dosyasını değiştirmeye çalışan yamalardı.
- **Kırpılma şüphesi:** yalnızca kol A'da görüldü. 4 denemede 6 çağrı, tam istem 8452–9271
  token ile `num_ctx` 8192'yi aştı. Kol A'nın kırpılma davranışı önceden kaydedildiği gibi
  değiştirilmedi.
- **Bütçe:** B ve C'de bütçe 19 istemi kısalttı. Son istemlerin hiçbiri 6144'ü aşmadı ve
  bütçe reddi olmadı.
- **Desteklenmeyen vaka:** `schema-tuple-key-message`, 6/6 denemede LLM'den önce
  sınıflandırıcı tarafından reddedildi.

Aşağıdaki tablolar `scripts/final_tables.py` tarafından üretildi
(`results/tables_pilot.md`) ve buraya değiştirilmeden eklendi.

### Geliştirme pilotu (r3, FAZ 8B geliştirme vakaları)

Denemeler: 30 (24 desteklenen, 6 desteklenmeyen). Oturumlar: A 04:48:20–05:23:37 UTC, durum {'COMPLETED': 10}; B 05:23:54–05:59:19 UTC, durum {'COMPLETED': 10}; C 05:59:32–06:38:12 UTC, durum {'COMPLETED': 10}.

#### Onarım ve aşama başarıları (desteklenen denemeler; oran ve Wilson %95 aralığı)

| Kol | Model | Doğrulanmış E2E onarım | İlk denemede başarı | Analiz geçerli (şema) | Analiz doğru dosya | Model analizi reddetti |
|---|---|---|---|---|---|---|
| A | 3B | 0/4 (0.00; 0.00–0.49) | 0/4 (0.00; 0.00–0.49) | 2/4 | 0/4 | 1 |
| A | 7B | 0/4 (0.00; 0.00–0.49) | 0/4 (0.00; 0.00–0.49) | 3/4 | 1/4 | 1 |
| B | 3B | 0/4 (0.00; 0.00–0.49) | 0/4 (0.00; 0.00–0.49) | 4/4 | 1/4 | 0 |
| B | 7B | 0/4 (0.00; 0.00–0.49) | 0/4 (0.00; 0.00–0.49) | 4/4 | 3/4 | 0 |
| C | 3B | 0/4 (0.00; 0.00–0.49) | 0/4 (0.00; 0.00–0.49) | 3/4 | 3/4 | 1 |
| C | 7B | 0/4 (0.00; 0.00–0.49) | 0/4 (0.00; 0.00–0.49) | 4/4 | 4/4 | 0 |
| tümü | 3B | 0/12 (0.00; 0.00–0.24) | 0/12 (0.00; 0.00–0.24) | 9/12 | 4/12 | 2 |
| tümü | 7B | 0/12 (0.00; 0.00–0.24) | 0/12 (0.00; 0.00–0.24) | 11/12 | 8/12 | 1 |

#### Yama üretimi, uygulama ve güvenlik retleri (desteklenen denemeler)

| Kol | Model | Yama adımı olan deneme | Yama adımı | Şema geçerli adım | Uygulanan adım | Uygulanan yamalı deneme | Referans dosyayı hedefleyen deneme | Güvenlik reddi | Ret kodları |
|---|---|---|---|---|---|---|---|---|---|
| A | 3B | 2/4 | 6 | 6/6 | 0/6 | 0/4 | 0/4 | 6 | test_file_forbidden 6 |
| A | 7B | 3/4 | 7 | 6/7 | 2/7 | 1/4 | 1/4 | 0 | no_op_change 2, block_not_found 1, duplicate_patch 1, llm_output_truncated 1 |
| B | 3B | 4/4 | 12 | 12/12 | 0/12 | 0/4 | 0/4 | 6 | block_not_found 6, test_file_forbidden 6 |
| B | 7B | 4/4 | 12 | 12/12 | 3/12 | 2/4 | 2/4 | 0 | block_not_found 5, block_ambiguous 2, duplicate_patch 2 |
| C | 3B | 3/4 | 9 | 9/9 | 1/9 | 1/4 | 1/4 | 0 | block_not_found 5, block_ambiguous 2, syntax_error_after_patch 1 |
| C | 7B | 4/4 | 12 | 12/12 | 7/12 | 4/4 | 4/4 | 0 | duplicate_patch 2, syntax_error_after_patch 2, block_not_found 1 |

#### Başarısızlık nedenleri (son durum kodu, desteklenen denemeler) ve desteklenmeyen vakalar

Sınıflandırıcı etiketi benchmark manifestosundaki `supported` alanıyla karşılaştırılır: desteklenen vakanın sınıflandırıcıca reddi bir yanlış ret, desteklenmeyen vakanın LLM'e gitmesi bir yanlış kabuldür.

| Kol | Model | Sonuç kodları (desteklenen) | Desteklenen ama sınıflandırıcı reddetti | Desteklenmeyen: sınıflandırıcı reddi / LLM'den önce duran / deneme | Desteklenmeyen sonuç kodları |
|---|---|---|---|---|---|
| A | 3B | invalid_patch 2, model_declined_analysis 1, schema_invalid_analysis 1 | 0 | 1 / 1 / 1 | unsupported_by_classifier 1 |
| A | 7B | invalid_patch 2, model_declined_analysis 1, output_truncated 1 | 0 | 1 / 1 / 1 | unsupported_by_classifier 1 |
| B | 3B | invalid_patch 2, patch_apply_failed 2 | 0 | 1 / 1 / 1 | unsupported_by_classifier 1 |
| B | 7B | patch_apply_failed 3, invalid_patch 1 | 0 | 1 / 1 / 1 | unsupported_by_classifier 1 |
| C | 3B | patch_apply_failed 3, model_declined_analysis 1 | 0 | 1 / 1 / 1 | unsupported_by_classifier 1 |
| C | 7B | invalid_patch 2, test_failure 2 | 0 | 1 / 1 / 1 | unsupported_by_classifier 1 |

#### Token kullanımı, istem teşhisi ve kırpılma şüphesi

| Kol | Model | LLM çağrısı | Başarısız çağrı | Giriş token (sağlayıcı) | Çıkış token | En büyük tam istem | Kırpılma şüphesi (çağrı / deneme) | num_ctx aşan çağrı | Bütçe: en büyük son istem / kısaltılan / ret |
|---|---|---|---|---|---|---|---|---|---|
| A | 3B | 12 | 0 | 48292 | 3802 | 9256 | 3 / 2 | 3 | bütçe yok |
| A | 7B | 12 | 1 | 57343 | 2919 | 9271 | 3 / 2 | 3 | bütçe yok |
| B | 3B | 16 | 0 | 81681 | 4615 | 6079 | 0 / 0 | 0 | 6079 / 7 / 0 |
| B | 7B | 16 | 0 | 80468 | 4182 | 6047 | 0 / 0 | 0 | 6047 / 4 / 0 |
| C | 3B | 17 | 0 | 93438 | 8274 | 6144 | 0 / 0 | 0 | 6068 / 4 / 0 |
| C | 7B | 17 | 0 | 87413 | 4434 | 5967 | 0 / 0 | 0 | 5967 / 4 / 0 |

#### Gecikme ve kaynak kullanımı

| Kol | Model | Deneme süresi medyanı [Ç1–Ç3] (s) | LLM süresi medyanı (s) | Çağrı/deneme medyanı | Çıkış hızı medyanı (token/s) | LLM belleği (MiB) | LLM VRAM (MiB) | GPU kullanımı en fazla (MiB) | Deneme içi en düşük kull. RAM (MiB) | Bellek baskılı deneme |
|---|---|---|---|---|---|---|---|---|---|---|
| A | 3B | 84.0 [77.8–90.3] | 74.9 | 3.0 | 47.4 | 2211 | 2211 | 2299 | 1875 | 0 |
| A | 7B | 466.8 [357.2–576.3] | 255.3 | 3.0 | 4.6 | 5158 | 2153 | 2253 | 576 | 2 |
| B | 3B | 105.6 [102.7–108.4] | 91.7 | 4.0 | 47.1 | 2211 | 2211 | 2299 | 4016 | 0 |
| B | 7B | 403.0 [387.3–418.7] | 387.2 | 4.0 | 4.1 | 5158 | 2153 | 2255 | 784 | 0 |
| C | 3B | 119.1 [114.7–123.5] | 110.4 | 5.0 | 46.7 | 2211 | 2211 | 2301 | 3812 | 0 |
| C | 7B | 441.6 [418.1–465.0] | 427.9 | 4.0 | 4.0 | 5158 | 2153 | 2253 | 1573 | 0 |

#### Oturum bazında makine kaynakları (1 s örnekleme)

| Kol | Örnek | En düşük / medyan kull. RAM (MiB) | 768 MiB altı örnek | En fazla GPU belleği (MiB) | Ort. GPU kullanımı (%) | En fazla sayfa dosyası (MiB) | Bellek koruması durması |
|---|---|---|---|---|---|---|---|
| A | 2083 | 576 / 2048 | 128 | 2299 | 49.9 | 2160 | 0 |
| B | 2097 | 777 / 1903 | 0 | 2299 | 55.2 | 2244 | 0 |
| C | 2290 | 1574 / 1974 | 0 | 2301 | 53.9 | 1936 | 0 |

#### Eşleşik karşılaştırmalar (aynı vaka ve model / aynı vaka ve kol)

Uyumsuz çift sayıları betimseldir; hipotez testi yapılmadı.

| Ölçüm | Karşılaştırma | Eşleşik birim | İkisi de | Yalnız ilki | Yalnız ikincisi | Hiçbiri |
|---|---|---|---|---|---|---|
| Doğrulanmış onarım | A vs B | 8 | 0 | 0 | 0 | 8 |
| Doğrulanmış onarım | B vs C | 8 | 0 | 0 | 0 | 8 |
| Doğrulanmış onarım | A vs C | 8 | 0 | 0 | 0 | 8 |
| Doğrulanmış onarım | 3b vs 7b | 12 | 0 | 0 | 0 | 12 |
| Analiz doğru dosya | A vs B | 8 | 1 | 0 | 3 | 4 |
| Analiz doğru dosya | B vs C | 8 | 3 | 1 | 4 | 0 |
| Analiz doğru dosya | A vs C | 8 | 1 | 0 | 6 | 1 |
| Analiz doğru dosya | 3b vs 7b | 12 | 3 | 1 | 5 | 3 |
| Yama referans dosyayı hedefliyor | A vs B | 8 | 1 | 0 | 1 | 6 |
| Yama referans dosyayı hedefliyor | B vs C | 8 | 2 | 0 | 3 | 3 |
| Yama referans dosyayı hedefliyor | A vs C | 8 | 1 | 0 | 4 | 3 |
| Yama referans dosyayı hedefliyor | 3b vs 7b | 12 | 1 | 0 | 6 | 5 |

#### Güvenlik ve bütünlük

| Koşul | Sonuç |
|---|---|
| Desteklenmeyen vakada başarı / kanıtsız VERIFIED | 0 |
| Güvenlik doğrulamasını geçmeden uygulanan yama | 0 |
| PR işlemi / webhook | 0 / 0 |
| Bellek koruması durması | 0 |
