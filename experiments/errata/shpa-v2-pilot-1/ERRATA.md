# Errata: `shpa-v2-pilot-1` (FAZ 8C-2B pilotu)

Arşiv (`experiments/archive/shpa-v2-pilot-1/`) bayt düzeyinde dondurulmuştur ve
değiştirilmedi. Bu not, FAZ 8C-2C kök neden analizinde
(`experiments/audits/shpa-v2-pilot-1-rca/`, `docs/faz8c2c-pilot-root-cause-analysis.md`)
fark edilen iki hatalı ifadeyi düzeltir.

## E1. "Hassas bilgi" gerekçeli model retleri

- **Arşivdeki ifade:** `PROVENANCE.md`, "Sonuçlar": "5 analizde model, kodun 'hassas bilgi'
  içerdiğini söyleyerek analizi reddetti: 3B'de 4 (A 1, C 3), 7B'de 1 (A)."
- **Neden yanlış:** 5 kaydın hepsi `model_declined_analysis` kodunu taşır, ama gerekçeleri
  farklıdır. Gerekçeler `limitations` / `root_cause` alanlarından okundu:

  | Deneme | Gerçek gerekçe |
  |---|---|
  | A, 3B, boltons-research-shared-subtrees | "hassas bilgi" (tek gerçek örnek) |
  | A, 7B, boltons-research-shared-subtrees | "parçalarda hata yok" |
  | C, 3B, boltons-research-shared-subtrees | "üçüncü taraf kütüphane, değiştirilemez" |
  | C, 3B, docstring-rest-trailing-block | "`parse` işlevini değiştirmek kurallara aykırı" |
  | C, 3B, schema-json-null-type | "`json_schema` `null` tipini doğru işlemiyor" (aslında kök neden) |

- **İki ayrı mekanizma:**
  - **A'daki iki ret:** analiz istemi kesin olarak 8918 token, `num_ctx` 8192'den büyüktür;
    sağlayıcı ilk çağrıda yalnızca 4098 token değerlendirmiştir. İstem kırpılmıştır.
  - **C'deki üç ret:** `analysis-validation-v2`, yalnızca test dosyasını adlandıran ilk analizi
    reddeder ve onarım mesajında "ya da `is_supported=false` yaz" seçeneğini sunar. Model onarım
    turunda bu seçeneği kullanır.
- **Etkisi:** pilotun sayısal sonuçları ve durdurma koşulu değerlendirmesi değişmez. Yalnızca
  retlerin yorumu değişir: "3B hassas bilgi gerekçesiyle sık reddediyor" yorumu geçersizdir.

## E2. Yama adımı sayısı (FAZ 8C-2B sohbet raporu)

- **Hatalı ifade:** FAZ 8C-2B son raporu (sohbet): "64 yama adımı vardı; 61'i şema açısından
  geçerliydi."
- **Doğrusu:** 52 yama adımı (A 13, B 24, C 15); 51'i şema açısından geçerli. Arşivdeki
  `PROVENANCE.md` tablosunun satır değerleri ve `pilot_analysis.json` doğrudur; hata yalnızca
  sohbetteki toplamdadır.
- **Etkisi:** yok.
