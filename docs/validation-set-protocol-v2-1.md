# FAZ 8C-2B: Bağımsız doğrulama kümesi `shpa-validation` 2.1.0 (önceden kayıt)

Bu belge, `shpa-validation` 2.0.0'ın genişletilmesi için kuralları kaydeder.
- **Yazılma zamanı:** hiçbir aday yeniden doğrulanmadan önce yazıldı ve commit edildi.
- **Model yok:** hiçbir model sonucu yokken hazırlandı.
- **Seçimde LLM yok:** seçimde hiçbir LLM kullanılmaz.

Temel protokol `docs/validation-set-protocol-v2.md` (A.1–A.11, U0–U5) olduğu gibi geçerlidir.
Bu belge yalnızca aşağıdaki eklemeleri yapar.

## 1. Gerekçe ve ilişki

- **Açık:** 2.0.0, önceden kayıtlı alt sınırın altında kaldı (B.2): 24 desteklenen vaka ve 7 proje.
  Gereken 30 vaka ve 8 projeydi.
- **2.0.0 korunur:** 2.0.0 bayt düzeyinde korunur (`benchmark/validation-v2/`, manifest
  `175277cf…`).
- **2.1.0 ayrı dizindedir:** `benchmark/validation-v2-1/`. Seçim kaydı:
  `experiments/validation-set/validation-v2-1/`.
- **Değişmeyen kurallar:** E1–E5, C1–C4, X1–X6, M1–M4, kategori kuralı (A.6), aileler (A.8),
  sızıntı kontrolleri (A.9) ve U0–U5.
- **Değişmeyen girdiler:** 56 projelik aday listesi ve 2.0.0 taraması (`scan.json`) aynen
  kullanılır.

## 2. İzin verilen ortam düzeltmeleri

Hiçbir düzeltme şunları değiştirmez:
- hatalı kaynak kodunu;
- test dosyalarını ve test beklentilerini;
- referans düzeltmeyi.

Ek olarak:
- hiçbir test atlanmaz veya `xfail` yapılmaz;
- test kapsamı azaltılmaz;
- X4 dosya boyutu sınırı (200 000 bayt) değişmez.

**F1: `src` yerleşimi.**
- **Uygulandığı yer:** kütüphane kökü `src/` altında olan projeler.
- **Yöntem:** testleri çalıştıran pytest sürecine `pytest` ayarı `pythonpath = src` eklenir. Bu,
  yalnızca test konteynerindeki pytest sürecinin `sys.path`'ine `src` dizinini ekler.
- **Neden ortam değişkeni kullanılmıyor:** çalıştırıcının `PYTHONPATH` değeri sabittir ve vaka
  başına ayarlanamaz. Çalıştırıcıyı değiştirmek SHPA ortamını değiştirirdi.
- **Ayarın yeri:**
  - Ayar, pytest'in etkin yapılandırma dosyasına yazılır. Öncelik sırası pytest'inkidir:
    `pytest.ini`, `pyproject.toml` `[tool.pytest.ini_options]`, `tox.ini` `[pytest]`,
    `setup.cfg` `[tool:pytest]`.
  - Etkin yapılandırma yoksa yalnızca bu ayarı içeren bir `pytest.ini` oluşturulur.
  - Mevcut bir `pythonpath` ayarı varsa düzeltme uygulanmaz.
- **Kayıt:** ayar, A.4 düzeltmesi gibi hatalı ve düzeltilmiş sürümde aynıdır. Vaka dosyalarında
  kalır, böylece SHPA denemeleri aynı ortamda çalışır. `pytest_config_adjustments` alanına
  yazılır.
- **Kapsam:** yalnızca, 2.0.0'da hatalı sürümde paketin kendi modülü bulunamadığı için
  (`No module named '<paket>'`) X2 ile elenen adayların projeleri: cachetools,
  charset_normalizer, click, marshmallow, semver, validators, websockets.

**F2: eksik test eklentilerinin kurulması (2.1.0'da uygulanmaz).**
- **Neden uygulanamıyor:**
  - Test imajı (`self-healing-test-runner:py3.13`) dondurulmuş A/B/C yapılandırmalarında
    `docker_image` olarak sabittir.
  - Bağımlılık aşaması çevrimdışıdır; yalnızca imajda bulunanları denetler.
  - Bir eklentiyi kurmak yeni bir imaj, dolayısıyla yapılandırma değişikliği gerektirir.
    Bu aşamada A/B/C yapılandırmaları değiştirilmez.
- **Sonuç:** üçüncü taraf test bağımlılığı eksik olan adaylar elenmiş kalır. Örnekler:
  parameterized, simplejson, pygments, typeguard, tornado, trio, pytest-benchmark.

**F3: imajda olmayan eklentinin `addopts` seçeneklerinin kaldırılması.**
- **Koşul:** eklenti hiçbir test veya `conftest.py` dosyasında kullanılmıyor olmalıdır. Yani
  eklenti içe aktarılmıyor, fikstürleri veya işaretleri geçmiyor.
- **Neden bu koşul:** böylece test kapsamı, toplama davranışı ve beklenen hata semantiği
  değişmez.
- **Kapsam:** 2.0.0'da bu seçenekler nedeniyle pytest kullanım hatası veren adaylar.
- **Koşul sağlanmazsa:** seçenek kaldırılmaz ve aday elenmiş kalır.

## 3. Yeniden doğrulama

- **Hangi adaylar:** F1 veya F3 kapsamındaki projelerin adayları, 2.0.0'daki aday kuyruğuyla
  (kronolojik, tur başına 3, en fazla 4 tur) baştan doğrulanır.
- **Turlar:** A.3 tur kuralı ve U4 aynen uygulanır. Bir proje 5 kabul edilmiş vakaya ulaşınca
  yeni tur almaz.
- **Kurallar:** X1–X6 ve U5 aynıdır:
  - hatalı sürüm iki kez aynı hedeflerle başarısız olur;
  - düzeltilmiş sürümde hedefler iki kez **geçer**, atlanmaz;
  - testler kaybolmaz;
  - her çalıştırma 60 s'nin altındadır.
- **Toplanan test kontrolü:** düzeltilmiş sürümde toplanan test sayısı, hatalı sürümdekinden az
  olamaz.
- **Elle inceleme:** yeni kabul edilen adaylar 2.0.0'daki M1–M4 incelemesinden geçer.
- **Mevcut 35 vaka:**
  - Dosyaları 2.0.0'dakiyle bayt düzeyinde aynı kalır.
  - 2.1.0 içinde resmî araçla yeniden doğrulanır (`validate_benchmark.py --execute docker`).
  - Doğrulamayı geçemeyen vaka çıkarılır ve raporlanır.

## 4. Son seçim

- **Desteklenen vakalar:**
  - 2.0.0'ın 24 desteklenen vakası korunur.
  - Yeni projelerde proje başına en fazla 5 vaka alınır: kronolojik en erken 5 (U2).
  - Toplam 40'ı aşarsa yalnızca yeni vakalar arasından, proje sınırı korunarak, seed `20261119`
    ile 40'a tamamlanır.
- **Desteklenmeyen vakalar:**
  - 2.0.0'ın 11 vakası korunur.
  - Yeni projelerden proje başına en fazla 2 vaka eklenebilir; toplam en fazla 12.
  - Fazla aday varsa seçim seed `20261119` ile yapılır.
- **Alt sınırlar:** 30 desteklenen vaka ve 8 proje. Kurallar gevşetilmez.
- **Yeni projeler:** F1 ve F3 yetersiz kalırsa yeni projeler taranabilir. Bu durumda, yeni aday
  proje listesi ve tarama kuralı (2.0.0'daki E/C kuralları) tarama yapılmadan önce bu belgeye
  eklenerek commit edilir.
- **Kategoriler:** diğer kategorilerden doğal ve doğrulanabilir vakalar çıkarsa dahil edilir.
  Yapay çeşitlilik üretilmez. Sonuçlar yalnızca kapsanan hata kategorileri için yorumlanır.

## 4a. F1/F3 sonucu ve yeni proje taraması (ikinci önceden kayıt)

**F1/F3 yeniden doğrulamasının sonucu** (`validation.json`; ayrıntılar seçim kaydında):
- **cachetools:** 2 desteklenen, 5 desteklenmeyen aday kabul edildi (M incelemesi bekleniyor).
- **Diğer yedi projede kabul yok.** Hatalı sürüm, izin verilen düzeltmelerin dışındaki nedenlerle
  temiz çalışmadı:
  - testlerin, anlık görüntüye girmeyen `data/` veya `docs/` dizinlerine ihtiyacı var
    (charset_normalizer, click, semver);
  - eksik üçüncü taraf bağımlılık var (marshmallow: simplejson; validators: isteğe bağlı eth
    paketi);
  - testler 120 s zaman aşımına uğruyor (websockets);
  - F3 koşulu sağlanmıyor (python-statemachine: `tests/test_profiling.py` eklentiyi kullanıyor).
- **Sonuç:** 26 desteklenen vaka ve 8 proje. Alt sınıra ulaşılmadı. Bu yüzden 4. bölümdeki yeni
  proje taraması uygulanır.

**Yeni aday proje listesi:**
- Bu liste, bu bölümle birlikte hiçbir depo klonlanmadan önce commit edildi.
- Listede 56 projelik listede ya da önceki kümelerde bulunan proje yoktur.
- Proje uygunluğu (E1–E5), tarama (C1–C4), turlar, yürütme (X1–X6, U5) ve elle inceleme
  (M1–M4) 2.0.0'daki kurallarla mekanik olarak uygulanır.
- F1 ve F3 aynı koşullarla uygulanır.
- Klonlanamayan veya yapısal kuralı karşılamayan proje gerekçesiyle dışlanır. Listeye proje
  eklenmez.
- **Kriter:** Liste, saf Python olduğu ve çalışma zamanı bağımlılığı bulunmadığı bilinen, pytest
  ile test edilen, etkin görünen projelerden yazıldı. Hiçbir hata, commit veya sonuç
  incelenmedi. Uygunluğa betik karar verir.

| Proje | Depo |
|---|---|
| backrefs | github.com/facelessuser/backrefs |
| beartype | github.com/beartype/beartype |
| bracex | github.com/facelessuser/bracex |
| cbor2 | github.com/agronholm/cbor2 |
| configargparse | github.com/bw2/ConfigArgParse |
| crc | github.com/Nicoretti/crc |
| diff-match-patch | github.com/diff-match-patch-python/diff-match-patch |
| dnspython | github.com/rthalley/dnspython |
| exceptiongroup | github.com/agronholm/exceptiongroup |
| gitignore-parser | github.com/mherrmann/gitignore_parser |
| gpxpy | github.com/tkrajina/gpxpy |
| html2text | github.com/Alir3z4/html2text |
| identify | github.com/pre-commit/identify |
| ijson | github.com/ICRAR/ijson |
| installer | github.com/pypa/installer |
| itemadapter | github.com/scrapy/itemadapter |
| itsdangerous | github.com/pallets/itsdangerous |
| jmespath | github.com/jmespath/jmespath.py |
| jsonpickle | github.com/jsonpickle/jsonpickle |
| kdl-py | github.com/tabatkins/kdlpy |
| listparser | github.com/kurtmckee/listparser |
| m3u8 | github.com/globocom/m3u8 |
| markdown2 | github.com/trentm/python-markdown2 |
| marko | github.com/frostming/marko |
| markupsafe | github.com/pallets/markupsafe |
| mido | github.com/mido/mido |
| msgpack | github.com/msgpack/msgpack-python |
| oauthlib | github.com/oauthlib/oauthlib |
| objprint | github.com/gaogaotiantian/objprint |
| orderly-set | github.com/seperman/orderly-set |
| parsy | github.com/python-parsy/parsy |
| protego | github.com/scrapy/protego |
| pyjwt | github.com/jpadilla/pyjwt |
| pyproject-metadata | github.com/pypa/pyproject-metadata |
| pytest-mock | github.com/pytest-dev/pytest-mock |
| pytest-rerunfailures | github.com/pytest-dev/pytest-rerunfailures |
| python-jsonpath | github.com/jg-rp/python-jsonpath |
| python-minifier | github.com/dflook/python-minifier |
| simplejson | github.com/simplejson/simplejson |
| sqids | github.com/sqids/sqids-python |
| tatsu | github.com/neogeny/TatSu |
| tblib | github.com/ionelmc/python-tblib |
| termcolor | github.com/termcolor/termcolor |
| tomli | github.com/hukkin/tomli |
| tomli-w | github.com/hukkin/tomli-w |
| typing_extensions | github.com/python/typing_extensions |
| unidiff | github.com/matiasb/python-unidiff |
| uuid6 | github.com/oittaa/uuid6-python |
| w3lib | github.com/scrapy/w3lib |
| webvtt-py | github.com/glut23/webvtt-py |
| websocket-client | github.com/websocket-client/websocket-client |
| wrapt | github.com/GrahamDumpleton/wrapt |

## 5. Dondurma ve deney planı

- **Kimlik:** `shpa-validation` 2.1.0; yeni manifest, `provenance.json` dosyaları, seçim günlüğü
  ve `SHA256SUMS`.
- **Yapılandırmalar:**
  - Yeni dosyalar: `shpa-v2-{a,b,c}-r2.yaml`.
  - 2.0.0 yapılandırmalarından yalnızca `benchmark`, `name` ve `description` alanlarında
    ayrılırlar. Bileşenler, modeller, sıra seed'i ve korumalar aynıdır.
  - Eski yapılandırmalar ve eski plan (`experiments/plans/shpa-v2-ablation/`, `0120ae38…`)
    korunur.
- **Yeni plan:** `experiments/plans/shpa-v2-ablation-r2/`. Tasarım (`abc-latin-blocks-v1`, seed
  `20261120`) ve analiz (`ablation-analysis-v1`) aynıdır.

---

# B. Sonuçlar (seçim tamamlandıktan sonra yazıldı)

Tüm ara dosyalar `experiments/validation-set/validation-v2-1/` altındadır (`decisions.csv`,
`decisions.json`, betikler `scripts/*.txt`). Seçimde hiçbir model çağrısı yapılmadı.

## B.1 Yeni proje taraması

- **Uygunluk:** 52 projeden 4'ü dışlandı.
  - E1 (lisans tanınmadı veya yok): html2text, orderly-set, pytest-rerunfailures.
  - E2 (çalışma zamanı bağımlılığı): w3lib.
- **Adaylar:** 48 uygun projeden 31'inde C1–C4'ü karşılayan aday commit bulundu; turlar
  uygulandıktan sonra bu projelerden 172 aday yürütüldü.
- **Karar kaydının kapsamı:** 267 aday = 172 yeni proje adayı + 95 F1/F3 yeniden doğrulama
  adayı (cachetools, charset_normalizer, click, marshmallow, python-statemachine, semver,
  validators, websockets).
- **Karar dağılımı (267 aday):**

  | Durum | Sayı |
  |---|---|
  | X kurallarıyla elendi | 219 |
  | M incelemesinde elendi | 6 |
  | Desteklenen, seçildi | 16 |
  | Desteklenen, seed ile seçilmedi | 3 |
  | Desteklenmeyen, seçildi | 1 |
  | Desteklenmeyen, seed ile seçilmedi | 22 |

- **En sık X reddi nedenleri:**
  - hatalı sürümde toplama hatası (51);
  - hedef dışı testler hatalı sürümde de başarısız (47);
  - altyapı hatası (38): eksik bağımlılık, zaman aşımı;
  - X4: 200 000 baytı aşan test verisi (ör. pickle örnekleri, CommonMark spesifikasyonu);
  - hatalı sürümde hedef test zaten geçiyor (11).
- **M incelemesi retleri:**
  - cachetools-e963102 (M1): yeni bağ sırası tanımı;
  - pyproject-metadata-5f49b28 ve -68a22f8 (M1): yeni standart desteği;
  - pyproject-metadata-a8656f1 (M1): mesaj yeniden yazımı;
  - wrapt-35d8d1b (M1): API değişikliği;
  - webvtt-py-bb825b2 (M2): hedef test duvar saati süresi ölçüyor (`perf_counter`).
- **Seed ile seçilmeyen desteklenen adaylar:** mido-d261ee4, pyproject-metadata-dbbb823,
  wrapt-db45a2e (seed `20261119`).

## B.2 U7: kategori kuralının uygulanması

- **Kural (A.6'nın uygulanışı):** assertion dışı kategorideki doğrulanmış desteklenen vakalar
  seed çekilişinden önce her zaman alınır; kalan yerler seed ile doldurulur.
- **Kayıt:** ilk seçim çalıştırması bu adımı atlamıştı
  (`selection_run1_without_category_rule.json`). Hata fark edilince kural uygulanarak ikinci
  çalıştırma yapıldı (`selection.json`). İki çalıştırma da kayıtlıdır.
- **Etkisi:** `itemadapter-4983811` (`ATTRIBUTE_ERROR`) önceden alındı.

## B.3 Uzun yol sorunu

- **Sorun:** beartype ve tomli depoları Windows'ta "Filename too long" hatasıyla
  klonlanamadı / anlık görüntüsü alınamadı.
- **Düzeltme:** `core.longpaths true` ve kısa bir hazırlık dizini kullanıldı; adaylar baştan
  yürütüldü (`validation_new_projects.json`; önceki sonuç
  `validation_new_projects_before_longpaths.json`).
- **Etkisi:** yeniden yürütülen üç adayın üçü de X4 ile elendi. Seçim değişmedi.

## B.4 Son küme

- **Kimlik:** `shpa-validation` 2.1.0, manifest SHA-256
  `80ae73ac402c35254fae7fe1b80d8abe7aae704034081b84744cc2ece6d7ecc8`.
- **Vakalar:** 52 vaka.
  - 40 desteklenen vaka, 16 projeden. Alt sınırlar (30 vaka, 8 proje) karşılandı.
  - 12 desteklenmeyen vaka: 2.0.0'ın 11 vakası ve mido-parse-data-empty-sysex-str.
- **Proje başına desteklenen vakalar:**

  | Proje | Vaka | Proje | Vaka |
  |---|---|---|---|
  | mistune | 5 | msgpack | 3 |
  | tinydb | 5 | pyjwt | 3 |
  | xmltodict | 5 | itemadapter | 2 |
  | multipart | 4 | pyproject-metadata | 2 |
  | pathspec | 3 | webvtt-py | 2 |
  | pyasn1 | 1 | bracex | 1 |
  | tabulate | 1 | cachetools | 1 |
  | simplejson | 1 | wrapt | 1 |

- **Ortam düzeltmeleri:** F1 (`pythonpath = src`) seçilen iki vakada uygulandı:
  cachetools-merge-branch-gaoflow-fix-tlru (yeni `pytest.ini`) ve
  wrapt-honor-the-declared-pathlike-interface (mevcut `pytest.ini`'ye ayar). F3 hiçbir seçilen
  vakada gerekmedi. tinydb vakalarındaki `addopts` düzeltmesi 2.0.0'dan (A.4) gelir.
- **2.0.0 vakaları:** 35 vaka 2.0.0'dakiyle bayt düzeyinde aynıdır (1383 dosya). 2.0.0 dizini
  ve manifesti değişmedi.
- **Resmî doğrulama:** `validate_benchmark.py --execute docker`: 52/52 vaka geçerli.
  - 63 "yakın kopya kaynak" uyarısı vardır. Hepsi aynı projenin aynı dosyasının farklı
    commit'lerdeki sürümleridir (2.0.0'daki gibi). Aileler farklıdır; hata değildir.

## B.5 Hata kategorileri

- **2.0.0'ın 24 özgün desteklenen vakasının tamamı `PYTEST_ASSERTION_FAILURE`'dır.**
- **2.1.0:** 39 `PYTEST_ASSERTION_FAILURE`, 1 `ATTRIBUTE_ERROR`, 12 `UNKNOWN` (desteklenmeyen).
- **Yapay çeşitlilik yok:** başka kategoride doğal ve doğrulanabilir aday bulunmadı.
- **Yorum sınırı:** sonuçlar yalnızca kapsanan kategoriler, yani ağırlıklı olarak assertion
  hataları için yorumlanır. Tek `ATTRIBUTE_ERROR` vakası ayrı bir kategori sonucu olarak
  yorumlanmaz.

## B.6 Sızıntı kontrolleri (A.9)

Kayıt: `leakage.json`, `leakage_exact.json`.

| Kontrol | Sonuç |
|---|---|
| L1 kaynak | 2.1.0 projeleri eski vakalarla ortak değil. İstemlerde ve ajan kodunda proje adı yok. "pyproject" 17 eski vakada yalnızca `pyproject.toml` dosya adı olarak geçiyor; `pyproject-metadata` adı hiçbir yerde yok. |
| L2 kaynak benzerliği | En yüksek kesin oran 0,148 (eşik 0,85) |
| L3 yama benzerliği | En yüksek kesin oran 0,167 (eşik 0,85) |
| L4 hata yapısı | Ortak aile yok, ortak vaka kimliği yok |
| L5 LLM yok | Tarama, doğrulama ve oluşturma betiklerinde model çağrısı yok |
| L6 donmuş bileşenler | `git diff 7113650 -- app ':!app/benchmark'` boş |

**Hesaplama notu (L2/L3):**
- 2.0.0'da kesin difflib oranı yalnızca hızlı ön oran 0,3'ün üstündeyse hesaplanıyordu. 2.1.0'da
  bu yöntem 4 saat 45 dakikada bitmedi ve durduruldu.
- Yeni yöntem: `real_quick_ratio() >= quick_ratio() >= ratio()` olduğundan, üst sınırı 0,85'in
  altındaki çift eşiğe ulaşamaz. Ön eleme karar eşiğine çekildi; eşik kararı tüm kesin oranların
  hesaplanmasıyla aynıdır.
- Ek olarak üst sınırı 0,84 veya üzeri olan 748 çiftin tamamı için kesin oran hesaplandı
  (`leakage_exact.json`). Tablodaki değerler bu kesin oranlardır.
