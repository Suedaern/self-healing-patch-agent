# Denetim: `model-comparison-v1-1` (FAZ 8A, salt okunur)

Dondurulmuş arşiv `experiments/archive/model-comparison-v1-1/` değiştirilmedi. Bu dizindeki
dosyalar arşivden okunarak üretildi.

## 1. 45 vakalık duyarlılık analizi: güven aralığı ve permütasyon testi (`audit_ci_vs_perm.json`)

**Gözlem:** sonrasal 4 vaka çıkarılınca yüzdelik küme bootstrap %95 GA [0,0074; 0,3481] sıfırı
dışlıyor, ama işaret çevirme testinde p = 0,065.

| Yöntem (45 vaka, fark +0,178) | Sonuç |
|---|---|
| Dondurulmuş yöntem: yüzdelik bootstrap, 2 000 tekrar | [0,0074; 0,3481] |
| Yüzdelik bootstrap, 100 000 tekrar, 4 seed | alt sınır **0,000** (her seed'de) |
| BCa bootstrap, 100 000 | [−0,0074; 0,3481] |
| Bootstrap-t, 20 000 | [−0,0082; 0,3590] |
| t-testi | [−0,0041; 0,3597] |
| Sıfıra merkezlenmiş bootstrap testi | p = 0,052 |
| İşaret çevirme, dondurulmuş Monte Carlo | p = 0,0655 |
| İşaret çevirme, **tam** (dinamik programlama) | p = **0,0665** |

**Sonuç:**

- 2 000 tekrarlı alt sınırın sıfırın hemen üstünde kalması Monte Carlo gürültüsüdür.
- Yüzdelik bootstrap küçük örneklemde aralığı biraz dar verir (SE çarpanı √((n−1)/n)).
- Sıfırı içeren BCa, bootstrap-t ve t-testi aralıkları, tam p değeriyle tutarlıdır.
- 45 vakalık fark **istatistiksel olarak anlamlı değil, sınırdadır.**

**49 vaka (birincil analiz):** bütün yöntemler sıfırı dışlıyor; tam p = 0,021. Birincil sonuç
değişmez.

## 2. Bellek baskısı altındaki 7B denemeleri (`audit_memory_latency.json`)

**Etkilenen denemeler:** kullanılabilir bellek yalnızca iki denemede (pozisyon 49 ve 50, oturum 1)
768 MiB'ın altına indi. Bu iki denemede en düşük değerler 648 ve 522 MiB'tı.

| Ölçüt | Poz. 49 (`mnf-02`) | Poz. 50 (`ast-04`) | Diğer 145 7B denemesi |
|---|---|---|---|
| Çıktı token başına süre (ms) | 189,0 (aynı vakanın diğer tekrarları 175,4 ve 169,7) | 192,7 (181,1 ve 179,2) | ortanca 174,3 (163,3–192,6) |
| Prompt işleme (token/s) | 147,8 | 229,8 | ortanca 288,1 |
| Deneme süresi (s) | 193,6 (176,8 ve 171,4) | 112,5 (104,8 ve 104,5) | — |

- **Etkinin büyüklüğü:** pozisyon 50, aynı vakanın diğer tekrarlarıyla aynı çıktıyı (448 token,
  aynı sonuç) üretti. Bu temiz bir karşılaştırmadır: bellek baskısı denemeyi yaklaşık %7,5
  yavaşlattı.
- **Hangi kısım:** üretim hızı yaklaşık %5–8, prompt işleme belirgin biçimde yavaşladı.
- **Toplamdaki etki:** iki deneme çıkarılınca 7B ortanca deneme süresi değişmiyor (104,8 s).
  Ortalama 117,66 s'den 117,18 s'ye iniyor. 7D-2 sonuçlarına etkisi ihmal edilebilir.
