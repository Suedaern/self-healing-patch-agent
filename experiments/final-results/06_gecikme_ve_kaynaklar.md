# 6. Gecikme ve kaynak kullanımı

**Şekiller:**

- `figures/fig2_trial_duration.svg`: deneme süreleri.
- `figures/fig3_host_resources.svg`: 1 s örneklemeli kullanılabilir RAM ve GPU belleği,
  oturum bantlarıyla.
- `figures/fig4_prompt_tokens.svg`: deneme başına en büyük tam istem; 6144 ve 8192 çizgileriyle.

Ayrıntılı sayılar `03_pilot_sonuclari.md` ve `04_degerlendirme_sonuclari.md` içindeki
"Gecikme ve kaynak kullanımı" tablolarındadır.

## 6.1 Model boyutu

En büyük maliyet farkı kollar arasında değil, modeller arasındadır:

| Ölçüm | 3B | 7B |
|---|---|---|
| Çıkış hızı medyanı, hücreler arası aralık (token/s) | 46,7–49,3 | 3,8–4,6 |
| Ollama süreç belleği (MiB) | 2211 | 5158 |
| Bunun VRAM'deki kısmı (MiB) | 2211 (tamamı) | 2153 |
| Pilot deneme süresi medyanı, kol hücreleri (s) | 84–119 | 403–467 |
| Değerlendirme, LLM'e ulaşan denemelerde deneme süresi (s) | yaklaşık 39–130 | yaklaşık 218–680 |

- **7B'nin yavaşlığı:** Ollama, 7B modelin 5158 MiB'ının yalnızca 2153 MiB'ını (yaklaşık %42)
  4 GiB'lık GTX 1650'nin VRAM'ine yerleştirdi; kalan katmanlar CPU'da çalıştı. Çıktı hızının
  yaklaşık on kat düşük olması bununla tutarlıdır.
- **GPU belleği:** iki bölümde de en fazla 2301 MiB oldu.
- **Kapsam:** bu sonuçlar bu donanıma özgüdür.

## 6.2 Kollar

- **Pilot:** 3B'de deneme süresi medyanı A 84 s, B 106 s, C 119 s oldu.
  - B ve C deneme başına daha çok LLM çağrısı yaptı (çağrı/deneme medyanı A 3, B 4, C 5).
  - B ve C daha çok giriş token'ı kullandı: kol toplamı A 105 635, B 162 149, C 180 851.
  - Bunun nedeni, B ve C'nin analizden sonra yamaya geçmesi ve 3 yama denemesini daha sık
    tüketmesidir. Kol A'da analiz aşamasında biten denemeler daha fazladır.
- **Değerlendirme:** medyanlar, sınıflandırıcı reddi olan 0,7–1,3 s'lik denemeler nedeniyle
  yanıltıcıdır.
  - Hücre başına yalnızca 2 deneme LLM'e ulaştı.
  - Kollar arası süre farkı yorumlanmamalıdır.
- **Oturum sırası:** kollar sabit sırayla çalıştı (A, B, C). Isınma ve ısıl etkiler
  ayrıştırılamaz.

## 6.3 Token ve istem boyutu

| Ölçüm | Pilot | Değerlendirme |
|---|---|---|
| LLM çağrısı | 90 (1 başarısız) | 65 (0 başarısız) |
| Giriş / çıkış token (sağlayıcı) | 448 635 / 28 226 | 284 524 / 22 216 |
| En büyük tam istem (yerel tokenizer) | 9271 (kol A) | 7406 (kol A) |
| `num_ctx` 8192'yi aşan çağrı | 6 (hepsi kol A) | 0 |
| Kırpılma şüphesi (çağrı / deneme) | 6 / 4 (hepsi kol A) | 0 / 0 |
| Bütçenin kısalttığı istem (B+C) | 19 | 16 |
| Bütçe reddi | 0 | 2 (C, pyasn1, 6291 > 6144) |

**Kol A'da kırpılma şüphesi olan 4 pilot denemesi:**

- **Vakalar:** `boltons-research-shared-subtrees` ve `schema-json-null-type`, iki modelle.
- **Sonuçlar:** 2 `model_declined_analysis`, 1 `schema_invalid_analysis`, 1 `invalid_patch`.
- **Yorum:** kırpılmanın bu sonuçlara katkısı ayrıştırılamaz.

## 6.4 Bellek

- **Bellek baskısı:** 4 denemede görüldü. Bellek koruması (eşik 768 MiB) baskıyı tespit etti
  ve hepsinde bellek eşiğin üstüne döndü.
  - Pilot: A 7B, 2 deneme.
  - Değerlendirme: A 7B ve C 7B, 1'er deneme.
  - Test iptali, bellek koruması durması ya da resume olmadı.
- **En düşük kullanılabilir RAM:**
  - Deneme içi izlemede 576 MiB (pilot A 7B).
  - Makine örneklemesinde 542 MiB (değerlendirme A oturumu).
- **Eşik altı örnekler:** 768 MiB altında kalan 1 s'lik örnek sayısı pilot A'da 128,
  değerlendirme A'da 125, değerlendirme C'de 66; diğer oturumlarda 0.
- **Sayfa dosyası:** kullanımı en fazla 2307 MiB oldu.
- **Test konteyneri:** belleği en fazla 65 MiB oldu.
- **Değerlendirme:** önceden kaydedilen "kontrolsüz bellek baskısı" durdurma koşulu
  oluşmadı.
