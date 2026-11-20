# FAZ 8C-2B: SHPA-v2 A/B/C ablation protokolü, revizyon r2 (dondurulmuş; ÇALIŞTIRILMADI)

Bu belge `docs/ablation-protocol-v2.md` için bir ektir.
- **Değişen tek şey benchmark:** `shpa-validation` 2.1.0 (`docs/validation-set-protocol-v2-1.md`).
- **Değişmeyenler:** tasarım (`abc-latin-blocks-v1`), analiz (`ablation-analysis-v1`), bileşenler,
  modeller, ölçütler, istatistik planı, ön kontroller ve yorum kuralları. Hepsi
  `docs/ablation-protocol-v2.md` §1–§6'daki gibidir.
- **Eski plan korunur:** `experiments/plans/shpa-v2-ablation/` (`plan_sha256` `0120ae38…`).
  Yeniden üretildiğinde bayt düzeyinde aynıdır.
- **Tam ablation:** ayrı onay gerektirir.

## 1. Yapılandırmalar

| Kol | Dosya | `config_sha256` | 2.0.0 yapılandırmasından farkı |
|---|---|---|---|
| A | `shpa-v2-a-r2.yaml` | `38268bf13e8d…` | yalnızca `benchmark`, `name`, `description` |
| B | `shpa-v2-b-r2.yaml` | `0fbc44602d57…` | aynı |
| C | `shpa-v2-c-r2.yaml` | `7a23f0006489…` | aynı |

- **Kontrol:** `check_arms`, kolların yalnızca bileşen alanlarında ayrıldığını doğrular.
- **Kimlikler:** deney kimlikleri `shpa-v2-{a,b,c}-r2-1`.

## 2. Benchmark

- **Kimlik:** `shpa-validation` 2.1.0, manifest SHA-256
  `80ae73ac402c35254fae7fe1b80d8abe7aae704034081b84744cc2ece6d7ecc8`.
- **Vakalar:**
  - 40 desteklenen vaka, 16 projeden: 39 `PYTEST_ASSERTION_FAILURE`, 1 `ATTRIBUTE_ERROR`.
  - 12 desteklenmeyen vaka.
  - Önceden kayıtlı alt sınırlar (30 vaka, 8 proje) karşılandı.
- **Kategori sınırı:** sonuçlar yalnızca kapsanan hata kategorileri için yorumlanır, yani
  ağırlıklı olarak assertion hataları. `ATTRIBUTE_ERROR` tek vakadır ve ayrı bir kategori
  sonucu olarak yorumlanmaz.

## 3. Deney sırası

- **Plan:** `experiments/plans/shpa-v2-ablation-r2/`, `plan_sha256`
  `feb238f3799b4ce8c96dfb5c3327bd5b3ef75018481cda7e82cac60eb502b7c3`.
- **Boyut:** 18 blok çalıştırması, 936 deneme (52 vaka × 2 model × 3 tekrar × 3 kol).
- **Yuva sırası:** seed `20261120` ile eski planla aynıdır:

  | Yuva | Model | Aile |
  |---|---|---|
  | 0 | 3B | ABC |
  | 1 | 7B | CAB |
  | 2 | 7B | ABC |
  | 3 | 3B | CAB |
  | 4 | 3B | BCA |
  | 5 | 7B | BCA |

- **Denge:** her kol, model başına her pozisyonda bir kez bulunur. Aynı vaka ve tekrar
  birimleri her kolda vardır (eşleştirilmiş değerlendirme).
- **Kol sıra karmaları:** A `d2586d545fb0…`, B `713754590ced…`, C `4123a978598b…`.

## 4. İstatistik

`ablation-analysis-v1` aynen uygulanır:
- **Birim:** vaka.
- **Birincil karşılaştırmalar:** B − A ve C − B.
- **Güven aralığı:** proje kümeli bootstrap, 10 000 tekrar, seed `20261121`.
- **Test:** proje düzeyinde işaret çevirme testi.
- **Çoklu karşılaştırma:** Holm, iki birincil test üzerinde.

**16 projenin etkisi:**
- Kesin işaret çevirme testinde 2^16 = 65 536 işaret vardır. En küçük iki yönlü p yaklaşık
  0,00003'tür; 7 projedeki taban etkisi ortadan kalkar.
- Projeler eşit büyüklükte değildir: proje başına 1–5 desteklenen vaka vardır.

## 5. Süre tahmini

`cost_estimate.json` (FAZ 7D-2 ve 8B arşivlerinden; ölçüm değildir):

| Seçenek | Deneme | Saat (düşük / merkez / yüksek) | Merkez, 3B / 7B |
|---|---|---|---|
| Pilot (geliştirme, 1 tekrar) | 30 | 0,7 / 2,2 / 3,8 | 0,3 / 1,9 |
| Orta (52 vaka, 1 tekrar) | 312 | 7,0 / 22,4 / 38,4 | 3,3 / 19,0 |
| Tam ablation (52 vaka, 3 tekrar) | 936 | 21,0 / 67,1 / 115,2 | 10,0 / 57,1 |

- **7B baskın:** maliyetin yaklaşık %85'i 7B'den gelir.
- **Pilot:** gerçek deneme süresini ölçerek bu tahminin yerini alır.

## 6. Pilot sonucu (FAZ 8C-2B; teknik denetim, genelleme değil)

Arşiv: `experiments/archive/shpa-v2-pilot-1/` (`PROVENANCE.md`, `pilot_analysis.json`).

- **Kapsam:** 30 gerçek deneme, yalnızca geliştirme vakaları (3 kol × 5 vaka × 2 model × 1
  tekrar). Bağımsız benchmark üzerinde LLM denemesi yapılmadı.
- **Tamamlanma:** 30/30 `COMPLETED`, sıra dondurulmuş planla aynı, kesinti yok.
- **Onarım:** 0/24 desteklenen denemede doğrulanmış onarım; 6 desteklenmeyen deneme LLM'e
  gitmeden reddedildi.
- **Güvenlik:** yanlış `VERIFIED` yok, PR işlemi yok, güvenlik doğrulamasını geçmeyen yama
  uygulanmadı; 11 test dosyası değiştirme girişimi reddedildi.
- **İstem bütçesi (B, C):** 68 istemin hiçbiri 6144'ü aşmadı (en yüksek 6079); 6 istem
  kısaltıldı, kritik konum kaybı yok; sağlayıcı token sayısı yerel sayımla birebir aynı.
- **Ölçülen süre:** A 0,57 sa, B 0,60 sa, C 0,96 sa; toplam 2,13 saat (tahmin merkezi 2,2).
  C'de 7B denemeleri daha uzun (medyan 466 s; A'da 328 s).
- **Bellek:** bellek koruması hiçbir denemeyi durdurmadı. A ve B'de 7B denemeleri sırasında
  kullanılabilir bellek kısa süreli 768 MiB altına indi (en düşük 573 MiB); hata olmadı.
- **Tam ablation için çıkarım:** süre tahmini pilotla uyumlu. 7B bu makinede belleği sınırda
  kullanır; tam ablation sırasında aynı izleme gereklidir. 0/24 sonucu, küçük modellerle bu
  vakalarda taban etkisi riskine işaret eder; bu bir kol karşılaştırması değildir.
