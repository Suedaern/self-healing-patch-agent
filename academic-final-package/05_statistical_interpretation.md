# 05. İstatistiksel yorum

## 5.1 Tasarım ve analiz birimi

- **Tekrarlı ölçüm:** 7C-2 ve 7D-2'de aynı 49 vaka her koşulda 3 tekrar çalıştı. Denemeler bağımsız değildir.
  - Analiz birimi vakadır: önce vaka içi ortalama alınır, sonra koşullar vaka düzeyinde eşleştirilir.
  - Bu nedenle deneme düzeyi Wilson aralıkları strateji ya da model karşılaştırması için kullanılmamıştır. Şekil 5–6'daki tek oranlara aralık çizilmedi.
- **Test:** vaka ortalaması farkları üzerinde eşleşik işaret çevirme permütasyonu.
  - 7C-2'de tam (exact), 7D-2'de Monte Carlo.
  - Güven aralıkları arşivde önceden kayıtlı bootstrap aralıklarıdır.
- **Çoklu karşılaştırma:**
  - 7C-2: iki birincil E2E karşılaştırması Holm ile düzeltildi. İkincil satırın arşivdeki Holm değeri ham p'ye eşittir.
  - 7C-2 post hoc strict ailesi için de arşivde Holm değeri vardır.
  - 7D-2: birincil karşılaştırma tektir; ikincil ölçütler düzeltmesizdir.
- **Final r3:** yalnızca betimsel analiz yapıldı ve hipotez testi yapılmadı. Bu karar önceden kaydedilmişti (`experiments/final-results/01_metodoloji.md` §1.7).

## 5.2 Birincil sonuçlar ve izin verilen ifadeler

| Soru | Sonuç | Raporda kullanılabilecek ifade | Kullanılmaması gereken ifade |
|---|---|---|---|
| RQ2: yeniden deneme | YD − Tek E2E +0,075 [0,020; 0,136], p = 0,027, Holm p = 0,055 | "Geri bildirimsiz yeniden deneme, tek denemeye göre E2E başarıyı yaklaşık 7,5 puan artırdı; fark Holm düzeltmesinden sonra 0,05 düzeyinde anlamlı değildir." | "Yeniden deneme başarıyı anlamlı biçimde artırır." |
| RQ2: geri bildirim | YD+GB − YD −0,048 [−0,116; 0,014], p = 0,221 | "Yapılandırılmış geri bildirim, geri bildirimsiz yeniden denemeye göre fayda göstermedi; aralık küçük bir olumsuz ya da sıfır etkiyle uyumludur." | "Geri bildirim zararlıdır." |
| RQ3: model | 7B − 3B E2E +0,211 [0,047; 0,381], p = 0,022 | "Bu donanımda ve sentetik benchmark'ta 7B, 3B'den daha yüksek E2E başarı gösterdi." | Genel model üstünlüğü veya gerçek dünya genellemesi iddiası. |
| Genelleme | Gerçek OSS: 0/36, 0/36, 0/24, 0/18 | "Gerçek dünya vakalarında hiçbir doğrulanmış onarım gözlenmedi." | "Sistemin gerçek dünya başarı oranı %0'dır." (Örneklem küçüktür; üst sınırlar 0,24–0,56 arasıdır.) |

## 5.3 Post hoc analizler

Aşağıdaki analizler keşif amaçlıdır. Birincil bulguyu desteklemek için tek başına kullanılmamalıdır.

- **7C-2 Strict** (errata E2): YD − Tek +0,095, Holm p = 0,047.
- **7C-2 ilk deneme karşılaştırmaları:** hiçbiri farklı değil, p ≥ 0,34. Bu, Tek ile YD farkının yeniden denemeden kaynaklandığıyla tutarlıdır. Mekanizma testi değildir.
- **fig08 aralıkları:** bu paket için post hoc hesaplandı.
  - Başarılı hücrelerde vaka kümeli bootstrap: 10 000 örnek, seed 20261214.
  - Sıfır başarılı hücrelerde vaka düzeyi Wilson.
  - Betimseldir; hücreler arası test yapılmadı.

## 5.4 Sıfır başarılı deneyler

- **Wilson üst sınırları:** sıfır başarı vaka düzeyinde Wilson %95 ile raporlanır.
  - 8B: 0/12 vaka → üst sınır 0,2425.
  - Pilot r3: 0/4 → 0,4899.
  - Değerlendirme r3: 0/3 → 0,5615.
  - Deneme düzeyindeki daha dar aralıklar (ör. 0/36) bağımlılığı yok saydığı için kullanılmamıştır.
- **Başarılı onarım başına maliyet:** sıfır başarıda tanımsızdır (`TANIMSIZ`, M069 ve M078). Sıfır ya da sonsuz olarak raporlanmamalıdır.

## 5.5 Etki büyüklüğü ve pratik anlam

- **Sentetik benchmark:** 7B'nin E2E kazancı (+21 puan) bu benchmark'taki en büyük etkidir. Bedeli şunlardır:
  - deneme başına süre yaklaşık 3,4 katıdır (medyan 31,0 → 104,8 s);
  - başarılı onarım başına süre 81,8 → 194,3 s'dir;
  - 7B modelin %58'i CPU'dadır (VRAM'e 5158 MiB'ın 2153 MiB'ı sığdı).
- **Başarılı onarım başına token:** 7B'de daha düşüktür (8764 / 16 203). Bunun nedeni daha az başarısız deneme yapmasıdır.

## 5.6 Varsayımlar ve uygunluk kontrolü

- **Permütasyon testi:** vakaların değiştirilebilirliğini varsayar. Vakalar sentetik olarak tasarlanmıştır ve kategori dengesi sınırlıdır.
- **Tekrarlar:** her vaka içinde aynı tekrar sayısı (3) vardır; vaka ortalaması dengelidir.
- **Strict paydası:** koşullar arasında farklıdır (144 / 144 / 146; 141 / 147). Bu nedenle Strict farkları eşleşik birim sayısıyla raporlanmıştır (141, 143).
- **Aynı yapılandırmanın tekrarı:** 7C-2 YD ile 7D-2 3B aynı yapılandırmanın iki ayrı koşusudur (55 ve 58 / 147). Bu, ölçüm varyansının büyüklüğü hakkında bilgi verir. Raporda iki değer ayrı verilmelidir.
