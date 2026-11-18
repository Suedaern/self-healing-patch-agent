# FAZ 8C-0: FAZ 8B başarısızlıklarının kök neden analizi ve iyileştirme tasarımı

**Kapsam:** FAZ 8B'de (`validation-v1-1`, 72 deneme) dondurulmuş SHPA sisteminin bağımsız
doğrulama kümesinde 0/36 (3B) ve 0/36 (7B) başarı almasının nedenleri.

**Yöntem:**
- **Salt okunur:** inceleme salt okunur yapıldı. Gerçek LLM çağrısı, test çalıştırması veya
  sistem davranışı değişikliği yok.
- **Önerilerin durumu:** bu belgedeki iyileştirmeler önerilerdir ve uygulanmamıştır.
- **Beklenen faydalar:** tahmindir; kanıtlanmış sonuç değildir.

**Veri ve betikler:** `experiments/audits/validation-v1-1-rca/`.

- **Kaynaklar** (yalnızca okundu):
  - Arşiv veritabanı (`immutable=1`).
  - `patch_diagnostics.jsonl`.
  - Çalıştırma artefaktları (`runs/artifacts/`): bağlam, prompt, analiz, baseline.
  - Vaka dosyaları ve referans düzeltmeler.
- **Artefaktların korunması:** artefaktlar FAZ 8B arşivinde yoktu (`runs/` hariç tutulmuştu).
  Bu yüzden denetim dizinine `run_artifacts.tar.gz` olarak eklendi; dosya başına SHA-256 değerleri
  `artifacts_sha256.txt` içindedir (547 dosya).
- **Betikler:** `scripts/rca_extract.py.txt` (mekanik çıkarım) ve `scripts/rca_summary.py.txt`
  (özetler ve elle kodlama). İkisi de deterministiktir; iki kez çalıştırıldı ve çıktılar bayt
  düzeyinde aynıydı.
- **Bağlamın kararlılığı:** analiz bağlamı her vakada 6 denemenin hepsinde aynıdır (bağlam
  karması tektir). Bağlam modelden bağımsızdır.
- **Satır kapsamı ölçütü:** "referans satır kapsamı", referans düzeltmenin hatalı dosyada
  değiştirdiği satırların ne kadarının modele gösterilen satır aralıklarına düştüğünü ölçer.
  Satır eklemelerinde komşu satırlar sayılır. Bu ölçüt referans düzeltmeyi kullanır; bu nedenle
  yalnızca değerlendirme içindir, sisteme girdi olamaz.

## 1. Özet bulgular

1. **Hatalı satırların görünürlüğü:** başarısızlığın en büyük yapısal nedeni bağlam oluşturmadır.
   Bağlam oluşturulan 11 vakanın 6'sında referans düzeltmenin değiştirdiği satırların hiçbiri
   analiz bağlamında yoktur. Patch aşamasında 5 vakada model hatalı satırları hiç görmemiştir. Bu
   vakalarda doğru bir `block_replacement` düzeltmesi yapısal olarak üretilemezdi.
2. **FAZ 8B'deki ifadenin düzeltilmesi:** FAZ 8B raporundaki "düzeltilecek dosya 2 vakada bütçe
   nedeniyle bağlam dışında kaldı" ifadesi eksik ve kısmen yanlıştır. Dosya düzeyinde referans
   dosyaların 11/12'si bağlamdadır (%91,7). Sorun satır düzeyindedir ve 7 vakayı etkiler (6'sında
   kapsam sıfır, 1'inde kısmi). Errata E2'ye bakın.
3. **Analizin yönü:** analiz çoğu zaman yanlış bileşeni hedefledi. 56 kodlanmış analizin 18'i
   testi suçladı (3B 14, 7B 4), 5'i yanlış kodu, 6'sı ilgisiz bir gerekçeyle reddetti. Yalnızca
   7'si geçerliydi; 7'si de 7B'den.
4. **3B'nin test dosyası önerileri:** 3B'nin 39 test dosyası değiştirme önerisi, testi suçlayan
   analizin doğrudan sonucudur. Test dosyası öneren 14 3B denemesinin 12'sinde analiz yalnızca test
   dosyalarını göstermişti. Güvenlik kuralı amacına uygun çalıştı.
5. **`block_not_found`:** 49 kez görüldü. 3B'de 12/18'i, 7B'de 17/31'i, dosyanın yalnızca bir
   kesitinin gösterildiği durumlarda oluştu: model görmediği kodu yeniden kurmaya çalıştı. Tam
   dosya gösterilen vakalarda nedenler yakın kopya (benzerlik ≥ 0,8; 5 öneri) ve yalnızca boşluk
   farkıdır (2 öneri).
6. **Uygulanan patch'ler:** 23 patch uygulandı ve hiçbiri hedef testi düzeltmedi. 16'sı referans
   bölgeden (±5 satır) uzak bir yeri değiştirdi; çoğu, gösterilen kesitte görünen ilgisiz kodu.
7. **Altyapı:** baseline altyapı hatası verdiğinde hat LLM aşamalarına devam ediyor. Baseline'ı
   doğrulanamayan geçen bir patch `PASSED_UNVERIFIED_BASELINE` ile `VERIFIED` durumuna ve PR
   aşamasına ulaşabiliyor. Bu bir üretim güvenliği açığıdır. Benchmark başarı ölçütü bundan
   etkilenmez; yalnızca `VERIFIED` başarı sayılır.

## 2. Vaka düzeyinde kök neden matrisi (teslimat 1)

**Kısaltmalar:**
- **Analiz kodları** (tek değerlendirici, elle; ölçüt `rca_summary.json` içinde):
  - V: geçerli
  - P: kısmen geçerli
  - T: testi suçluyor
  - W: yanlış hedef
  - D: ilgisiz ret
  - -: analiz başarısız (şema ihlali veya kesilme) ya da hiç çalışmadı
- **Aşamalar:**
  - SINIF: hata sınıflandırma
  - AN: LLM analizi
  - GÜV: patch güvenlik doğrulaması
  - UYG: patch uygulaması
  - ÜRT: patch üretimi
  - SAĞ: sağlayıcı/model
  - TEST: Docker testleri
  - REG: regresyon
  - ALT: altyapı
- **Kapsam:** analiz bağlamındaki referans satır kapsamı (A) ve patch aşamasındaki referans satır
  kapsamı (P).

### Özet tablo

| Vaka | Kapsam A / P | Analiz 3B / 7B | Baskın hata (3B; 7B) |
|---|---|---|---|
| boltons-research-shared-subtrees | 0,83 / – | DDD / DDD | AN ret; AN ret |
| boltons-bytes2human-boundary | 0 / 0 | PPP / PPP | UYG; UYG |
| boltons-omd-eq-plain-mapping | 0 / 0 | TTP / VVV | UYG→GÜV; TEST/REG→ÜRT |
| boltons-iset-negative-index | – / – | – / – | SINIF; SINIF |
| docstring-google-multiline-param | 1 / 1 | TTT / PTT | GÜV; UYG/GÜV |
| docstring-google-union-returns | 0 / 1 | PPP / PPP | UYG→SAĞ; TEST/UYG/ALT |
| docstring-rest-trailing-block | 1 / 1 | TTT / VVV | GÜV; TEST/toplama→UYG/ÜRT |
| docstring-epydoc-field-header | 1 / 1 | TTT / PPP | GÜV; UYG→SAĞ |
| parse-microsecond-precision | 0 / 0 | TTT / PPV | GÜV(→REG); SAĞ kesilme |
| schema-json-null-type | 0 / 0 | --- / TTP | AN şema; REG/ÜRT/UYG |
| schema-json-subschema-title | 0 / 0 | --- / -W- | SAĞ kesilme/AN; SAĞ/UYG |
| schema-wrong-key-custom-error | 1 / 1 | --W / WWW | AN şema; toplama/REG→ÜRT |

### Vaka ayrıntıları

**boltons-research-shared-subtrees**
- **Gerçek neden:** `remap()` dönüştürülmüş nesneleri `id()` ile önbelleğe alıyor. `research()`
  bu önbelleği kapatamadığı için aynı kimliği paylaşan tekrarlı alt ağaçlar bir kez ziyaret
  ediliyor.
- **Referans:** `boltons/iterutils.py`. `remap` imzası ve önbelleği (1058–1198) ile `research`
  çağrısı (1391) değişiyor.
- **Bağlam:**
  - Test, `OMD` takma adını içe aktarıyor; bu takma ad çözülemediği için `dictutils.py`'nin ilk
    200 satırı eklendi (bağlamın %31'i, ilgisiz).
  - `iterutils.py`'den içe aktarılan 9 sembol dosya sırasıyla eklendi (pairwise, windowed,
    first…).
  - `remap` 8 000 karakter sınırında kesildi.
  - `research()` (1391) bütçe bittiği için bağlama girmedi.
  - Kapsam 0,83. Değişen satırların çoğu görünür, ama hatayı ortaya çıkaran çağrı görünmüyor.
- **Sınıflandırıcı:** `PYTEST_ASSERTION_FAILURE` (doğru); traceback'te yalnızca test dosyası var.
- **Analiz:** 6/6 ret. 3B "hassas bilgi içeriyor" diyor, 7B "kodda hata yok" diyor.
- **İlk ve son aşama:** AN / AN. Patch aşamasına hiç geçilmedi.
- **Olası iyileştirme:** takma ad çözümleme (C1-b), ilgiye göre sıralama (C1-e), çağıran ve
  çağrılan zincirinin izlenmesi (C1-c), analizde ret işlemenin gözden geçirilmesi (A3).

**boltons-bytes2human-boundary**
- **Gerçek neden:** birim döngüsünde `<=` kullanılması (1024 → '1024B').
- **Referans:** `boltons/strutils.py`, satır 565 (ve docstring 561–562).
- **Bağlam:** test `from boltons import strutils` ile modülü bütün olarak içe aktarıyor. Bu
  durumda yalnızca dosyanın ilk 200 satırı alınıyor. Dosya 44,6 KB; 30 000 karakterlik patch
  sınırını aşıyor, bu yüzden patch'e de kesit (1–220) gösterildi. Kapsam A = P = 0. Bütçenin
  yalnızca %31'i kullanıldı; yani sorun bütçe değil, seçim kuralı.
- **Analiz:** 6/6 P. Doğru fonksiyon ve doğru belirti, ama mekanizma yok; çünkü fonksiyon hiç
  gösterilmedi.
- **Patch:** 18/18 `block_not_found`. 3B'de 3'ü log satırı kopyası; diğerleri görülmeyen kodun
  yeniden kurulması (benzerlik ≤ 0,44).
- **İlk ve son aşama:** UYG / UYG.
- **Olası iyileştirme:** testte çağrılan sembolün (`strutils.bytes2human`) tanımını hedeflemek
  (C1-a); patch kesitinin sembolün tamamını içermesi (B4).

**boltons-omd-eq-plain-mapping**
- **Gerçek neden:** `OrderedMultiDict.__eq__` (ve `QueryParamDict`) düz eşleme ile
  karşılaştırırken değer karşılaştırmasının sonucunu atıyor.
- **Referans:** `dictutils.py:361` ve `urlutils.py:1267`.
- **Bağlam:**
  - `OMD = OrderedMultiDict` takma adı çözülemediği için hatalı sınıf hiç seçilmedi; bağlamı
    test dosyasının içe aktardığı diğer sınıflar doldurdu (OneToOne, ManyToMany, FrozenDict…).
  - İkinci hedef testin dosyası (`test_urlutils.py`) için içe aktarma izlenmedi: v2 yalnızca
    birincil bulgunun test dosyasına bakıyor. Bu yüzden `urlutils.py` hiç seçilmedi.
  - Kapsam A = P = 0.
- **Analiz:**
  - 7B: 3/3 V ("`__eq__` yalnızca anahtarları karşılaştırıyor").
  - 3B: 2 T, 1 P.
- **Patch:**
  - 7B'nin 7 uygulanan patch'inin hepsi görünen kesitteki `FrozenDict` bölgesini (1010–1016)
    değiştirdi. Hedef testler düzelmedi; 3'ü regresyon.
  - 3B: log kopyası `block_not_found`, ardından test dosyası önerisi.
- **İlk ve son aşama:**
  - 3B: UYG / GÜV.
  - 7B: TEST veya REG / ÜRT (aynı patch'i tekrarladı).
- **Not:** bu vakada analiz doğruydu, ama patch modeli hatalı kodu göremediği için düzeltemedi.
  Sorun bağlamın patch aşamasına aktarılmasındadır.
- **Olası iyileştirme:** C1-b (takma ad), C1-f (ikincil test dosyalarının içe aktarmaları), B4.

**boltons-iset-negative-index**
- **Gerçek neden:** negatif indeks sınır denetimi yok.
- **Referans:** `boltons/setutils.py`.
- **Sınıflandırıcı:** pytest `Failed: DID NOT RAISE` satırını tanımıyor ve vakayı `UNKNOWN`
  olarak işaretliyor. Analiz bağlamı oluşturulmadı.
- **İlk ve son aşama:** SINIF / SINIF (6/6). FAZ 8A'da öngörülmüştü.
- **Olası iyileştirme:** classifier v2'de `Failed: DID NOT RAISE` satırının assertion
  kategorisine eşlenmesi (K1).

**docstring-google-multiline-param**
- **Gerçek neden:** çok satırlı parametre tanımında devam satırları birleştirilmiyor.
- **Referans:** `google.py:115–116` (satır ekleme).
- **Bağlam:** kapsam A = P = 1 (dosya küçük, patch'e tam gösterildi).
- **Analiz:** 3B 3/3 T ("testi güncelle"); 7B 1 P, 2 T.
- **Patch:**
  - 3B: 9/9 test dosyası önerisi.
  - 7B: 6 test dosyası önerisi, 1 yakın kopya `block_not_found` (0,89), 1 sözdizimi hatalı patch
    (toplama hatası, `SyntaxError`), 1 tekrar.
- **İlk ve son aşama:** GÜV / GÜV (3B); UYG veya GÜV / ÜRT veya GÜV (7B).
- **Olası iyileştirme:** test dosyalarını salt okunur belirtim olarak tanımlamak ve analizi
  kaynak koda yöneltmek (A1); boşluğa toleranslı eşleşme (B1).

**docstring-google-union-returns**
- **Gerçek neden:** modül düzeyindeki `MULTIPLE_PATTERN` düzenli ifadesi `int | str:` biçimini
  tanımıyor.
- **Referans:** `google.py:46`.
- **Bağlam:**
  - Modül düzeyi atamalar seçilemiyor (yalnızca `def` ve `class`); analizde kapsam 0.
  - Patch aşamasında dosya tam gösterildi; kapsam 1.
- **Analiz:** 6/6 P. Doğru dosya ve belirti, yanlış yer (3B değeri özel durum olarak
  ayarlıyor, 7B `_build_multi_meta` diyor).
- **Patch:**
  - 3B: `block_not_found` (2'si yakın kopya, benzerlik ≥ 0,98), ardından çıktı kesilmesi.
  - 7B: uygulanan patch 181–190 bölgesinde; test geçmedi. Aynı patch (`6a84d7ae`) FAZ 8B'deki
    altyapı hatalı denemede (pozisyon 71) yeniden üretildi; bu patch tekrar 0'da test edilmiş ve
    başarısız olmuştu.
- **İlk ve son aşama:**
  - 3B: UYG / SAĞ veya UYG.
  - 7B: TEST, UYG veya ALT / UYG veya ALT.
- **Olası iyileştirme:** modül düzeyi adlara bağlam (C1-d), B1.

**docstring-rest-trailing-block**
- **Gerçek neden:** alan düzenli ifadesi alan listesinden sonraki bloğu son alana katıyor.
- **Referans:** `rest.py:129–133` ve 155–156.
- **Bağlam:** kapsam A = P = 1.
- **Analiz:** 7B 3/3 V; 3B 3/3 T.
- **Patch:**
  - 7B'nin 5 uygulanan patch'i referans bölgenin yakınında, ama düzeltme tek satırlık ve
    yetersiz. Sonuçlar: 2 test hatası, 1 regresyon (10 yeni hata), 2 `IndentationError`
    (toplama hatası).
  - 3B: 9/9 test dosyası önerisi.
- **İlk ve son aşama:** GÜV / GÜV (3B); TEST / UYG veya ÜRT (7B).
- **Not:** bu vaka, bağlam ve analiz doğru olduğunda bile çok parçalı bir düzeltmenin (referans
  27 satır ekliyor) `block_replacement` ve tek deneme bütçesiyle zor olduğunu gösterir.
- **Olası iyileştirme:** test geri bildirimi ile yeniden deneme (S2); sözdizimi ön denetimi (B5).

**docstring-epydoc-field-header**
- **Gerçek neden:** alan desenleri `re.search` ile parçanın her yerinde aranıyor.
- **Referans:** `epydoc.py:74–78`.
- **Bağlam:** kapsam A = P = 1.
- **Analiz:** 3B 3/3 T; 7B 3/3 P.
- **Patch:**
  - 7B: `block_not_found` (2 yalnızca boşluk farkı, 1 yakın kopya 0,97, 2 kısmi), 1 uygulanan
    patch (referans bölgede; 0/9 hedef düzeldi), 2 kez 600 s zaman aşımı.
  - 3B: 9/9 test dosyası önerisi.
- **İlk ve son aşama:** GÜV / GÜV (3B); UYG / UYG veya SAĞ (7B).
- **Not:** FAZ 8A'da öngörülen "test zaman aşımı" görülmedi; bunun yerine LLM zaman aşımı oldu.
- **Olası iyileştirme:** B1 (boşluk farkları bu vakada 2 öneriyi doğrudan reddettirdi), A1.

**parse-microsecond-precision**
- **Gerçek neden:** kesirli saniye `float` üzerinden dönüştürülüyor.
- **Referans:** `parse.py:222`.
- **Bağlam:**
  - Modül bütün olarak içe aktarıldığı için yalnızca ilk 200 satır alınıyor; kapsam A = 0.
  - Dosya 35,8 KB; patch'e kesit 1–220 gösterildi. Kapsam P = 0; hatalı satır kesitin hemen
    2 satır dışında.
- **Analiz:** 3B 3/3 T ("testin toleransını gevşet"); 7B 2 P, 1 V (`date_convert` kesirli saniye).
- **Patch:**
  - 7B: 3/3 çıktı token sınırı (2048). Çıktı içeriği kaydedilmediği için neden bilinmiyor.
  - 3B: test dosyası önerileri; 1 uygulanan patch'te 5 yeni hata (`ValueError`, regresyon).
- **İlk ve son aşama:** GÜV / GÜV veya REG (3B); SAĞ / SAĞ (7B).
- **Olası iyileştirme:** C1-a, B4, kesilen çıktının kaydedilmesi (R1).

**schema-json-null-type**
- **Gerçek neden:** `json_schema()` `None` için `{'type': None}` üretiyor.
- **Referans:** `schema/__init__.py:704` ve `739`.
- **Bağlam:**
  - `Schema` sınıfı (350–859) 8 000 karakter sınırında 538'de kesildi; `json_schema` metodu
    görünmüyor.
  - Bağlamın %95'i referans dosyadan, ama hatalı satırları içeren parça payı 0.
  - Patch kesiti (37–558, 842–958) de bu satırları içermiyor.
- **Analiz:**
  - 3B: 3/3 şema ihlali (`confidence` 95; 0–1 yerine yüzde).
  - 7B: 2 T (testteki şemayı `Const(None)` yapmayı öneriyor), 1 P.
- **Patch (7B):** uygulanan patch'ler dosya sonu (944–950) ve 362–368 bölgesinde. Sonuçlar:
  1 regresyon, 1 toplama hatası (`RecursionError`), tekrarlar, `block_not_found`.
- **İlk ve son aşama:** AN / AN (3B); REG, ÜRT veya UYG / ÜRT veya UYG (7B).
- **Olası iyileştirme:**
  - Büyük sınıflarda metot düzeyinde seçim (C1-c).
  - `confidence` için şema ve doğrulama uyumu (A2).

**schema-json-subschema-title**
- **Gerçek neden:** iç içe `Schema` nesnelerinin adı `title` olarak aktarılmıyor.
- **Referans:** `schema/__init__.py:673–674`.
- **Bağlam:** bütçe tamamen doldu (5999/6000). Hatanın bulunduğu bölge görünmüyor; patch kesiti
  37–553.
- **Analiz:**
  - 4/6 kesilme (çıktı sınırı).
  - 3B'de 1 şema ihlali.
  - 7B'de 1 W ("tanımlar eksik").
- **İlk ve son aşama:** SAĞ / SAĞ (çoğunlukla).
- **Olası iyileştirme:** C1-c, R1, çıktı bütçesinin gözden geçirilmesi (O1).

**schema-wrong-key-custom-error**
- **Gerçek neden:** anahtar şemasının özel hata mesajı, anahtar yanlış raporlanırken atılıyor.
- **Referans:** `schema/__init__.py` 461–473 ve 528.
- **Bağlam:** traceback'te kaynak dosya çerçevesi bulunan tek vaka bu; kapsam A = P = 1.
- **Analiz:**
  - 3B: 2 şema ihlali (`confidence` 100); 1 W (ilgisiz bir ayrıştırıcı hata mesajını kök neden
    olarak yazdı ve reddetti).
  - 7B: 3/3 W ("`Const` sınıfı kullanılmıyor").
- **Patch (7B):** dosya sonundaki `Const` bölgesi (954–963) değiştirildi. Sonuçlar: 2 toplama
  hatası (`ImportError`), 2 regresyon, tekrarlar.
- **İlk ve son aşama:** AN / AN (3B); toplama veya REG / ÜRT (7B).
- **Not:** bağlam doğru olduğu halde analiz bağlamın sonundaki ilgisiz bir sınıfa yöneldi.
  Bağlam 18 parçalıydı; hatalı bölge, traceback çerçevesinden seçilen ve 8 000 karakterde
  kesilen 359–547 parçasının içindeydi. Bu parçanın ardından içe aktarılan sınıflar
  (`Optional`, `Hook`, `Const`…) geliyordu.
- **Olası iyileştirme:** C1-e (ilgiye göre sıralama ve daha az gürültü), A1.

## 3. Bileşen düzeyinde başarısızlık analizi (teslimat 2)

Aşağıdaki sayılar denemeler boyunca görülen her aşamayı içerir; yalnızca son hata kodu değildir.
Kaynak: `rca_summary.json`, `failure_stages`.

| Bileşen | 3B: ilk hata / herhangi bir denemede / son hata | 7B: ilk / herhangi / son |
|---|---|---|
| Hata sınıflandırma | 3 / 3 / 3 | 3 / 3 / 3 |
| LLM analizi (şema, ret) | 10 / 10 / 10 | 3 / 3 / 3 |
| Sağlayıcı/model (kesilme, zaman aşımı) | 2 / 5 / 5 | 4 / 7 / 7 |
| Patch üretimi (tekrar, değişiklik yok) | 0 / 0 / 0 | 1 / 9 / 9 |
| Patch güvenlik doğrulaması | 12 / 14 / 13 | 2 / 2 / 2 |
| Patch uygulaması (`block_not_found`) | 9 / 9 / 4 | 11 / 14 / 10 |
| Docker testleri (test hatası) | 0 / 0 / 0 | 5 / 6 / 0 |
| Docker testleri (toplama hatası) | 0 / 0 / 0 | 3 / 5 / 0 |
| Regresyon kontrolü | 0 / 1 / 1 | 3 / 4 / 1 |
| Docker altyapısı | 0 / 0 / 0 | 1 / 1 / 1 |

**Koşul olarak etkileyen bileşenler** (son hata kodunda görünmez):

- **Context oluşturma:**
  - Hatalı satırlar analiz bağlamında yok: 6 vaka (36 deneme).
  - Patch aşamasında yok: 5 vaka.
  - Bu denemelerde başka bir aşama "son hata" olarak görünüyor; ama düzeltme yapısal olarak
    zaten olanaksızdı.
- **LLM analizi:** testi suçlayan analiz 18 denemede patch aşamasını yanlış dosyaya
  yönlendirdi. 3B'de test dosyası öneren 14 denemenin 12'sinde analiz yalnızca test
  dosyalarını göstermişti.

## 4. Bağlam oluşturma analizi ve context builder v3 tasarımı (teslimat 3)

### 4.1 Ölçümler (11 vaka; `iset` sınıflandırıcıda durdu)

| Ölçüt | Değer |
|---|---|
| Referans dosyaların bağlamda bulunma oranı (dosya düzeyi) | 11/12 (%91,7) |
| Değişen satırların tamamı bağlamda | 4 vaka |
| Değişen satırların kısmen bağlamda | 1 vaka (0,83) |
| Değişen satırların hiçbiri bağlamda değil | 6 vaka |
| Traceback'te referans kaynak dosya bulunan vaka | 1/11 |
| Bağlamın, değişen satırları içeren parçalardaki payı (medyan) | 0,00 (aralık 0–0,61) |
| Bütçe kullanımı | %24–%100; 7 vakada %60'ın altında |

**Traceback'ten kaynağa geçiş:**
- Assertion hatalarında traceback test fonksiyonunda biter. 10/11 vakada traceback'te yalnızca
  test dosyası vardır; kaynak dosyaya traceback üzerinden geçilemiyor.
- v2 kaynak dosyaya testin içe aktarmaları üzerinden ulaşır. Bu dosya düzeyinde çoğunlukla
  doğrudur (11/12), ama satır düzeyinde zayıftır.

**Token bütçesinin dağılımı:**
- Referans dosyanın payı yüksektir (%63–%95).
- Bu payın büyük kısmı, test dosyasının içe aktardığı ama hatayla ilgisi olmayan sembollere
  gider. Örnekler: `omd` vakasında OneToOne, ManyToMany ve FrozenDict; `schema` vakalarında
  hata sınıfları, `Optional`, `Hook`.
- Başka dosyaların payı küçüktür. İstisna `research`: çözülemeyen `OMD` takma adı yüzünden
  `dictutils.py` başı bağlamın %31'ini kaplıyor.
- Bütçe sınırı yalnızca `research` ve `subschema` vakalarında belirleyicidir. `bytes2human` ve
  `parse` vakalarında bütçenin %24–31'i kullanıldığı halde kapsam 0'dır. Sorun seçim
  kuralıdır, bütçe değildir.

### 4.2 Mekanizmalar (v2 kodunda doğrulandı)

| Kod | Mekanizma | Etkilenen vakalar |
|---|---|---|
| M1 | Modül bütün olarak içe aktarılınca (`from pkg import mod`, `import pkg.mod`) yalnızca dosyanın ilk 200 satırı alınıyor | bytes2human, parse |
| M2 | Takma ad (`OMD = OrderedMultiDict`) çözülmüyor; sembol bulunamayınca dosyanın ilk 200 satırına düşülüyor | omd, research |
| M3 | Parça başına 8 000 karakter sınırı büyük sınıf ve fonksiyonları baştan kesiyor (`Schema` 510 satır, `remap`) | json-null, subschema, research |
| M4 | Yalnızca üst düzey `def`/`class` seçilebiliyor; modül düzeyi atamalar (düzenli ifadeler, sabitler) seçilemiyor | union-returns |
| M5 | İçe aktarılan semboller ilgiye göre değil dosya sırasına göre ekleniyor; ilgisiz semboller bütçeyi tüketiyor | research, json-null, subschema, omd |
| M6 | Yalnızca birincil bulgunun test dosyasının içe aktarmaları izleniyor; ikincil hedef testler izlenmiyor | omd (`urlutils.py`) |
| M7 | Patch aşaması 30 000 karakteri aşan dosyalarda yalnızca analiz parçalarının ±20 satırını gösteriyor; analizde görünmeyen satırlar patch aşamasında da görünmüyor | bytes2human, omd, parse, json-null, subschema |

12 referans dosyanın 9'u (7 farklı dosya) 30 000 karakteri aşıyor (34–57 KB). Gerçek projelerde bu durum yaygındır;
geliştirme kümesindeki sentetik dosyalar küçüktü.

### 4.3 Context builder v3 önerisi (uygulanmadı)

Bütün kurallar yalnızca CI logu ve depo dosyalarından türetilir. Referans düzeltme veya
benchmark meta verisi kullanılmaz. v1 ve v2 bayt düzeyinde korunur; v3 ayrı bir sistem
sürümüdür.

- **C1-a, test gövdesinden çağrılan sembol hedefleme:** başarısız test fonksiyonunun AST'sinden
  çağrılan adlar çıkarılır (`strutils.bytes2human`, `parse.parse`, `Schema(...).json_schema`).
  Bunlar içe aktarma tablosu ile çözülür; tanımın kendisi (fonksiyon veya metot) seçilir.
  Modül bütün olarak içe aktarılsa bile ilk 200 satır yerine çağrılan tanım alınır (M1).
- **C1-b, takma ad çözümleme:** modül düzeyinde `Ad = BaşkaAd` atamaları izlenir (M2).
  Sembol bulunamazsa dosya başına düşmek yerine "çözülemedi" olarak kaydedilir.
- **C1-c, metot düzeyinde seçim:** büyük sınıflar baştan kesilmez. Önce sınıf başlığı ve metot
  imzalarından oluşan bir özet, sonra test tarafından çağrılan metotların gövdeleri eklenir
  (M3).
- **C1-d, modül düzeyi adlar:** seçilen fonksiyonun gövdesinde kullanılan modül düzeyi adların
  (sabitler, derlenmiş düzenli ifadeler) tanım satırları eklenir (M4).
- **C1-e, ilgi sırası ve bütçe paylaşımı:** adaylar kesin bir sırayla sıralanır:
  1. traceback çerçeveleri;
  2. test gövdesinde çağrılan tanımlar;
  3. bunların çağırdığı ve aynı dosyadaki tanımlar (derinlik 1);
  4. diğer içe aktarılan semboller.

  Her gruba bütçe üst sınırı konur. Dosya sırası kullanılmaz (M5).
- **C1-f, bütün hedef testler:** her başarısız testin dosyası ve içe aktarmaları izlenir (M6).
- **C1-g, patch aşamasıyla uyum (B4 ile birlikte):** patch kesiti, bağlamda seçilen
  tanımların tamamını içerir. ±20 satır yerine tanım sınırları kullanılır (M7).
- **Gözlemlenebilirlik:** her parça için seçilme kuralı (C1-a…f) etiketlenir. Bütçe yüzünden
  atlanan aday tanımlar listelenir.

**Önce LLM'siz doğrulama:** v3, 12 doğrulama vakası ve 49 geliştirme vakası üzerinde referans
satır kapsamı ile ölçülebilir. Bu ölçüm LLM gerektirmez. Ancak doğrulama vakaları artık
incelenmiş olduğu için bu ölçüm geliştirme ölçümüdür (bkz. bölüm 8).

## 5. Patch üretimi ve uygulama analizi (teslimat 4)

### 5.1 Hata türleri

| Tür | 3B | 7B | Kök neden | Çözüm önerisi |
|---|---|---|---|---|
| `test_file_forbidden` | 39 (14 deneme) | 6 (2 deneme) | Testi suçlayan analiz (14 denemenin 12'sinde analiz yalnızca test dosyalarını gösteriyordu). Patch prompt'u test dosyalarını düzenlenebilir listede göstermiyor, ama analiz metni onları öneriyor. | A1: analizde test dosyaları "belirtim", düzeltme hedefi değil. Analizin `affected_files` alanında en az bir düzenlenebilir kaynak dosya olmalı, aksi hâlde analiz geçersiz sayılmalı. Patch prompt'una aktarılan analizde test yolları "salt okunur" olarak işaretlenmeli. Güvenlik kuralı değişmez. |
| `block_not_found` | 18 | 31 | Kesit görünümünde görülmeyen kodun yeniden kurulması (3B 12/18, 7B 17/31). 3B'de 6 log satırı kopyası (`>`, `E` önekleri). Tam dosyada yakın kopya ve boşluk farkı. | B4 (görünürlük). B1 (boşluğa toleranslı ama tek eşleşmeli eşleşme). Log önekli `old_block` için açık ret kodu (B6). |
| `duplicate_patch` | 0 | 12 | `retry_no_feedback`: 2. ve 3. denemenin prompt'u yalnızca nötr notla farklılaşıyor. T=0'da önceki denemeyle aynı ham çıktı: 3B 13/40, 7B 11/49 deneme. | S2: test geri bildirimli strateji (FAZ 7C'de ölçülmüştü) veya aynı çıktıyı LLM'i yeniden çağırmadan önce tespit etmek. Bu bir strateji seçimidir; karşılaştırılabilirliği etkiler. |
| `no_op_change` | 0 | 1 | `old_block` = `new_block` | Mevcut ret yeterli. |
| Analiz şema ihlali | 6 | 0 | `confidence` 95 veya 100 (0–1 yerine yüzde). JSON onarım denemesi aynı değeri tekrarladı. | A2: onarım prompt'unda alan aralığının açıkça belirtilmesi. 1–100 aralığını /100 ile otomatik normalleştirmek doğrulamayı gevşetir; önerilmez ya da açıkça sürümlenmelidir. |
| Çıktı token sınırı | 3 patch + 2 analiz | 3 patch + 2 analiz | İçerik kaydedilmedi (`raw_outputs` boş). Tekrar mı, uzun `new_block` mu olduğu bilinmiyor. 7B'de 3/3 `parse` (hatalı satır görünmüyordu). | R1: kesilen ve başarısız çıktıların kaydı. O1: sınırın ayrı bir ablation ile incelenmesi. |
| Test toplama hatası | 0 | 6 | Sözdizimi ve girinti bozan patch'ler (`SyntaxError`, `IndentationError`), içe aktarma (`ImportError`), sonsuz özyineleme (`RecursionError`). | B5: uygulanmadan önce değişen dosyanın `ast.parse` ile sözdizimi ön denetimi. Docker'a gitmeden ret; deneme sayılır. |
| Regresyon | 1 | 7 | Patch'ler ilgisiz bölgeyi değiştirdi (uygulanan 23 patch'in 16'sı referans bölgeden uzak). | Kök neden görünürlük ve analizdir (C1, A1). Regresyon denetimi doğru çalıştı. |

Uygulanan 23 patch'in hiçbiri hedef testlerden birini düzeltmedi. 7'si referans bölgenin ±5
satır yakınındaydı (epydoc 1, rest 5, parse 1).

### 5.2 `block_replacement` formatının sınırlamaları

1. **Birebir kopya zorunluluğu:** model `old_block`'u dosyadan birebir yeniden üretmelidir.
   Küçük modeller boşluğu ve satır sonlarını normalleştiriyor (2 yalnızca boşluk farkı, 5 yakın
   kopya).
2. **Kesit görünümü:** büyük dosyalarda kesit gösteriliyor, ama `old_block` dosyanın tamamında
   tek olarak eşleşmeli. Kesit dışındaki kodu "hatırlamaya" çalışan model `block_not_found`
   alıyor.
3. **Konum bilgisi yok:** satır numarası olmadığı için kısa ve tekrarlı bloklar belirsiz kalır
   (bu deneyde görülmedi, ama kural gereği reddedilir).
4. **Çıktı maliyeti:** her değişiklik eski ve yeni bloğu tekrarlar. Uzun bloklar 2048 token
   sınırına yaklaşır.

### 5.3 Önerilen uygulama mekanizmaları

- **B1, `block-v2` eşleşmesi:**
  - Algoritma:
    1. Önce birebir eşleşme denenir.
    2. Yoksa, satır sonu boşlukları ve ortak girinti farkı normalleştirilerek eşleşme
       aranır. Yalnızca **tek** eşleşme kabul edilir.
    3. Değiştirme, dosyadaki özgün metin aralığına uygulanır. Yeni bloğun girintisi, eşleşen
       bloğa göre yeniden hizalanır.
  - **Güvenlik:**
    - Yol, dosya, satır sınırı ve belirsizlik kuralları aynen kalır.
    - Toleranslı eşleşme yalnızca boşluk karakterlerini kapsar; içerik farkı kabul edilmez.
    - Hangi eşleşme kipinin kullanıldığı tanılamaya yazılır.
  - **Geriye dönük uyumluluk:** yeni bir uygulama sürümüdür (`patch_apply: block-v2`). Eski
    deneyler `block-v1` ile kayıtlıdır ve değişmez.
  - **Etki tahmini (yalnızca bu veride):** reddedilen 49 öneriden 2'si doğrudan uygulanabilir
    hâle gelirdi. Yakın kopyalar (5) içerik farkı içerdiği için kapsam dışıdır.
- **B2, satır çapalı düzenleme** (alternatif):
  - Mekanizma: satır numaralı görünüm üzerinden (`start_line`, `end_line`, beklenen eski içerik
    karması veya ilk satırı) düzenleme. `unified_diff` kipindeki satır numaralı görünüm zaten
    var.
  - **Risk:** kesit içi numaralar doğru olmalı; eski içerik denetimi zorunlu tutulmalı.
  - **Değerlendirme:** B1'den daha büyük bir değişikliktir; prompt formatı değişir.
- **B3, AST düzeyinde düzenleme** ("`X` fonksiyonunun gövdesini değiştir"): en güvenilir
  eşleşmeyi sağlar, ama karmaşıklığı yüksektir. P2.
- **B4, tanım bütünlüğü olan patch kesiti:** C1-g ile aynı. Kesit, odak satırını içeren tanımın
  tamamını gösterir.
- **B5, sözdizimi ön denetimi:** uygulanmış dosya `ast.parse` ile kontrol edilir. Bozuksa
  `syntax_error` ret kodu verilir. Docker çalıştırılmaz; güvenlik etkisi yoktur.
- **B6, log öneki tespiti:** `old_block` pytest çıktısı öneki (`>   `, `E   `) içeriyorsa
  `log_copy` ret kodu verilir. Bu yalnızca tanılama içindir.

## 6. Altyapı hata yönetimi tasarımı (teslimat 5)

### 6.1 Mevcut davranış (kodla doğrulandı)

1. **Analiz baseline'dan önce çalışıyor:** analiz (LLM) baseline testinden önce çalışıyor;
   repair controller "başarılı analizden sonra" başlıyor. Pozisyon 71'de analiz 16:10'da
   yapıldı, baseline 16:12'de `INFRA_ERROR` verdi.
2. **Baseline doğrulanamazsa döngü sürüyor:** baseline `INFRA_ERROR` veya `TIMEOUT` olursa
   `baseline_reproduced` = None olur ve döngü devam eder (`repair_controller._baseline`). Patch
   üretilir ve uygulanır.
3. **Doğrulanmamış başarı yayımlanabiliyor:** patch testleri geçerse `decide()`
   `PASSED_UNVERIFIED_BASELINE` döndürür. Controller run durumunu `VERIFIED` yapar ve PR
   aşamasını çağırır. PR aşaması (`_verified_commit`) bu sonucu kabul eder. Benchmark başarısı
   etkilenmez (yalnızca `VERIFIED`), ama üretimde doğrulanmamış bir onarım yayımlanabilir.
4. **Patch sonrası altyapı hatası doğru ayrılıyor:** test `INFRA_ERROR` verirse run
   `FAILED (test_infra_error)` olur, patch suçlanmaz. Gerçek test başarısızlığı (`TESTS_FAILED`,
   `REGRESSION`) ile karışmaz.
5. **Executor'da Docker koruması yok:** executor deneme öncesinde bellek ve model izolasyonu
   korumalarını uygular, ama Docker sağlık koruması yoktur. Altyapı hatasıyla biten deneme
   `COMPLETED` olur ve `--resume` onu yeniden çalıştırmaz.

### 6.2 Önerilen davranış (`infra-guard-v1`, uygulanmadı)

- **I1, deneme öncesi altyapı koruması** (executor):
  - Her denemeden önce Docker daemon yanıtı (`docker version`) ve test imajı kimliğinin plandaki
    kimlikle eşleşmesi denetlenir.
  - Başarısızlıkta bellek korumasıyla aynı yol izlenir: olay kaydı, `stop_reason="infra_guard"`,
    deneme `PENDING` kalır.
  - `--resume` aynı yapılandırmayla devam eder. LLM çağrısı yapılmaz.
- **I2, LLM'den önce sağlıklı baseline:**
  - Yeni ayar: `RepairSettings.require_healthy_baseline` (yeni sistem sürümünde varsayılan
    `True`; eski sürümlerde `False`).
  - Baseline, analizden önce çalıştırılır; ya da en azından bir sağlık denetimi analizden önce
    yapılır.
  - Baseline `INFRA_ERROR` verirse run, hiçbir LLM çağrısı yapılmadan
    `FAILED (infra_baseline_unavailable)` ile biter. Sonuç `INFRA_ERROR` olur ve deneme hakkı
    harcanmaz.
  - Baseline `TIMEOUT` ayrı bir koddur (`baseline_timeout`). Bu durumda da LLM çağrısı yapılmaz.
- **I3, doğrulanmamış başarı yayımlanmaz:**
  - `PASSED_UNVERIFIED_BASELINE`, run durumunu `VERIFIED` yapmaz; yeni durum
    `NEEDS_REVIEW` olur ve PR aşaması çağrılmaz.
  - PR ön koşulu yalnızca `VERIFIED` olur.
  - Yapılandırma ile eski davranış seçilebilir, ama varsayılan katıdır.
- **I4, döngü içi altyapı hatası:**
  - Run düzeyindeki davranış korunur: durdur, `INFRA_ERROR`, patch suçlanmaz.
  - Executor, bu denemeyi `INFRA_INTERRUPTED` olarak işaretler ve oturumu durdurur. Önceki yürütme
    `trial_executions` içinde kalır.
  - `--resume` denemeyi baştan bir kez daha çalıştırır.
  - Bu kural yeni deneylerde önceden kayıt altına alınmalıdır. FAZ 8B'ye geriye dönük
    uygulanmaz.
- **I5, kayıt:** her altyapı olayında (zaman, aşama, kod, ayrıntı, LLM çağrısı yapıldı mı)
  `experiment_runs.environment` kaydı tutulur.

### 6.3 Test planı

| Test | Beklenen |
|---|---|
| Sahte koşucu baseline'da `INFRA_ERROR` döndürür | Sağlayıcı casusu 0 çağrı; run `FAILED (infra_baseline_unavailable)`; sonuç `INFRA_ERROR`; patch kaydı yok |
| Baseline `TIMEOUT` | Aynı şekilde LLM çağrısı yok; kod `baseline_timeout` |
| Baseline sağlıklı, patch sonrası `INFRA_ERROR` | Sonuç `INFRA_ERROR`, `TESTS_FAILED` değil; patch suçlanmaz; deneme `INFRA_INTERRUPTED` |
| Doğrulanmamış baseline ile geçen patch (eski ayar) | Durum `NEEDS_REVIEW`; PR aşaması çağrılmaz; benchmark başarısı sayılmaz |
| Executor: Docker yanıt vermiyor | `stop_reason="infra_guard"`; deneme `PENDING`; LLM çağrısı yok |
| Resume | Durdurulan veya kesilen deneme tam bir kez yeniden yürütülür; diğerleri yeniden çalışmaz; `executions_per_trial` doğru |
| Geriye dönük uyumluluk | `require_healthy_baseline=False` ile mevcut altın testler ve arşiv analizleri değişmez |
| Uçtan uca (Docker, işaretli test) | Daemon durdurulmuş taklit (sahte `docker` CLI) ile I1 ve I2 |

## 7. İyileştirme önceliklendirmesi (teslimat 6)

**Okuma notları:**
- **"Etkilenen vaka":** FAZ 8B'de sorunun görüldüğü vaka sayısı (12 desteklenen vaka
  üzerinden).
- **"Beklenen fayda":** tahmindir. Çoğu öneri başarı için **gerekli** bir koşulu sağlar ama
  **yeterli** değildir. Örneğin hatalı satırların görünür olduğu 5 vakada da başarı 0'dı.

### P0

| Öneri | Sorun | Etkilenen | Beklenen fayda (tahmin) | Güvenlik riski | Karmaşıklık | Yeni testler | Karşılaştırılabilirlik |
|---|---|---|---|---|---|---|---|
| I1–I5 altyapı koruması | Sağlıksız altyapıda LLM çağrısı; doğrulanmamış başarının PR'a gitmesi | 1 deneme (8B); üretimde tüm runlar | Başarı oranına etkisi beklenmez; yanlış `VERIFIED` ve boşa LLM çağrısı engellenir | Azaltır | Orta | §6.3 | Başarı ölçütü değişmez; sistem sürümü değişir (`infra-guard-v1`) |
| C1 context builder v3 (a–g) | Hatalı satırlar bağlamda veya patch görünümünde yok | 7 vaka (6 sıfır + 1 kısmi kapsam) | Bu vakalarda düzeltme şu an yapısal olarak imkânsız; v3 bunu olanaklı kılar. Başarıya katkısı bilinmiyor (görünür 5 vakada da 0) | Düşük (yalnızca okuma; yol politikası aynı) | Yüksek | Altın bağlam testleri, LLM'siz kapsam ölçümü, v1/v2 değişmezlik testleri | Yeni bağlam sürümü; eski sonuçlar v2 ile kalır |
| A1 test belirtimi ve analiz yönlendirme | Testi suçlayan analiz → test dosyası önerileri | 6 vaka (18 T analizi); 3B'de 14 deneme | 3B'de 39 önerinin büyük kısmı kaynak dosyaya yönelebilir; doğru düzeltme garantisi yok | Düşük (güvenlik kuralı aynen kalır) | Düşük–orta (prompt ve doğrulama sürümü) | Analiz grounding birim testleri; prompt hash testleri | Yeni prompt sürümleri (`analysis-v2`, `patch-v3`); prompt değişikliği olduğu için ayrı ablation gerekir |
| R1 başarısız ve kesilen çıktıların kaydı | Kesilme nedenleri bilinmiyor | 10 çağrı | Yalnızca gözlemlenebilirlik | Gizli bilgi temizleme mevcut boru hattından geçmeli | Düşük | Tanılama birim testleri | Davranışı değiştirmez |

### P1

| Öneri | Sorun | Etkilenen | Beklenen fayda (tahmin) | Güvenlik riski | Karmaşıklık | Yeni testler | Karşılaştırılabilirlik |
|---|---|---|---|---|---|---|---|
| B4 tanım bütünlüğü olan patch kesiti | Patch modeli hatalı satırları görmüyor | 5 vaka | C1 ile birlikte görünürlüğü sağlar | Yok (yalnızca gösterim) | Orta | Kesit birim testleri | Patch girdi biçimi değişir (sürümlenir) |
| B1 `block-v2` boşluk toleranslı eşleşme | Birebir kopya zorunluluğu | 2 öneri (doğrudan) | Küçük | Orta: yalnızca boşluk toleransı ve tek eşleşme şartıyla sınırlı | Orta | Eşleşme ve belirsizlik testleri; özellik tabanlı testler | Yeni uygulama sürümü |
| B5 sözdizimi ön denetimi | Toplama hataları Docker'a kadar gidiyor | 6 test çalıştırması | Docker süresi azalır; başarıya doğrudan etkisi yok | Yok | Düşük | Birim testleri | Ret kodu eklenir; deneme sayımı aynı |
| A2 `confidence` aralığı | Şema ihlali | 3 vaka, 6 deneme (3B) | Bu denemeler patch aşamasına ulaşır | Düşük | Düşük | Onarım prompt'u testleri | Prompt sürümü |
| A3 analiz reddi | İlgisiz retler ("hassas bilgi") | 1 vaka, 6 deneme | Belirsiz; kısmen bağlam sorunu (research) | Düşük | Düşük | Ret kayıt testleri | Prompt sürümü |
| S2 geri bildirimli yeniden deneme | Aynı çıktının tekrarı | 24 aynı çıktı, 12 `duplicate_patch` | FAZ 7C-2'de geri bildirim nötr nota göre üstün bulunmamıştı (C − B −0,048); belirsiz | Düşük (geri bildirim güvenilmeyen veri olarak işaretli) | Düşük (mevcut) | Mevcut | Strateji değişikliği; yeniden ölçüm gerekir |

### P2

| Öneri | Sorun | Etkilenen | Beklenen fayda (tahmin) | Güvenlik riski | Karmaşıklık | Yeni testler | Karşılaştırılabilirlik |
|---|---|---|---|---|---|---|---|
| K1 classifier v2 (`DID NOT RAISE`, karma türler) | Yanlış ret (1 desteklenen), yanlış kabul (2 desteklenmeyen) | 1 + 2 vaka | 1 vaka onarım döngüsüne girer; 2 desteklenmeyen vaka doğru reddedilir | Düşük | Düşük | Altın sınıflandırma testleri | Sınıflandırıcı sürümü; desteklenen vaka tanımı değişebilir |
| O1 çıktı token sınırı | Kesilme | 10 çağrı | Belirsiz; R1 verisi olmadan önerilmez | Yok | Düşük (parametre) | – | Model parametresi değişir; ayrı ablation |
| B2 / B3 satır çapalı veya AST düzenleme | `block_replacement` sınırları | – | B1 ve B4 sonrası yeniden değerlendirilmeli | Orta | Yüksek | Kapsamlı | Yeni patch formatı |
| B6 log öneki tespiti | Log kopyası `old_block` | 6 öneri | Tanılama | Yok | Düşük | Birim | Ret kodu ayrımı |

## 8. Akademik değerlendirme planı (teslimat 7 ve 8)

### 8.1 Sürümler ve etiketler

- **SHPA-v1:** dondurulmuş sistem; commit `8f7c7a9`, context v2, classifier v1, `analysis-v1`,
  `patch-v2`, `block_replacement`.
  - FAZ 8B sonucu (0/36, 0/36) bu sürümün bağımsız doğrulama sonucudur ve **değiştirilmez**.
  - Arşiv `experiments/archive/validation-v1-1`; errata E1 ve E2 korunur.
- **SHPA-v2:** iyileştirilmiş sürüm. Her bileşen ayrı sürüm etiketi taşır: `context v3`,
  `infra-guard-v1`, `patch_apply block-v2`, `analysis-v2`, `patch-v3`, gerekirse classifier v2.
  `system_version` kaydı bütün bileşenleri içerir.
- **`validation-v1` artık incelenmiş bir kümedir:** bu analizde vakalar, bağlamları ve referans
  düzeltmeleri ayrıntılı incelendi. SHPA-v2'nin bu 12 vakadaki sonuçları
  **"geliştirme/iyileştirme değerlendirmesi"** olarak etiketlenir ve genelleme kanıtı sayılmaz.
  Tasarım bu vakalara bakılarak yapıldığı için iyimser yanlılık (seçim ve aşırı uyum) beklenir.

### 8.2 Kontrollü iyileştirme ve ablation planı (taslak; her adım ayrı onay ve önceden kayıt ister)

**Aşama 0, LLM'siz ölçümler (ucuz, deterministik):**

| Ölçüm | Kümeler | Ölçüt |
|---|---|---|
| Context v3 ve v2 karşılaştırması | `validation-v1` (12), geliştirme kümesi (49) | Referans satır kapsamı, patch görünürlüğü, bağlam boyutu |
| Classifier v2 ve v1 karşılaştırması | 17 + 54 vaka | Etiket uyumu |
| `block-v2` | FAZ 7C, 7D ve 8B'nin kayıtlı patch önerileri (yeniden oynatma) | Uygulanabilirlik değişimi |
| B5 | Kayıtlı uygulanmış patch'ler | Toplama hatalarının ön tespiti |

**Aşama 1, LLM'li ablation:** ana model 3B (deneme başına yaklaşık 74 s); geliştirme
değerlendirmesi olarak `validation-v1` ve geliştirme kümesi üzerinde.

1. **Sistemler:**

   | Sistem | Tanım |
   |---|---|
   | v1 | Referans; FAZ 8B ve 7D-2 sonuçları zaten var. Gerekirse aynı oturumda yeniden ölçülür (Ollama sürümü ve durum etkileri) |
   | v1 + I | Altyapı koruması. Başarıya etki beklenmez; davranış eşdeğerliği kontrolü |
   | v1 + I + C | Context v3 + B4 |
   | v1 + I + C + B | `block-v2` + B5 |
   | v1 + I + C + B + A | Prompt değişiklikleri: A1, A2, A3 |
   | Tam v2'den birini çıkarma | Her bileşenin ayrı katkısını tahmin etmek için (leave-one-out) |

2. **Tasarım ilkeleri:**
   - Eklemeli dizi ve birini çıkarma kombinasyonu.
   - Tam faktöriyel 2⁴ × 3 tekrar × 61 vaka maliyet nedeniyle önerilmez.
   - Birim vakadır; vaka kümesi bootstrap ve işaret çevirme testi uygulanır; tekrarlar
     ortalanır.
   - Çoklu karşılaştırma için Holm düzeltmesi yapılır.
   - Plan çalıştırmadan önce dondurulur (`schedule_sha256`).
3. **Bütçe tahmini:** 3B, 12 + 49 vaka × 3 tekrar × 5 yapılandırma ≈ 915 deneme. Deneme başına
   ~74 s ile yaklaşık 19 saat. Daha küçük bir ilk tur önerilir: yalnızca `validation-v1` ile
   12 × 3 × 5 = 180 deneme, yaklaşık 3,7 saat.
4. **7B:** yalnızca son yapılandırmada çalışır (36 deneme ≈ 4,4 saat). Bellek sınırı nedeniyle
   kullanıcı uygulamaları kapatılmalıdır.

### 8.3 Yeni bağımsız doğrulama yaklaşımı (`validation-v2`)

Gerçek genelleme ölçümü için yeni ve görülmemiş bir küme gerekir.

- **Seçim kuralı:** FAZ 8A'daki önceden kayıtlı kural (E1–E5, C1–C4, X1–X5, M1–M4) aynen
  kullanılır; A1, A1b ve A2 değişiklikleri baştan dahildir. Kural değişikliği gerekirse,
  sonuçlara bakılmadan önce kaydedilir.
- **Ayrıklık:** `validation-v1`'deki 4 proje (boltons, docstring_parser, parse, schema)
  hariç tutulur. Yeni zaman penceresi seçilir; düzeltme tarihi `validation-v1` donma
  tarihinden sonra olabilir. Sızıntı kontrolleri L1–L5 tekrarlanır.
- **Körleme:** küme **SHPA-v2 dondurulduktan sonra** seçilir ve dondurulur. Seçim betikle
  yapılır. Vakaların hata metinleri, bağlamları ve referans düzeltmeleri, v2'nin tasarımı
  sırasında incelenmez. Seçim kaydı yalnızca uygunluk kararlarını içerir.
- **Boyut:** 12 vaka ve 4 proje çok düşük güç verdi.
  - Hedef: en az 8 projeden 30–40 desteklenen vaka; proje sınırı 4–5.
  - Hem desteklenen hem desteklenmeyen vakalar alınır (güvenli reddetme ölçümü için).
  - Bu boyut, mevcut aday havuzunun verimine bağlıdır. FAZ 8A'da 75 adaydan 17 kabul edilmişti.
- **Değerlendirme:** SHPA-v1 ve SHPA-v2 aynı dondurulmuş planda, aynı modellerle ve tek bir
  kez çalıştırılır. Birincil ölçüt E2E RSR'dir (vaka birimi). `validation-v1`
  sonuçlarıyla birleştirilmez.

## 9. Bütünlük notları

- FAZ 8B arşivi, `60337ba` errata notu ve önceki arşivler değiştirilmedi. SHA256SUMS
  doğrulamaları ve testler bölüm 10'daki sonuçlardadır.
- **Errata E2:** `experiments/errata/validation-v1-1/ERRATA.md`. FAZ 8B raporundaki ve protokol
  D.3'teki bağlam ifadesi, bu analizdeki satır düzeyi ölçümle düzeltildi.
- **Elle kodlama:** analiz geçerliliği kodlaması tek değerlendiricilidir (bu analizi yapan
  ajan). Kodlar `rca_summary.py` içinde gerekçeleriyle sabitlenmiştir; bağımsız ikinci
  kodlama yapılmadı.

## 10. Test ve bütünlük doğrulama sonuçları (teslimat 9)

FAZ 8C-0 commit'inden önce çalıştırılan doğrulamalar:

- **Testler:** 1505 geçti, 3 atlandı (12 işaretli test seçilmedi). Yeni test:
  `test_root_cause_audit_is_checksummed_and_consistent_with_the_archive`.
- **Kapsam:** app %95,7, scripts %69,4. Uygulama kodu değişmedi.
- **Statik denetim:** ruff (lint ve format) ve mypy temiz.
- **Değişmeyen dizinler:** `app/`, `scripts/`, `docker/`, `benchmark/`, `experiments/archive/`,
  `experiments/configs/` ve `experiments/plans/` dizinlerinde değişiklik yok (`git diff`).
- **SHA256SUMS doğrulamaları:**
  - 15 arşivin tamamı, `validation-v1-1` dahil.
  - Seçim kaydı.
  - İki denetim dizini.
  - İki errata dizini.

  Validation-v1 manifest hash'i `db8e18eb…`.
- **Taramalar:** denetim çıktılarında ve artefakt arşivinde kişisel bilgi ve gizli anahtar
  taramasında bulgu yok.
