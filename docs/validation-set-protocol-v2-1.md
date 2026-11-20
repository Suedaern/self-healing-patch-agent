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
