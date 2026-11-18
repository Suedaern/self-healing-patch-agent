# FAZ 8A: Bağımsız doğrulama kümesi protokolü (`shpa-validation-v1`)

Bu belge iki aşamada yazıldı:

- **Bölüm A (seçim kuralı):** commit taraması ve vaka incelemesinden **önce** yazıldı ve ayrı
  bir commit ile sabitlendi.
- **Bölüm B (sonuçlar):** seçim tamamlandıktan sonra eklendi.

Seçim sırasında hiçbir model çalıştırılmaz; 3B ve 7B'nin önceki sonuçları seçimde kullanılmaz.

## A. Önceden kayıtlı seçim kuralı

### A.1 Amaç ve vaka tanımı

- **Amaç:** geliştirme kümesinden (49 sentetik vaka) bağımsız, gerçek açık kaynak Python
  projelerinden alınmış test başarısızlıklarıyla dondurulmuş sistemi değerlendirmek.
- **Vaka:** gerçek bir düzeltme commit'i ve onun ebeveyni.
  - **Hatalı sürüm:** ebeveyn commit'in kodu ile düzeltme commit'inin test dosyaları.
  - **Referans düzeltme:** düzeltme commit'inin test olmayan Python değişiklikleri.
  - Bu, BugsInPy ve Defects4J'nin yöntemidir.
- **CI logu:** yukarıdaki hatalı sürüm, dondurulmuş Docker çalıştırıcısında çalıştırılarak
  üretilir.
  - Upstream CI'da tam olarak bu durum çoğu zaman hiç çalışmamıştır.
  - Gerçek CI logları da genellikle süresi dolduğu için indirilemez.
  - Bu sınırlama her vakada `source_kind` alanıyla açıkça kaydedilir.

### A.2 Proje uygunluğu (yalnızca yapı; hatalara bakılmadan)

| # | Kural |
|---|---|
| E1 | Herkese açık GitHub deposu; izin verici OSI lisansı (MIT, BSD-2/3, Apache-2.0, ISC, PSF) |
| E2 | Python 3.13'te çalışma zamanı bağımlılığı yok (yalnızca standart kütüphane) |
| E3 | Paket depo kökünden içe aktarılabilir (düz yerleşim; `src/` yerleşimi uygun değil) |
| E4 | Testler pytest ile çalışır; test dosyaları `test_*.py` veya `*_test.py` |
| E5 | Geliştirme kümesinde veya prompt geliştirmede kullanılmamış |

**Aday proje listesi** (tarama öncesinde sabit, alfabetik): backoff, boltons,
charset_normalizer, construct, docstring_parser, dpath, emoji, fastjsonschema, funcy, h11,
mpmath, parse, pycodestyle, python-multipart, schema, sqlparse, tabulate, tomlkit, toolz,
uncertainties, voluptuous, vulture, w3lib, wcwidth.

Uygunluk her proje için `pyproject.toml`/`setup.*` ve dizin yapısından kontrol edilir ve
kaydedilir. Uygun olmayan proje gerekçesiyle dışlanır.

### A.3 Mekanik commit taraması (betik)

| # | Kural |
|---|---|
| C1 | Varsayılan dalın first-parent geçmişinde; committer tarihi 2024-10-01 veya sonrası |
| C2 | Commit mesajı hata düzeltme kalıbına uyar (`fix`, `bug`, `regression`, `crash`, `incorrect`, `wrong`, `error`) |
| C3 | Paket içinde en az bir test olmayan `.py` dosyasını değiştirir ve en az bir üst düzey `def test_…` fonksiyonunu ekler veya değiştirir |
| C4 | Test olmayan Python değişikliği en fazla 2 dosya ve en fazla 40 değişen satır |

- **Neden 2024-10-01:** Qwen2.5 2024-09-19'da yayımlandı. Bu sınır, modellerin düzeltmeyi
  eğitim verisinde görmüş olma olasılığını azaltır ama ortadan kaldırmaz.
- **Aday sınırı:** C1–C4'ü geçen commit'lerden proje başına **en erken 3 tanesi** (kronolojik)
  aday olur.

### A.4 Yürütme doğrulaması (dondurulmuş Docker çalıştırıcısı, ağ yok)

| # | Kural |
|---|---|
| X1 | **Snapshot:** ebeveyn commit'te paket dizini, test dizini ve test yapılandırması (`pyproject.toml`, `setup.cfg`, `pytest.ini`, `tox.ini`, `conftest.py`). Dokümantasyon, CI ve ajan talimat dosyaları alınmaz. Düzeltme commit'inin değiştirdiği test dosyaları ebeveyndekilerin yerine konur. |
| X2 | Hatalı sürüm `FAILED` olur; düzeltmenin eklediği veya değiştirdiği testlerden en az biri başarısızdır; başarısız testlerin hepsi bu hedef testlerdir |
| X3 | Referans düzeltme uygulanınca bütün testler geçer (`PASSED`) ve hiçbir test kaybolmaz |
| X4 | Dosya kuralları: en fazla 200 KB, UTF-8, LF |
| X5 | Hatalı ve düzeltilmiş sürümler ikinci kez çalıştırıldığında aynı sonuç alınır |

Pytest yapılandırması eksik bir eklenti gerektiriyorsa (örneğin `--cov`), yalnızca o seçenek
kaldırılır ve kaydedilir.

### A.5 Elle inceleme

| # | Kural |
|---|---|
| M1 | Değişiklik bir hata düzeltmesidir, yeni özellik değildir. Kanıt: bağlı issue, commit mesajı veya belgelenmiş davranış. |
| M2 | Test ağ, gizli anahtar veya harici servis gerektirmez |
| M3 | Düzeltme yalnızca var olan, test olmayan `.py` dosyalarını değiştirir |
| M4 | Lisans dosyası snapshot'ta bulunur ve E1'e uyar |

- **Sistem dışı vakalar:** M3'ü karşılamayan vakalar (yeni dosya veya Python dışı değişiklik
  gerektirenler) `supported: false` olarak ayrı sınıflandırılır. Birincil kümeye karışmazlar.
- **Dışlama gerekçesi:** her dışlama gerekçesiyle kaydedilir.

### A.6 Son seçim

- **Kabul:** X ve M kurallarını geçen bütün desteklenen adaylar kabul edilir.
- **Fazlası:** 15'ten fazla kabul varsa proje başına en fazla 2 vaka sınırıyla, seed `20261118`
  kullanılarak rastgele 15 vaka seçilir.
- **Azı:** hedefi tutturmak için kural gevşetilmez; daha az vaka kabul edilir.

### A.7 Veri sızıntısı kontrolleri

| # | Kontrol |
|---|---|
| L1 | Geliştirme vakalarının hiçbiri bu projelerden türetilmemiş (`source` alanları) |
| L2 | Kaynak metin benzerliği: her aday ile 49 geliştirme vakası arasında `near_duplicates` (eşik 0,85) ve en yüksek oran |
| L3 | Yama benzerliği: referans diff'leri arasındaki en yüksek difflib oranı |
| L4 | Hata yapısı: kategori ve kök neden ailesi örtüşmesi raporlanır |
| L5 | Hiçbir LLM çıktısı vaka üretiminde veya seçiminde kullanılmaz; seçim sırasında model çalıştırılmaz |

### A.8 Dondurma

- **Konum:** kabul edilen vakalar `benchmark/validation-v1/` altına mevcut şemayla yazılır
  (`source.type: open_source`, url, commit, lisans).
- **Manifest:** mevcut araçla üretilir; manifest SHA-256 değeri kaydedilir.
- **Benchmark v1:** `benchmark/v1/` değiştirilmez.
- **Değişiklik yasağı:** dondurmadan sonra vaka eklemek, çıkarmak veya değiştirmek için yeni
  bir sürüm (`validation-v2`) ve gerekçe gerekir.

### A.9 Sonradan yapılan protokol değişiklikleri (seçim sırasında, model çalıştırılmadan)

İki değişiklik de ilk 36 adayın yürütme doğrulamasından **sonra**, aşağıdaki yeni commit'ler
incelenmeden **önce** yazıldı. Hiçbir model sonucu kullanılmadı.

**A1: lisans dosyasının yeri (açıklama).**

- **Sorun:** A.4/X1, `LICENSE` dosyasını snapshot içeriği olarak saymıyordu; A.5/M4 ise lisans
  dosyasının snapshot'ta bulunmasını istiyordu. İlk uygulamada lisans `repo/` içine konunca
  boltons ve fastjsonschema adayları yalnızca lisans dosyasının CRLF satır sonları yüzünden X4'e
  takıldı.
- **Karar:** lisans dosyası bütün vakalarda bayt düzeyinde değiştirilmeden vaka dizinine
  (`UPSTREAM_LICENSE…`) konur, `repo/` içine konmaz. Ajanın gördüğü depo yalnızca kod, test ve
  test yapılandırmasıdır. X4 yalnızca `repo/` ve `reference/` dosyalarına uygulanır.
- **Etki:** fastjsonschema adayları yine X4'e takılır (200 KB üstü test verisi). boltons'un iki
  adayı X ve M kurallarını geçer.

**A1b: A1'in düzeltilmesi (A2 doğrulamasından sonra, son doğrulamadan önce).**

- **Sorun:** schema projesinin testleri depo kökündeki `LICENSE-MIT` dosyasını okuyor
  (`open("LICENSE-MIT")`). A1 lisansı `repo/` dışına aldığı için `test_complex` ve
  `test_validate_file` hatalı ve düzeltilmiş sürümde başarısız oldu. Bu yüzden A2 turundaki
  iki schema adayı (`27e268d`, `310a123`) yanlışlıkla elendi.
- **Karar:** lisans dosyası her vakada bayt düzeyinde vaka dizinine konur. X4'e uyuyorsa
  (UTF-8, LF, 200 KB altı) ayrıca `repo/` içine de konur; bu, upstream depoya daha sadıktır.
  CRLF lisans (boltons) yalnızca vaka dizininde kalır.
- **Etki:** schema'nın dört adayı yeniden doğrulanır; diğer projelerin X sonucu değişmez.

**Uygulama düzeltmesi:** pytest-cov seçeneklerinin kaldırılması (A.4) yalnızca `addopts`
satırlarına uygulanır. İlk uygulama schema'nın `tox.ini` dosyasındaki tox `commands` satırını
da değiştirmişti; pytest o satırı okumadığı için X sonucu etkilenmedi.

**A2: proje başına aday sınırı (kullanıcı kararı).**

- **Sorun:** önceden kayıtlı kuralla 8 desteklenen vaka çıktı; hedef 12–15'ti. Kalan projeler
  proje çapındaki nedenlerle elendi.
- **Karar:** en az bir vakası kabul edilen projelerde (boltons, docstring_parser, parse, schema)
  C1–C4'ü geçen kalan commit'ler kronolojik sırayla değerlendirilir. Proje 4 kabul edilen
  vakaya ulaşınca ya da commit'ler bitince durulur.
- **Değişmeyenler:** X ve M kuralları aynı kalır.
- **A.6'daki değişiklik:** proje başına sınır 2 yerine 4 olur. Toplam 15'i aşarsa seed
  `20261118` ile rastgele 15 vaka seçilir.
- **Bedeli:** küme 4 projeden oluşur; proje içi bağımlılık artar. FAZ 8B analizinde proje
  düzeyinde gösterim ve yorum bu yüzden gereklidir.

## B. Seçimin sonucu (FAZ 8A)

**Kayıt:** `experiments/validation-set/validation-v1/`. Karar tablosu (`decisions.csv`), uygunluk,
tarama, yürütme, kategori, sızıntı ve sınıflandırıcı çıktıları ile betikler bu dizinde ve
`SHA256SUMS` ile korunur. Kabul edilen vakalar `benchmark/validation-v1/` altındadır.

### B.1 Sayılar

| Adım | Sonuç |
|---|---|
| Aday projeler | 24 |
| Uygun projeler | 21. Dışlananlar: charset_normalizer (E3, `src/` yerleşimi), w3lib (E2, bağımlılık), backoff (2024-10-01'den sonra commit yok) |
| C1–C4'ü geçen commit | 211 (12 projede) |
| Aday | 75: ilk tur 36 (proje başına en erken 3) + A2 turu 39 |
| X kurallarını geçen | 34; dışlanan 41 |
| M1 incelenen | 17; hepsi hata düzeltmesi |
| **Kabul, desteklenen** | **12** (boltons 4, docstring_parser 4, schema 3, parse 1) |
| Kabul, desteklenmeyen (ayrı sınıf) | 5 (hata türü kapalı kategori kümesinin dışında) |
| Değerlendirilmeyen | 17 (proje 4 desteklenen vakaya ulaştığı için; A2) |

**X kurallarında dışlanma nedenleri (41 aday):**

| Neden | Aday |
|---|---|
| Kurulu olmayan test bağımlılığı (`typing_extensions`: parse; `whatever`: funcy) | 16 |
| X4 dosya kuralları (200 KB üstü veya UTF-8 olmayan test verisi; mpmath, wcwidth, tomlkit, fastjsonschema, sqlparse) | 15 |
| Ortama bağlı hedef dışı test hataları (tabulate textwrap, toolz sürüm meta verisi) | 5 |
| Hatalı sürüm başarısız olmuyor | 3 |
| Hatalı sürüm `COLLECTION_ERROR` (X2 `FAILED` ister) | 1 |
| Snapshot oluşturulamadı (git nesne yolu hatası) | 1 |

### B.2 Kabul edilen vakalar

| Vaka | Proje | Düzeltme | Tarih | Lisans | Kategori | Ref. satır | Test sayısı | Hatalı / düzeltilmiş süre (s) | Bağlam (token) |
|---|---|---|---|---|---|---|---|---|---|
| boltons-research-shared-subtrees | boltons | `1737473` | 2026-01-27 | BSD-3 | assertion | 18 | 426 | 4,5 / 5,5 | 5 991 |
| boltons-bytes2human-boundary | boltons | `766b554` | 2026-06-17 | BSD-3 | assertion | 4 | 433 | 5,1 / 5,1 | 1 869 |
| boltons-omd-eq-plain-mapping | boltons | `c463d16` | 2026-06-17 | BSD-3 | assertion | 6 | 435 | 4,7 / 5,2 | 3 170 |
| boltons-iset-negative-index | boltons | `d0a284f` | 2026-07-16 | BSD-3 | assertion (`DID NOT RAISE`) | 10 | 441 | 5,0 / 5,0 | 1 553 |
| docstring-google-multiline-param | docstring_parser | `fbe5336` | 2025-07-08 | MIT | assertion | 6 | 219 | 2,3 / 1,6 | 3 275 |
| docstring-google-union-returns | docstring_parser | `8347d8f` | 2026-06-30 | MIT | assertion | 6 | 254 | 2,2 / 2,2 | 3 384 |
| docstring-rest-trailing-block | docstring_parser | `f9be8e3` | 2026-10-27 | MIT | assertion | 27 | 278 | 2,2 / 2,2 | 2 021 |
| docstring-epydoc-field-header | docstring_parser | `40de0a3` | 2026-10-27 | MIT | assertion | 11 | 290 | **76,8** / 2,9 | 2 592 |
| parse-microsecond-precision | parse | `cd6bf20` | 2026-02-18 | MIT | assertion | 2 | 98 | 2,2 / 2,4 | 1 420 |
| schema-json-null-type | schema | `c3aea90` | 2025-02-24 | MIT | assertion | 4 | 117 | 2,0 / 2,2 | 5 005 |
| schema-json-subschema-title | schema | `3e06d37` | 2025-02-27 | MIT | assertion | 3 | 118 | 2,2 / 1,7 | 5 999 |
| schema-wrong-key-custom-error | schema | `310a123` | 2026-06-20 | MIT | assertion | 24 | 124 | 2,2 / 1,8 | 5 359 |

**Desteklenmeyen vakalar** (kümede tutulur, FAZ 8B birincil analizine girmez):

| Vaka | Düzeltme | Hata türü |
|---|---|---|
| boltons-barrellist-sort-multi | `f9c4f30` | IndexError |
| boltons-tbutils-truncated-tb | `8a2a93d` | IndexError |
| boltons-iset-slice-removals | `609cabe` | AssertionError + ValueError |
| docstring-google-title-first | `065b0b2` | AssertionError + ParseError |
| schema-tuple-key-message | `27e268d` | TypeError |

**Kategori kuralı:**

- Hedef testlerin hata türleri eşlenir. `AssertionError`, düz `assert` ve pytest `Failed: DID NOT
  RAISE` → `PYTEST_ASSERTION_FAILURE`.
- Kapalı kümedeki diğer türler kendi kategorisine eşlenir. Bunların dışındakiler ve karışık
  türler → `UNKNOWN`, desteklenmeyen.
- Bu kural geliştirme kümesindeki `uns-03-key-error` ile tutarlıdır.

**Kategori dağılımı:** desteklenen 12 vakanın hepsi `PYTEST_ASSERTION_FAILURE`. Gerçek
projelerde import, sözdizimi ve bağımlılık hataları bu seçim kuralıyla çıkmadı. Doğrulama
kümesi yalnızca mantık hatalarını temsil eder.

### B.3 Ortam ve kaynak bilgisi

- **Ortam:** her vaka Python 3.13 ve pytest 8.3.4 ile, dondurulmuş test imajında ağsız çalışır.
  Çalışma zamanı bağımlılığı yoktur.
- **Python sürümü:** upstream `requires-python` değeri boltons için `>=3.7`, docstring_parser
  için `>=3.8`; parse ve schema bu alanı tanımlamıyor.
- **Vaka başına kayıt:** her vakanın `provenance.json` dosyası depo adresini, düzeltme ve
  ebeveyn commit'ini, lisansı, Python bilgisini, kategori kanıtını, M1 kanıtını, test tarafı
  değişikliklerini ve dört çalıştırmanın sonucunu içerir.
- **CI logu:** upstream CI logu kullanılmadı. `ci.log`, dondurulmuş Docker çalıştırıcısında
  `scripts/build_benchmark.py` ile üretildi.

### B.4 Doğrulama ve tekrarlanabilirlik

- **Seçim betiği:** her aday hatalı ve düzeltilmiş sürümde ikişer kez çalıştırıldı. 17 vakanın
  hepsinde sonuçlar aynı çıktı (X5).
- **Resmi kontrol:** `scripts/validate_benchmark.py --root benchmark/validation-v1 --execute
  docker` → `17/17 cases valid`.
- **Benchmark v1:** hash'i ve doğrulaması değişmedi (`7b50d1f3…`).

### B.5 Veri sızıntısı (L1–L5)

| Kontrol | Sonuç |
|---|---|
| L1 kaynak | Geliştirme kümesinde açık kaynak veya türetilmiş vaka yok. Proje adları geliştirme vakalarında, prompt'larda ve ajan kodunda geçmiyor. |
| L2 kaynak benzerliği | En yüksek 0,074 (eşik 0,85) |
| L3 yama benzerliği | En yüksek 0,626: desteklenmeyen `boltons-barrellist-sort-multi`, `lists[0] = …` → `lists.append(…)`; kelime düzeyinde benzerlik, kopya değil. Desteklenenlerde en yüksek 0,40. |
| L4 hata yapısı | Aile ve `case_id` örtüşmesi yok. Kategori örtüşmesi tasarım gereği var (assertion). |
| L5 model | Seçim sırasında hiçbir model çalıştırılmadı; LLM çıktısı kullanılmadı |
| Eğitim verisi riski | Kabul edilen düzeltmeler 2025-02-24 ile 2026-10-27 arasında; hepsi Qwen2.5'in yayımından (2024-09-19) sonra. Modelin bu kodu başka yollarla görmüş olma ihtimali sıfır değildir. |

**Küme içi bağımlılık:** aynı projenin vakaları neredeyse aynı kaynak koda sahiptir. Bu,
`load_benchmark` uyarılarına yansır: 37 yakın-kopya çifti, hepsi proje içi. Vakalar bağımsız
hatalardır, ama aynı kod tabanındadır.

### B.6 Güvenlik ve lisans

- **Lisanslar:** BSD-3-Clause (boltons) ve MIT (diğerleri). Lisans dosyası bayt düzeyinde vaka
  dizinindedir (`UPSTREAM_*`). X4'e uyuyorsa ayrıca `repo/` içindedir.
- **Tarama:** gizli anahtar, kişisel yol ve kullanıcı bilgisi taraması temiz.
- **Ağ:** bütün testler `--network none` ile geçiyor. `test_socketutils` yalnızca yerel soket
  çiftleri kullanıyor.
- **Snapshot içeriği:** dokümantasyon, CI ve ajan talimat dosyaları (örneğin sqlparse'taki
  `AGENTS.md`) alınmadı.
- **Kurallar:** güvenlik kuralları değiştirilmedi. Yama doğrulayıcı, dosya politikası ve test
  dosyası yasağı aynıdır.

### B.7 Dondurulmuş sistemle uyum bulguları (seçimi etkilemedi)

- **Bağlam boyutu:** bağlam oluşturucu v2, doğrulama vakalarında ortalama yaklaşık 2 900 token
  seçiyor (geliştirme kümesinde 59). Token bütçesi üç vakada doluyor:
  - `schema-json-subschema-title` vakasında düzeltilmesi gereken `schema/__init__.py` bağlama
    girmiyor.
  - `boltons-research-shared-subtrees` vakasında da düzeltilmesi gereken `boltons/iterutils.py`
    bağlama girmiyor.
- **Sınıflandırıcı v1:** 17 vakanın 14'ünde etiketle uyuşuyor.
  - `boltons-iset-negative-index` (pytest `DID NOT RAISE`) için `UNKNOWN` veriyor. Sistem bu
    vakada büyük olasılıkla onarımı başlatmayacak.
  - Desteklenmeyen iki karışık vakada `PYTEST_ASSERTION_FAILURE` veriyor.
- **epydoc süresi:** `docstring-epydoc-field-header` vakasının hatalı sürüm test süresi
  77–84 s; test zaman aşımı 120 s. Yavaşlık hatanın kendisinden gelir.
  - Hatalı sürüm testleri her denemede çalıştığı için bu vaka FAZ 8B'de pahalıdır.
  - Zaman aşımı riski taşır.
- **Araç düzeltmeleri** (onarım hattına dokunmaz; benchmark v1 sonuçları aynıdır):
  - `near_duplicates`: 10 000 karakteri aşan kaynaklarda satır kümesi Dice benzerliği
    kullanılır. Karakter düzeyindeki karşılaştırma büyük snapshot'larda bitmiyordu.
  - `check_case`: parametreli hedef testler örnekleriyle (`test_x[...]`) eşleşir.

### B.8 Dondurma

| Öğe | SHA-256 |
|---|---|
| `benchmark/validation-v1/manifest.json` (benchmark kimliği) | `db8e18eb875989a2394550fd9a769640aaf29c0706bdb1df90b891a5d54c6610` |
| `experiments/configs/validation-v1.yaml` (dosya) | `3afcb2e9ebaa394e8689b932d3e5a34bb512206d20c29bd7d8c376b38754ecfa` |
| `config_sha256` (kanonik) | `a5ecd495c0d5bac7b87d6f9cdf5fe71102a6e5973eff5b17e6946c44d0c804e2` |
| `experiments/plans/validation-v1/plan.json` | `d5c9c18292cc45c60f6d02187ff7fd670dca8959f5c075db8d2d997d410c681d` |
| `experiments/plans/validation-v1/schedule.json` (dosya) | `e3eaf2d1542b19e1c799935701a06b1dfbe32876e20c1d7a21e95c2f9a92532e` |
| `schedule_sha256` (kanonik) | `5960398e7135738fd9abfc34253417f222f310e41e9840a85c0803b29cae9e74` |

**Değişiklik yasağı:** dondurmadan sonra vaka eklemek, çıkarmak veya değiştirmek için yeni bir
sürüm (`validation-v2`) ve gerekçe gerekir. Testler manifest hash'ini ve planı sabitler.

## C. FAZ 8B deney protokolü (dondurulmuş, çalıştırılmadı)

### C.1 Tasarım

- **Deneme sayısı:** 12 desteklenen vaka × 2 model (Qwen2.5 3B ve 7B, Q4_K_M) ×
  `retry_no_feedback` × 3 tekrar = **72 deneme**.
- **Değişmeyenler:** FAZ 7D-2 ile aynı.
  - Model ve digest'ler, prompt'lar (`analysis-v1`, `patch-v2`, `retry-neutral-v1`).
  - Bağlam oluşturucu v2, sınıflandırıcı v1, `block_replacement`.
  - Docker çalıştırıcısı (120 s), `num_ctx` 8192, çıktı 2048, T=0, seed 42/43/44.
  - Model izolasyonu ve bellek koruması (768 MiB, 4 × 15 s).
- **Sıra:** `model-blocks-v1` (3B, 7B, 7B, 3B, 3B, 7B; blok başına 12 vaka); `order_seed`
  20261118.
- **Desteklenmeyen vakalar:** 5 vaka çalıştırılmaz (FAZ 7D'deki gibi). İstenirse ayrı bir onayla
  sistem sınırı analizi için kullanılabilir.

### C.2 Ölçütler ve analiz (`model-analysis-v1`)

- **Birincil ölçüt:** E2E RSR. Vaka değeri, 3 tekrarın ortalamasıdır.
- **İkincil ölçütler:**
  - İlk denemede başarı ve Strict RSR.
  - Deneme süresi, onarım süresi ve LLM süresi.
  - Girdi ve çıktı token'ı, başarı başına süre ve token.
  - HTTP istekleri ve yeniden denemeler.
- **Yorum:** örneklem küçük (12 vaka, 4 proje) olduğu için sonuçlar **betimsel ve keşifsel**
  yorumlanır.
  - Eşleştirilmiş fark, vaka kümesi bootstrap %95 GA ve işaret çevirme testi raporlanır, ama
    doğrulayıcı hipotez testi olarak sunulmaz.
- **Her zaman raporlanacaklar:**
  - Proje düzeyindeki başarı tablosu; proje içi bağımlılık nedeniyle.
  - Geliştirme kümesiyle (7D-2) betimsel karşılaştırma.
  - B.7'deki üç sistem bulgusunun (bağlam bütçesi, sınıflandırıcı, epydoc süresi) sonuçlara
    etkisi.

### C.3 Tekrar sayısının gerekçesi

- **Neden 3:** 7D-2 ile karşılaştırılabilir olmak ve T=0'daki tekrar değişkenliğini ölçmek. 7D-2'de
  sonucu tekrarlar arasında değişen vaka sayısı 3B'de 9/49, 7B'de 2/49'du.
- **Neden 1 değil:** tek tekrar bu değişkenliği gizler.
- **Neden 5 değil:** belirsizliğin büyük kısmı vakalar arası farktan gelir (12 vaka). 5 tekrar
  süreyi yaklaşık 4,5 saate çıkarır ama güven aralığını az daraltır.

### C.4 Tahmini süre

**Varsayımlar:**

- Doğrulama vakalarında bağlam yaklaşık 2 900 token. Çağrı başına girdi, 7D-2'ye göre yaklaşık
  3 kat.
- 7D-2 ölçümleri: 7B prompt işleme yaklaşık 290 token/s, üretim 5,7 token/s; 3B sırasıyla
  yaklaşık 780 ve 51 token/s.
- boltons test paketi 5 s. epydoc vakasının hatalı sürüm testi yaklaşık 80 s; her denemede ve
  başarısız her yama denemesinde tekrar çalışır.

| Bileşen | Tahmin |
|---|---|
| 3B, 36 deneme × yaklaşık 45 s | yaklaşık 27 dk |
| 7B, 36 deneme × yaklaşık 175 s | yaklaşık 105 dk |
| epydoc ek test süresi (6 deneme × 80–320 s) | yaklaşık 10–30 dk |
| Model geçişleri, ısınma, bağlantı | yaklaşık 5 dk |
| **Toplam** | **yaklaşık 2,5 saat (aralık 2–3,5 saat)** |

7B'nin bir kısmı CPU'da çalışır (%41,7 GPU). Çalıştırma sırasında kullanılabilir belleğin 768
MiB eşiğinin üstünde kalması için tarayıcı ve gereksiz uygulamalar kapatılmalıdır (7D-2'deki
kesinti).
