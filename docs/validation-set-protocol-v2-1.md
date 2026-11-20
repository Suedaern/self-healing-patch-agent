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
