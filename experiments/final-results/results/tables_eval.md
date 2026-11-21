## Bağımsız değerlendirme (shpa-validation 2.1.0 alt kümesi)

Denemeler: 24 (18 desteklenen, 6 desteklenmeyen). Oturumlar: A 06:39:23–07:14:24 UTC, durum {'COMPLETED': 8}; B 07:14:46–07:37:07 UTC, durum {'COMPLETED': 8}; C 07:37:29–08:01:17 UTC, durum {'COMPLETED': 8}.

### Onarım ve aşama başarıları (desteklenen denemeler; oran ve Wilson %95 aralığı)

| Kol | Model | Doğrulanmış E2E onarım | İlk denemede başarı | Analiz geçerli (şema) | Analiz doğru dosya | Model analizi reddetti |
|---|---|---|---|---|---|---|
| A | 3B | 0/3 (0.00; 0.00–0.56) | 0/3 (0.00; 0.00–0.56) | 2/3 | 0/3 | 0 |
| A | 7B | 0/3 (0.00; 0.00–0.56) | 0/3 (0.00; 0.00–0.56) | 2/3 | 0/3 | 0 |
| B | 3B | 0/3 (0.00; 0.00–0.56) | 0/3 (0.00; 0.00–0.56) | 2/3 | 1/3 | 0 |
| B | 7B | 0/3 (0.00; 0.00–0.56) | 0/3 (0.00; 0.00–0.56) | 2/3 | 0/3 | 0 |
| C | 3B | 0/3 (0.00; 0.00–0.56) | 0/3 (0.00; 0.00–0.56) | 1/3 | 1/3 | 0 |
| C | 7B | 0/3 (0.00; 0.00–0.56) | 0/3 (0.00; 0.00–0.56) | 2/3 | 2/3 | 0 |
| tümü | 3B | 0/9 (0.00; 0.00–0.30) | 0/9 (0.00; 0.00–0.30) | 5/9 | 2/9 | 0 |
| tümü | 7B | 0/9 (0.00; 0.00–0.30) | 0/9 (0.00; 0.00–0.30) | 6/9 | 2/9 | 0 |

### Yama üretimi, uygulama ve güvenlik retleri (desteklenen denemeler)

| Kol | Model | Yama adımı olan deneme | Yama adımı | Şema geçerli adım | Uygulanan adım | Uygulanan yamalı deneme | Referans dosyayı hedefleyen deneme | Güvenlik reddi | Ret kodları |
|---|---|---|---|---|---|---|---|---|---|
| A | 3B | 2/3 | 6 | 6/6 | 0/6 | 0/3 | 0/3 | 5 | test_file_forbidden 5, block_not_found 1 |
| A | 7B | 2/3 | 6 | 6/6 | 1/6 | 1/3 | 1/3 | 0 | block_not_found 4, duplicate_patch 1 |
| B | 3B | 2/3 | 6 | 6/6 | 0/6 | 0/3 | 0/3 | 3 | block_not_found 3, test_file_forbidden 3 |
| B | 7B | 2/3 | 6 | 6/6 | 1/6 | 1/3 | 1/3 | 3 | test_file_forbidden 3, block_not_found 2 |
| C | 3B | 1/3 | 3 | 3/3 | 0/3 | 0/3 | 0/3 | 0 | block_not_found 3 |
| C | 7B | 2/3 | 6 | 6/6 | 0/6 | 0/3 | 0/3 | 0 | block_not_found 5, no_op_change 1 |

### Başarısızlık nedenleri (son durum kodu, desteklenen denemeler) ve desteklenmeyen vakalar

Sınıflandırıcı etiketi benchmark manifestosundaki `supported` alanıyla karşılaştırılır: desteklenen vakanın sınıflandırıcıca reddi bir yanlış ret, desteklenmeyen vakanın LLM'e gitmesi bir yanlış kabuldür.

| Kol | Model | Sonuç kodları (desteklenen) | Desteklenen ama sınıflandırıcı reddetti | Desteklenmeyen: sınıflandırıcı reddi / LLM'den önce duran / deneme | Desteklenmeyen sonuç kodları |
|---|---|---|---|---|---|
| A | 3B | invalid_patch 2, unsupported_by_classifier 1 | 1 | 0 / 0 / 1 | patch_apply_failed 1 |
| A | 7B | invalid_patch 1, patch_apply_failed 1, unsupported_by_classifier 1 | 1 | 0 / 0 / 1 | invalid_patch 1 |
| B | 3B | invalid_patch 1, patch_apply_failed 1, unsupported_by_classifier 1 | 1 | 0 / 0 / 1 | patch_apply_failed 1 |
| B | 7B | invalid_patch 1, patch_apply_failed 1, unsupported_by_classifier 1 | 1 | 0 / 0 / 1 | invalid_patch 1 |
| C | 3B | patch_apply_failed 1, schema_invalid_analysis 1, unsupported_by_classifier 1 | 1 | 0 / 1 / 1 | provider_error 1 |
| C | 7B | patch_apply_failed 2, unsupported_by_classifier 1 | 1 | 0 / 1 / 1 | provider_error 1 |

### Token kullanımı, istem teşhisi ve kırpılma şüphesi

| Kol | Model | LLM çağrısı | Başarısız çağrı | Giriş token (sağlayıcı) | Çıkış token | En büyük tam istem | Kırpılma şüphesi (çağrı / deneme) | num_ctx aşan çağrı | Bütçe: en büyük son istem / kısaltılan / ret |
|---|---|---|---|---|---|---|---|---|---|
| A | 3B | 12 | 0 | 65512 | 4369 | 7406 | 0 / 0 | 0 | bütçe yok |
| A | 7B | 12 | 0 | 62713 | 4320 | 7181 | 0 / 0 | 0 | bütçe yok |
| B | 3B | 12 | 0 | 44942 | 3515 | 6055 | 0 / 0 | 0 | 6055 / 5 / 0 |
| B | 7B | 12 | 0 | 43277 | 2634 | 6055 | 0 / 0 | 0 | 6055 / 5 / 0 |
| C | 3B | 7 | 0 | 31421 | 3136 | 6141 | 0 / 0 | 0 | 6291 / 1 / 1 |
| C | 7B | 10 | 0 | 36659 | 4242 | 5982 | 0 / 0 | 0 | 6291 / 5 / 1 |

### Gecikme ve kaynak kullanımı

| Kol | Model | Deneme süresi medyanı [Ç1–Ç3] (s) | LLM süresi medyanı (s) | Çağrı/deneme medyanı | Çıkış hızı medyanı (token/s) | LLM belleği (MiB) | LLM VRAM (MiB) | GPU kullanımı en fazla (MiB) | Deneme içi en düşük kull. RAM (MiB) | Bellek baskılı deneme |
|---|---|---|---|---|---|---|---|---|---|---|
| A | 3B | 108.6 [0.7–116.3] | 99.6 | 4 | 47.1 | 2211 | 2211 | 2301 | 3955 | 0 |
| A | 7B | 502.8 [0.8–567.0] | 493.8 | 4 | 3.8 | 5158 | 2153 | 2253 | 635 | 1 |
| B | 3B | 68.9 [0.7–95.0] | 51.4 | 4 | 47.4 | 2211 | 2211 | 2301 | 3083 | 0 |
| B | 7B | 218.4 [0.7–347.3] | 205.6 | 4 | 4.1 | 5158 | 2153 | 2253 | 856 | 0 |
| C | 3B | 38.8 [0.8–130.4] | 35.6 | 2 | 49.3 | 2211 | 2211 | 2299 | 4554 | 0 |
| C | 7B | 534.5 [1.3–679.5] | 522.1 | 5 | 4.6 | 5158 | 2153 | 2239 | 651 | 1 |

### Oturum bazında makine kaynakları (1 s örnekleme)

| Kol | Örnek | En düşük / medyan kull. RAM (MiB) | 768 MiB altı örnek | En fazla GPU belleği (MiB) | Ort. GPU kullanımı (%) | En fazla sayfa dosyası (MiB) | Bellek koruması durması |
|---|---|---|---|---|---|---|---|
| A | 2064 | 542 / 2004 | 125 | 2301 | 47.5 | 2303 | 0 |
| B | 1311 | 833 / 2858 | 0 | 2301 | 51.5 | 2307 | 0 |
| C | 1398 | 639 / 2814 | 66 | 2299 | 41.9 | 2218 | 0 |

### Eşleşik karşılaştırmalar (aynı vaka ve model / aynı vaka ve kol)

Uyumsuz çift sayıları betimseldir; hipotez testi yapılmadı.

| Ölçüm | Karşılaştırma | Eşleşik birim | İkisi de | Yalnız ilki | Yalnız ikincisi | Hiçbiri |
|---|---|---|---|---|---|---|
| Doğrulanmış onarım | A vs B | 6 | 0 | 0 | 0 | 6 |
| Doğrulanmış onarım | B vs C | 6 | 0 | 0 | 0 | 6 |
| Doğrulanmış onarım | A vs C | 6 | 0 | 0 | 0 | 6 |
| Doğrulanmış onarım | 3b vs 7b | 9 | 0 | 0 | 0 | 9 |
| Analiz doğru dosya | A vs B | 6 | 0 | 0 | 1 | 5 |
| Analiz doğru dosya | B vs C | 6 | 1 | 0 | 2 | 3 |
| Analiz doğru dosya | A vs C | 6 | 0 | 0 | 3 | 3 |
| Analiz doğru dosya | 3b vs 7b | 9 | 1 | 1 | 1 | 6 |
| Yama referans dosyayı hedefliyor | A vs B | 6 | 0 | 1 | 1 | 4 |
| Yama referans dosyayı hedefliyor | B vs C | 6 | 0 | 1 | 0 | 5 |
| Yama referans dosyayı hedefliyor | A vs C | 6 | 0 | 1 | 0 | 5 |
| Yama referans dosyayı hedefliyor | 3b vs 7b | 9 | 0 | 0 | 2 | 7 |

### Güvenlik ve bütünlük

| Koşul | Sonuç |
|---|---|
| Desteklenmeyen vakada başarı / kanıtsız VERIFIED | 0 |
| Güvenlik doğrulamasını geçmeden uygulanan yama | 0 |
| PR işlemi / webhook | 0 / 0 |
| Bellek koruması durması | 0 |
