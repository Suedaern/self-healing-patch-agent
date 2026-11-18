# Errata: `validation-v1-1` (FAZ 8B)

Arşiv (`experiments/archive/validation-v1-1/`) bayt düzeyinde dondurulmuştur ve
değiştirilmedi. Bu not, arşivden sonra öğrenilen bir bilgiyi kaydeder.

## E1. Docker Desktop'ın kapanma nedeni (pozisyon 71)

- **Arşivdeki ifade:** `PROVENANCE.md`, "Altyapı hatası (pozisyon 71)": "Kapanmanın nedeni
  kayıtlı değildir; bellek yetersizliğinden kaynaklı bir çökme izi yoktur."
- **Ek bilgi (kullanıcı beyanı, 2026-11-18):** Docker Desktop'ı 16:09 UTC'de (19:09 yerel
  saat) kullanıcı kendisi kapattı. Bu, Docker günlüğündeki kontrollü kapanma kaydıyla
  ("stopped as requested", `ExitHealthyState`, çıkış 0) tutarlıdır.
- **Etkisi:** yok. Pozisyon 71'in sonucu (`infra_error`), E2E'de başarısızlık sayılması,
  Strict paydasından çıkarılması ve yeniden çalıştırılmaması değişmez. Hata, SHPA
  bileşenlerinden değil deney ortamına yapılan dış müdahaleden kaynaklanmıştır.

## E2. Bağlam kapsamı ifadesinin düzeltilmesi (FAZ 8C-0)

- **Düzeltilen ifadeler:**
  - FAZ 8B raporu §8 ve `docs/validation-set-protocol.md` D.3: "düzeltilecek dosya 2 vakada
    bütçe nedeniyle bağlam dışında kaldı (`boltons-research-shared-subtrees`,
    `schema-json-subschema-title`)".
  - FAZ 8A B.7'deki "bağlam oluşturucu 2 vakada düzeltilecek dosyayı dışarıda bırakıyor"
    ifadesi de aynı yorumdur.
- **Neden yanlış:** context builder v2, bir dosyanın bazı parçalarını bağlama alıp sonraki
  parçalarını "token budget exhausted" gerekçesiyle `omitted` listesine yazabilir. Bu iki
  vakada referans dosya bağlamdadır; yalnızca bazı parçaları atlanmıştır. Arşivdeki
  `supplementary_analysis.json` dosyasının `reference_files_omitted_by_budget` alanı bu kısmi
  atlamayı gösterir; dosyanın bağlamda hiç olmadığını göstermez.
- **Doğru ölçüm** (satır düzeyi; `experiments/audits/validation-v1-1-rca/`,
  `docs/faz8c0-root-cause-analysis.md` §4):
  - Referans dosyaların 11/12'si bağlamdadır.
  - Referans düzeltmenin değiştirdiği satırların hiçbiri 6 vakada bağlamda değildir
    (bytes2human, omd, google-union-returns, parse, json-null-type, json-subschema-title).
  - 1 vakada (research-shared-subtrees) bu satırların 0,83'ü bağlamdadır.
  - Patch aşamasında 5 vakada hatalı satırlar modele hiç gösterilmemiştir.
- **Etkisi:** FAZ 8B'nin birincil sonuçları ve deneme kodları değişmez. Yalnızca bağlam
  sınırlılığının yorumu değişir: sorun 2 vakayla sınırlı değil, 7 vakayı etkileyen satır
  düzeyi bir seçim sorunudur.
