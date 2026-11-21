# 7. Ablation karşılaştırması (A / B / C ve 3B / 7B)

## Okuma notları

- **Ön kayıtlı yöntem:** hipotez testi yapılmadı. Oranlar Wilson %95 aralığıyla verilir.
  Eşleşik karşılaştırmalarda uyumsuz çift sayıları raporlanır.
- **Birim sayıları:**
  - Kol karşılaştırmalarında bir birim = aynı (vaka, model). Pilotta 8, değerlendirmede 6
    birim vardır.
  - Model karşılaştırmasında bir birim = aynı (vaka, kol). Pilotta 12, değerlendirmede 9
    birim vardır.
- **Kolların farkları:** kollar birden fazla bileşende ayrılır (bkz. 1.3). Bir fark tek bir
  bileşene atfedilemez.

## 7.1 Kol düzeyi (iki model birlikte, desteklenen denemeler)

| Ölçüm | Pilot A | Pilot B | Pilot C | Değ. A | Değ. B | Değ. C |
|---|---|---|---|---|---|---|
| Doğrulanmış onarım | 0/8 | 0/8 | 0/8 | 0/6 | 0/6 | 0/6 |
| Şema geçerli analiz | 5/8 | 8/8 | 7/8 | 4/6 | 4/6 | 3/6 |
| Analiz referans dosyayı gösteriyor | 1/8 (0,02–0,47) | 4/8 (0,21–0,79) | 7/8 (0,53–0,98) | 0/6 (0,00–0,39) | 1/6 (0,03–0,56) | 3/6 (0,19–0,81) |
| Yama adımı olan deneme | 5/8 | 8/8 | 7/8 | 4/6 | 4/6 | 3/6 |
| Uygulanan adım / yama adımı | 2/13 | 3/24 | 8/21 | 1/12 | 1/12 | 0/9 |
| Uygulanan yamalı deneme | 1/8 | 2/8 | 5/8 (0,31–0,86) | 1/6 | 1/6 | 0/6 |
| Güvenlik reddi (adım) | 6 | 6 | 0 | 5 | 6 | 0 |
| LLM çağrısı | 24 | 32 | 34 | 24 | 24 | 17 |

Değerlendirmede her kolun 6 desteklenen denemesinden 2'si (xmltodict) sınıflandırıcıda
durdu. Bu yüzden değerlendirme hücrelerinde LLM'e ulaşan deneme sayısı 4'tür.

## 7.2 Eşleşik karşılaştırmalar: "analiz referans dosyayı gösteriyor"

| Karşılaştırma | Bölüm | Birim | İkisi de | Yalnız ilki | Yalnız ikincisi | Hiçbiri |
|---|---|---|---|---|---|---|
| A vs B | Pilot | 8 | 1 | 0 | 3 | 4 |
| B vs C | Pilot | 8 | 3 | 1 | 4 | 0 |
| A vs C | Pilot | 8 | 1 | 0 | 6 | 1 |
| 3B vs 7B | Pilot | 12 | 3 | 1 | 5 | 3 |
| A vs B | Değerlendirme | 6 | 0 | 0 | 1 | 5 |
| B vs C | Değerlendirme | 6 | 1 | 0 | 2 | 3 |
| A vs C | Değerlendirme | 6 | 0 | 0 | 3 | 3 |
| 3B vs 7B | Değerlendirme | 9 | 1 | 1 | 1 | 6 |

Yama tarafındaki eşleşik sayılar ("yama referans dosyayı hedefliyor") bölüm 3 ve 4'teki
tablolardadır.

## 7.3 Betimsel gözlemler

1. **Uçtan uca fark yok.** Hiçbir kol ya da model doğrulanmış onarım üretmedi; bu ölçütte
   kollar ayırt edilemez.
2. **Analiz doğruluğu C'de daha yüksek.** "Analiz referans dosyayı gösteriyor" ölçütü iki
   bölümde de A < B < C sırasında.
   - Eşleşik birimlerde C'nin doğru, A'nın yanlış olduğu çiftler pilotta 6, değerlendirmede
     3. Tersi yönde çift yok.
   - Aralıklar örtüşüyor; birim sayısı çok küçük.
3. **Yama uygulama yalnızca pilotta C'de daha yüksek.** Pilotta C'de 5/8 denemede yama
   uygulandı (A 1/8, B 2/8). Değerlendirmede C'de hiçbir yama uygulanmadı (0/9 adım). Bu
   yüzden `safe-v2` uygulamasının yararı bağımsız vakalarda gözlenmedi.
4. **Güvenlik reddi C kolunda hiç görülmedi.** A ve B'de 23 adım `test_file_forbidden` ile
   reddedildi, C'de hiç yoktu. C'nin analiz istemi (analysis-v2) ve doğrulaması farklıdır;
   nedeni bu verilerle ayrıştırılamaz.
5. **7B, pilotta ara aşamalarda daha iyi.** Pilotta 7B:
   - şema geçerli analizde 11/12 (3B 9/12);
   - doğru dosyada 8/12 (3B 4/12);
   - uygulanan yamalı denemede 7/12 (3B 1/12).

   Değerlendirmede fark küçük ya da yok: doğru dosya 2/9 ve 2/9, uygulanan yamalı deneme 2/9
   ve 0/9. 3B, güvenlik retlerinin çoğunu üretti (pilot 12/12, değerlendirme 8/11).
6. **Maliyet farkı model boyutunda.** 7B denemeleri 3B denemelerinden 3,7–5,6 kat daha uzun sürdü
   (pilot kol medyanları; bkz. bölüm 6). Kollar arasında süre farkı daha küçüktür ve oturum sırasıyla karışıktır.

Bu gözlemler hipotez üretir; doğrulama değildir. Daha fazla vaka ve tekrar olmadan genellenemez.
