# FAZ 8C-2A: Bağımsız doğrulama kümesi protokolü (`shpa-validation-v2`)

**Bölüm A (seçim kuralı):**
- Aday proje listesi dahil, commit taraması ve vaka incelemesinden **önce** yazıldı ve ayrı bir
  commit ile sabitlendi.
- Seçim sırasında yapılan her değişiklik A.11'e, gerekçesi ve zamanıyla eklenir.

**Bölüm B (sonuç):** seçim tamamlandıktan sonra eklenir.

**Model kullanımı:**
- Seçim sırasında hiçbir model çalıştırılmaz.
- Önceki prompt'lar, model çıktıları ve deney sonuçları seçim ölçütü olarak kullanılmaz.

## A. Önceden kayıtlı seçim kuralı

### A.1 Amaç, vaka tanımı ve önceki kümelerle ilişki

- **Amaç:** SHPA-v2-A/B/C ablation deneyi için, sistem geliştirilirken hiç görülmemiş gerçek
  açık kaynak Python hatalarından oluşan bağımsız bir küme kurmak.
- **Vaka:** FAZ 8A ile aynı tanım (BugsInPy/Defects4J yöntemi):
  - **Hatalı sürüm:** düzeltme commit'inin ebeveynindeki kod ile düzeltme commit'inin test
    dosyaları.
  - **Referans düzeltme:** düzeltme commit'inin test olmayan Python değişiklikleri.
  - **CI logu:** hatalı sürüm dondurulmuş Docker çalıştırıcısında çalıştırılarak üretilir
    (`ci_log: generated`).
- **Önceki kümeler:**
  - `benchmark/validation-v1` (FAZ 8B) FAZ 8C-0/1B/1C'de incelendi; bundan sonra
    **geliştirme verisidir**.
  - Projeleri (boltons, docstring_parser, parse, schema) bu kümeden dışlanır.
  - `benchmark/v1` ve `benchmark/validation-v1` değiştirilmez.
- **Dondurulmuş sistem:** SHPA-v2 bileşenleri commit `7113650` hâlindedir.
  - Bu sürecin sonuna kadar `app/` altında yalnızca benchmark aracı (`app/benchmark/`)
    değiştirilebilir.
  - Ajan, servis, prompt, bağlam, patch, LLM, altyapı ve API kodu değişmez. Ağaç özetleri
    (`7113650`):

    | Dizin/dosya | git ağaç/blob özeti |
    |---|---|
    | `app/agents` | `f68fa57aa6a93b65e5ec8cd2f7acef6e5a786386` |
    | `app/api` | `7e65d2b114e6782d8f831cc63d83ac2a2a5ab142` |
    | `app/core` | `33336cfc28da36da2f92fcfc3f71d4b11d831ae4` |
    | `app/domain` | `4acb76ff1a1e630fa5f4fab03d1a1afc0333507e` |
    | `app/experiments` | `7ecbc6fd0d2322c920fe821880b28dac4945528a` |
    | `app/infrastructure` | `d7e59d26e31ba2c518e714080df39fbea341ed1c` |
    | `app/llm` | `fd6d5c52eb4ee847850833eedc465ece9f1bf176` |
    | `app/services` | `1470181561f66e326531aa5f1fba643aef6a3416` |
    | `app/workers` | `0da4532fd7541b2d4a995a9a9410795f58b4ee34` |
    | `app/main.py` | `0a65d239afd11303e14af2ff7ad973aa390e1a77` |

### A.2 Proje uygunluğu (yalnızca yapı; hatalara bakılmadan)

| # | Kural |
|---|---|
| E1 | Herkese açık GitHub deposu; izin verici OSI lisansı: MIT, BSD-2/3-Clause, Apache-2.0, ISC, PSF. Lisans dosyası depo kökündedir |
| E2 | Çalışma zamanı bağımlılığı yoktur ya da yalnızca test imajında kurulu paketlerdir. İmajda yalnızca `pytest`, `pluggy`, `iniconfig` ve `packaging` vardır; imaj değiştirilmez. Test bağımlılıkları yürütmede denetlenir (X2) |
| E3 | Testler pytest ile toplanır. Test dosyaları `test_*.py` veya `*_test.py`; testler üst düzey fonksiyon veya bir test sınıfının metodudur (`unittest.TestCase` dahil) |
| E4 | Geliştirme kümesinde, FAZ 8B kümesinde, prompt'larda veya ajan kodunda kullanılmamış |
| E5 | Varsayılan dalda 2024-10-01 veya sonrasında commit vardır |

- **E2 ve imaj:** test imajı deney ortamının parçasıdır (`self-healing-test-runner:py3.13`).
  İmaj genişletilseydi SHPA'nın değerlendirme ortamı değişirdi. Bu yüzden genişletilmez.
- **İçe aktarma ve `src/` yerleşimi:** düz ve `src/` yerleşimi ayrı bir yapı kuralıyla
  dışlanmaz. Paketin depo kökünden pytest ile içe aktarılamaması yürütmede `COLLECTION_ERROR`
  olarak görünür ve aday X2'de elenir. FAZ 8A'daki E3'ün yerine budur.

**Aday proje listesi:**
- Taramadan önce sabittir, alfabetik sıradadır, depo adresleriyle verilir.
- Bir depo klonlanamazsa ya da yapısal kural karşılanmazsa proje gerekçesiyle dışlanır;
  listeye proje eklenmez.

| Proje | Depo |
|---|---|
| anytree | github.com/c0fec0de/anytree |
| asteval | github.com/lmfit/asteval |
| bottle | github.com/bottlepy/bottle |
| cachetools | github.com/tkem/cachetools |
| charset_normalizer | github.com/jawah/charset_normalizer |
| click | github.com/pallets/click |
| construct | github.com/construct/construct |
| dpath | github.com/dpath-maintainers/dpath-python |
| elementpath | github.com/sissaschool/elementpath |
| emoji | github.com/carpedm20/emoji |
| fastjsonschema | github.com/horejsek/python-fastjsonschema |
| h11 | github.com/python-hyper/h11 |
| idna | github.com/kjd/idna |
| isodate | github.com/gweis/isodate |
| json5 | github.com/dpranke/pyjson5 |
| jsonpointer | github.com/stefankoegl/python-json-pointer |
| lark | github.com/lark-parser/lark |
| markdown | github.com/Python-Markdown/markdown |
| marshmallow | github.com/marshmallow-code/marshmallow |
| mistletoe | github.com/miyuchina/mistletoe |
| mistune | github.com/lepture/mistune |
| more-itertools | github.com/more-itertools/more-itertools |
| mpmath | github.com/mpmath/mpmath |
| multipart | github.com/defnull/multipart |
| netaddr | github.com/netaddr/netaddr |
| parso | github.com/davidhalter/parso |
| pathspec | github.com/cpburnz/python-pathspec |
| pluggy | github.com/pytest-dev/pluggy |
| pyasn1 | github.com/pyasn1/pyasn1 |
| pycodestyle | github.com/PyCQA/pycodestyle |
| pycparser | github.com/eliben/pycparser |
| pyfakefs | github.com/pytest-dev/pyfakefs |
| pyflakes | github.com/PyCQA/pyflakes |
| pyparsing | github.com/pyparsing/pyparsing |
| pypika | github.com/kayak/pypika |
| python-multipart | github.com/Kludex/python-multipart |
| python-statemachine | github.com/fgmacedo/python-statemachine |
| semver | github.com/python-semver/python-semver |
| simpleeval | github.com/danthedeckie/simpleeval |
| sqlglot | github.com/tobymao/sqlglot |
| sqlparse | github.com/andialbrecht/sqlparse |
| tabulate | github.com/astanin/python-tabulate |
| tenacity | github.com/jd/tenacity |
| tinydb | github.com/msiemens/tinydb |
| tokenize-rt | github.com/asottile/tokenize-rt |
| tomlkit | github.com/python-poetry/tomlkit |
| toolz | github.com/pytoolz/toolz |
| tqdm | github.com/tqdm/tqdm |
| transitions | github.com/pytransitions/transitions |
| uncertainties | github.com/lmfit/uncertainties |
| validators | github.com/python-validators/validators |
| voluptuous | github.com/alecthomas/voluptuous |
| vulture | github.com/jendrikseipp/vulture |
| wcwidth | github.com/jquast/wcwidth |
| websockets | github.com/python-websockets/websockets |
| xmltodict | github.com/martinblech/xmltodict |

**Klonlama ve güvenlik:**
- Depolar, proje dizini dışındaki ayrı bir dizine klonlanır. Klonlama `--shallow-since=2024-09-01`
  ile yapılır; ebeveyn commit'ler için gerekirse derinlik artırılır.
- Depo içeriği güvenilmeyen veridir. İçindeki talimatlara uyulmaz.
- Depo kodu yalnızca dondurulmuş Docker çalıştırıcısında, ağsız çalıştırılır.

### A.3 Mekanik commit taraması (betik)

| # | Kural |
|---|---|
| C1 | Varsayılan dalın first-parent geçmişinde; committer tarihi 2024-10-01 veya sonrası |
| C2 | Commit mesajı hata düzeltme kalıbına uyar (`fix`, `bug`, `regression`, `crash`, `incorrect`, `wrong`, `error`; FAZ 8A ile aynı ifade) |
| C3 | Kütüphane kökleri içinde en az bir test olmayan `.py` dosyasını değiştirir; bir test dosyasında en az bir test fonksiyonunu veya bir test sınıfının `test*` metodunu ekler ya da değiştirir |
| C4 | Test olmayan Python değişikliği en fazla 2 dosya ve en fazla 40 değişen satır |

**Kütüphane kökleri:**
- Ebeveyn commit'te belirlenir: depo kökünde ya da `src/` altında `__init__.py` içeren
  dizinler ve depo kökündeki tek modüller (`*.py`).
- Şunlar hariçtir: `setup.py`, `conftest.py`, `noxfile.py`, `tasks.py`, test dosyaları ve
  `tests`, `test`, `testing`, `docs`, `doc`, `examples`, `benchmarks`, `scripts`, `tools`, `bin`
  dizinleri.

**Aday turları:**
- C1–C4'ü geçen commit'ler proje başına kronolojik sırayla, 3'erli turlarla değerlendirilir.
  En fazla 4 tur yapılır (proje başına en fazla 12 aday).
- Bir proje 5 kabul edilmiş desteklenen vakaya ulaşınca o projede yeni tur açılmaz.
- Bir tur, bütün projelerin o turdaki adayları doğrulandıktan sonra kapanır.

### A.4 Yürütme doğrulaması (dondurulmuş Docker çalıştırıcısı, ağ yok)

| # | Kural |
|---|---|
| X1 | **Snapshot:** ebeveyn commit'te kütüphane kökleri, test dizinleri (`tests`, `test`, `testing`), kökteki test dosyaları ve test yapılandırması (`pyproject.toml`, `setup.cfg`, `pytest.ini`, `tox.ini`, kök `conftest.py`). Dokümantasyon, CI ve ajan talimat dosyaları alınmaz. Düzeltme commit'inin değiştirdiği test dosyaları ebeveyndekilerin yerine konur. Lisans dosyası FAZ 8A A1b kuralıyla konur |
| X2 | Hatalı sürüm `FAILED` olur; düzeltmenin eklediği veya değiştirdiği testlerden en az biri başarısızdır; başarısız testlerin hepsi bu hedef testlerdir |
| X3 | Referans düzeltme uygulanınca bütün testler geçer (`PASSED`) ve hiçbir test kaybolmaz |
| X4 | Dosya kuralları (`repo/` ve `reference/`): en fazla 200 KB, UTF-8, LF |
| X5 | Hatalı ve düzeltilmiş sürümler ikinci kez çalıştırıldığında aynı sonuç alınır |
| X6 | **(yeni)** Dört çalıştırmanın her birinde test süresi 60 saniyenin altındadır. Deney zaman aşımı 120 saniyedir; FAZ 8B'deki 80 saniyelik vaka bu sınırı zorlamıştı |

**Pytest yapılandırması:** eksik bir eklenti gerektiriyorsa, yalnızca `addopts` satırındaki şu
seçenekler kaldırılır ve kaydedilir:
- `--cov…` (pytest-cov);
- `-n <N>`, `--numprocesses` ve `--dist` (pytest-xdist);
- `--timeout…` (pytest-timeout).

Başka değişiklik yapılmaz.

### A.5 Elle inceleme

| # | Kural |
|---|---|
| M1 | Değişiklik bir hata düzeltmesidir, yeni özellik değildir. Kanıt: commit mesajı, bağlı issue/PR başlığı veya belgelenmiş davranış (kayda alıntılanır) |
| M2 | Test ağ, gizli anahtar, harici servis veya duvar saati zamanına bağlı davranış gerektirmez |
| M3 | Düzeltme yalnızca var olan, test olmayan `.py` dosyalarını değiştirir |
| M4 | Lisans dosyası snapshot'ta bulunur ve E1'e uyar |

- **M3'ü karşılamayan aday:** yeni dosya ya da Python dışı değişiklik gerektiren aday dışlanır.
  Mevcut şemada referans düzeltme yeni dosya oluşturamaz.
- **Kayıt:** her dışlama gerekçesiyle kaydedilir.

### A.6 Kategori kuralı (FAZ 8A ile aynı)

- **Eşleme:** hedef testlerin hata türleri kategoriye eşlenir:

  | Hata türü | Kategori |
  |---|---|
  | `AssertionError`, düz `assert`, pytest `Failed: DID NOT RAISE` | `PYTEST_ASSERTION_FAILURE` |
  | `AttributeError` | `ATTRIBUTE_ERROR` |
  | `NameError`, `UnboundLocalError` | `NAME_ERROR` |
  | `ImportError` | `IMPORT_ERROR` |
  | `ModuleNotFoundError` | `MODULE_NOT_FOUND` |
  | `SyntaxError` ailesi | `SYNTAX_ERROR` |

- **Desteklenmeyen:** bunların dışındaki türler (`TypeError`, `ValueError`, `KeyError`,
  `IndexError`…) ve karışık türler `UNKNOWN` olur ve **desteklenmeyen** sayılır.
- **Desteklenen:** kategori kapalı kümedeyse ve aday X ile M kurallarını geçtiyse desteklenir.
- **Çeşitlilik:** kategorileri doldurmak için yapay vaka üretilmez veya kural gevşetilmez.
  Eksik kategoriler raporlanır.

### A.7 Son seçim

- **Desteklenen vakalar:**
  - Proje başına en fazla 5 (A.3 turları bunu sağlar).
  - Toplam 40'ı aşarsa, proje sınırı korunarak seed `20261119` ile rastgele 40 vaka seçilir.
- **Desteklenmeyen vakalar:**
  - Proje başına en fazla 2.
  - Toplam 12'yi aşarsa seed `20261119` ile rastgele 12 seçilir. Hedef en az 8'dir.
- **Alt sınırlar:** 30 desteklenen vaka ve 8 farklı proje.
  - Karşılanmazsa kural gevşetilmez; eksik raporlanır.
  - Herhangi bir protokol değişikliği yalnızca model çalıştırılmadan, gerekçesiyle A.11'e
    yazılarak yapılabilir.
- **Hedef dışı:** 40 hedefi için proje listesine sonradan proje eklenmez.

### A.8 Yakın kopyalar ve hata aileleri

Aynı projede referans düzeltmeleri aynı fonksiyonu değiştiren ya da referans diff'leri arasında
difflib oranı 0,6 veya üzeri olan vaka çiftleri aynı **hata ailesi** olarak işaretlenir
(`family`).
- İşaretlenen vakalar kümeden çıkarılmaz.
- Analizde proje kümeleri ve aileler dikkate alınır.

### A.9 Veri sızıntısı kontrolleri

| # | Kontrol |
|---|---|
| L1 | Hiçbir vaka geliştirme kümesinin (49) ya da `validation-v1`'in (17) projelerinden türetilmemiş |
| L2 | Kaynak metin benzerliği: her vaka ile 66 önceki vaka arasında `near_duplicates` (eşik 0,85) ve en yüksek oran |
| L3 | Yama benzerliği: referans diff'leri ile önceki vakaların diff'leri arasındaki en yüksek difflib oranı |
| L4 | Hata yapısı: kategori ve aile örtüşmesi raporlanır |
| L5 | Seçimde hiçbir LLM çıktısı kullanılmaz; seçim sırasında model çalıştırılmaz |
| L6 | SHPA-v2 bileşenleri A.1'deki ağaç özetleriyle aynı kalır (`git diff 7113650 -- app ':!app/benchmark'` boş) |
| L7 | Seçim kaydı (`experiments/validation-set/validation-v2/`) ile deney planı ayrı dizinlerdedir; hiçbir model sonucu yokken ikisi de dondurulur |

### A.10 Dondurma

- **Konum:** kabul edilen vakalar `benchmark/validation-v2/` altına mevcut şemayla yazılır.
- **Vaka kaydı:** her vakanın `provenance.json` dosyası şunları içerir:
  - depo adresi, düzeltme ve ebeveyn commit'i, lisans, Python bilgisi;
  - kategori kanıtı, M1 kanıtı, test tarafı değişiklikleri;
  - dört çalıştırmanın sonucu ve süreleri.
- **Manifest:** mevcut araçla üretilir; manifest ve benchmark SHA-256 değerleri kaydedilir.
- **Değişiklik yasağı:** dondurmadan sonra vaka eklemek, çıkarmak veya değiştirmek için yeni bir
  sürüm ve gerekçe gerekir.

### A.11 Seçim sırasında yapılan protokol değişiklikleri

Aşağıdakilerin hepsi seçim sırasında, hiçbir model çalıştırılmadan ve hiçbir model sonucu
yokken yapıldı. Kurallar (E, C, X, M, kategori) değişmedi.
- U0, U1 ve U3 betik uygulamalarının düzeltilmesidir.
- U2 ve U4 protokoldeki iki belirsiz ifadenin nasıl uygulandığını açıklar.

**U0: bağımlılık ayrıştırma hatası (tarama sırasında).**
- **Sorun:** `setup.py` içindeki `install_requires` dizisi, işaretleyici içinde iç tırnak
  bulunan bir girdide yanlış ayrıştırıldı:
  `typing_extensions>=4.5.0; python_version<'3.10'`.
- **Sonuç:** pypika yanlışlıkla E2 ile dışlandı.
- **Düzeltme:** ayrıştırma AST ile yapıldı ve tarama yinelendi. Bu bağımlılık Python 3.13'te
  gerekmediği için pypika uygun oldu.

**U1: A.4 pytest yapılandırma düzeltmesinin eksik uygulanması (ilk yürütme turundan sonra).**
- **Sorun:** önceden kayıtlı kural (`addopts` içindeki pytest-cov, xdist ve timeout
  seçeneklerinin kaldırılması) ilk betikte üç durumda yanlış uygulandı:
  - çok satırlı `addopts`;
  - değeri boşlukla ayrılmış seçenekler (`--cov-report term`);
  - TOML dizileri.
- **Sonuç:** 71 aday, aday kaynaklı olmayan bir `pytest_usage_error` ile elendi; ilk
  uygulama bir TOML dosyasını bozdu.
- **Düzeltme:** uygulama düzeltildi (`addopts.py`; TOML yeniden ayrıştırılarak denetlenir).
  Bu 71 aday yeniden doğrulandı.
- **Kapsam dışı kalanlar:** listede olmayan eklentiler (ör. pytest-benchmark) kaldırılmadı.

**U2: proje başına 5 sınırının uygulanması (son seçimden önce).**
- **Sorun:** A.7'de "turlar sınırı sağlar" yazıyordu. Oysa bir tur, sınıra yaklaşan bir projeye
  aynı turda 3 aday ekleyebiliyor; pathspec'te 6 kabul edilen vaka oluştu.
- **Karar:** sınır, kronolojik olarak en erken 5 vakayla uygulanır. A.3'ün kronolojik turlarıyla
  tutarlıdır ve rastgelelik gerektirmez.

**U3: kategori için hata türünün okunması (son seçimden önce).**
- **Sorun:** çalıştırıcı bazı başarısız testlerde `exception_type` alanını boş bıraktı. İlk
  betik bunu bilinmeyen tür (`UNKNOWN`) saydı. Örnek: tabulate `d54e6eb`, mesaj
  `AssertionError`.
- **Karar:** tür boşsa, mesajın başındaki istisna adı (FAZ 8A'daki `--tb=line` yöntemiyle aynı
  bilgi) kullanılır.
- **Etki:** tabulate `d54e6eb` desteklenen (`PYTEST_ASSERTION_FAILURE`) oldu.

**U4: A.3'teki "kabul edilmiş" ifadesinin uygulanması (M incelemesinden sonra).**
- **Sorun:** ilk betik, bir projenin yeni tur alıp almayacağına X sonucuna bakarak karar verdi.
  A.3 ise "kabul edilmiş", yani X ve M kurallarını geçmiş vakaları sayar.
- **Karar:** M incelemesinde reddedilen adaylar sayılmaz. M incelemesinden sonra 5'in altına
  düşen projeler (xmltodict, pathspec) en fazla 4 tura kadar devam etti.
- **Etki:** xmltodict 3. turda 2, pathspec 4. turda 2 yeni desteklenen vaka verdi. Yeni adaylar
  da aynı M incelemesinden geçirildi.

**U5: X3'te hedef testin gerçekten geçmesi (resmî kontrolden sonra).**
- **Sorun:** seçim betiği X3 için düzeltilmiş sürümün genel durumunun `PASSED` olmasına baktı.
  `scripts/validate_benchmark.py --execute docker` resmî kontrolü (FAZ 8A ile aynı araç) üç
  pathspec vakasında bir hedef testin düzeltmeyle **atlandığını** gösterdi:
  `No module named 'hyperscan'`.
- **Neden geçersiz:** SHPA'nın doğrulama politikası (`fail-closed-v1`), hatalı sürümde başarısız
  olan her hedefin patch sonrası geçmesini ister. Atlanan hedef "düzeltilmiş" sayılmaz; bu
  vakalarda referans düzeltme bile `VERIFIED` olamazdı.
- **Karar:** X3, hedef testlerin düzeltmeyle geçmesi olarak uygulanır. `pathspec-06bb47c`,
  `pathspec-45bd0ab` ve `pathspec-547a38e` X3'ten elenir.
- **Etki:** pathspec'in proje sınırı nedeniyle dışarıda kalan 6. adayı (`f77f12b`) kümeye girer.
  Pathspec'in turları (4) bittiği için yeni aday değerlendirilmedi.

**Aile alanı (A.8 ile benchmark aracının uyumu).**
- **Sorun:** mevcut benchmark aracı her vakanın tekil bir `family` değeri taşımasını ister.
- **Karar:** `family` alanı vaka başına tekildir. A.8 gruplaması `provenance.json` içinde
  `family_group` ve `family_group_members` alanlarına yazılır. Vakalar kümeden çıkarılmaz.

## B. Sonuçlar (seçimden sonra; hiçbir model çalıştırılmadan)

Ayrıntılı kayıt: `experiments/validation-set/validation-v2/`.

### B.1 Akış

| Aşama | Sonuç |
|---|---|
| Önceden kayıtlı aday proje | 56 |
| C1–C4'ü geçen en az bir commit'i olan proje | 40 |
| Yürütme doğrulamasına giren aday (turlar dahil) | 368 |
| X kurallarıyla elenen | 326 (ilk sorun: X2 181, X4 136, X3 4, M3 3, X6 2) |
| M incelemesi (M1–M4) | 45 aday; 6 ret (M1: 4, M2: 2) |
| Desteklenen vaka | **24** (7 proje) |
| Desteklenmeyen vaka | **11** (7 proje; proje sınırı nedeniyle 1 aday dışarıda) |

### B.2 Önceden kayıtlı alt sınırlar karşılanmadı

- **Açık:** hedef 40, alt sınır 30 desteklenen vaka ve 8 projeydi. Sonuç 24 vaka ve 7 projedir.
- **Uygulanan kural:** A.7 gereği kurallar gevşetilmedi ve yeni proje eklenmedi.
- **Proje başına desteklenen vaka:** mistune 5, tinydb 5, xmltodict 5, multipart 4, pathspec 3,
  pyasn1 1, tabulate 1.
- **Desteklenmeyen vakalar:** mistune 1, pathspec 2, pyasn1 2, simpleeval 1, tabulate 1, tinydb 2,
  xmltodict 2. Bu sayı 8 olan hedefin üzerindedir.
- **Başlıca nedenler** (`decisions.csv`):
  - **X2, hatalı sürüm temiz çalışmıyor:** 17 projede bütün adaylar X2 ile (3'ünde ayrıca
    birer M3 adayıyla) elendi. Örnekler: click,
    semver, marshmallow, websockets, validators, tenacity, cachetools, pypika.
    - Dondurulmuş çalıştırıcıda `src` yerleşimi içe aktarılamıyor (ör. click, semver,
      cachetools, charset_normalizer, websockets).
    - İmajda olmayan test bağımlılıkları var (parameterized, typeguard, simplejson,
      pytest-benchmark).
    - Hedef dışı testler başarısız oluyor (ör. bottle).
  - **X4, 200 000 bayt üzeri dosya:** 13 projede bütün adaylar elendi. Örnekler: pyparsing,
    markdown, sqlglot, more-itertools, mpmath, pycparser, pyfakefs, fastjsonschema, lark.
  - **Karışık:** tomlkit (X4 ve X2) ve wcwidth (X2, X4 ve X6).

### B.3 Kategori dağılımı

- **Desteklenen 24 vaka:** hepsi `PYTEST_ASSERTION_FAILURE`.
- **Boş kalan kategoriler:** kapalı kümedeki diğer kategorilerden vaka yok. A.6 gereği yapay vaka
  üretilmedi. Küme bu nedenle yalnızca davranışsal (assertion) hataları ölçer.
- **Desteklenmeyen 11 vakanın hata türleri:**
  - `TypeError` 3;
  - `RecursionError`, `ValueError`, `PatternError`, `IndexError`, `KeyError`, `ExpatError` birer;
  - karışık türler 2 (`AssertionError` ile birlikte `ValueError` veya `OverflowError`).

### B.4 Aileler ve yakın kopyalar

- **A.8 aileleri:** birden fazla üyeli 4 grup var:
  - multipart: 2 vaka;
  - tinydb: 2 vaka;
  - xmltodict: 2 vaka;
  - xmltodict: 4 vaka.
- **Kaynak benzerliği:** resmî kontrol 58 vaka çifti için `near-duplicate sources` uyarısı verdi
  (eşik 0,85). Hepsi aynı projenin yakın commit'leri arasındadır; projeler arası çift yoktur.
  Aynı kod tabanının sürümleri beklendiği gibi benzerdir. Bu bağımlılık proje kümeli analizle
  ele alınır (`docs/ablation-protocol-v2.md` §5).

### B.5 Sızıntı kontrolleri (`leakage.json`)

| # | Sonuç |
|---|---|
| L1 | Önceki projelerle (boltons, docstring_parser, parse, schema ve geliştirme kümesi) örtüşme yok; vaka adları önceki vakalarda, istemlerde ve ajan kodunda geçmiyor |
| L2 | Önceki 66 vakayla en yüksek kaynak oranı 0,30 (eşik 0,85) |
| L3 | Önceki vakaların diff'leriyle en yüksek yama oranı 0,662 |
| L4 | Aile ve vaka kimliği örtüşmesi yok |
| L5 | Seçim betiklerinde model çağrısı yok; model çıktısı kullanılmadı |
| L6 | `git diff 7113650 -- app ':!app/benchmark'` boş |
| L7 | Seçim kaydı ve deney planı ayrı dizinlerde; ikisi de model sonucu yokken donduruldu |

### B.6 Dondurma

- **Resmî kontrol:** `scripts/validate_benchmark.py --root benchmark/validation-v2 --execute docker`
  sonucu 35/35 geçerli.
- **Kimlik:** `shpa-validation` 2.0.0; `manifest.json` SHA-256
  `175277cf45d514346999382532db081d706ff78ecbf22413857c4c9c4f7b7c0e`.
- **Değişiklik yasağı:** A.10 geçerlidir.

### B.7 Açığı kapatma seçenekleri (uygulanmadı; karar araştırmacınındır)

Her seçenek yeni bir küme sürümü (2.1.0), A.11'e gerekçe ve hiçbir model sonucu yokken yeniden
dondurma gerektirir. Var olan 2.0.0 değiştirilmez.

1. **`src` yerleşimi:** çalıştırıcıda `pythonpath` olarak `src` eklenir. Bu, X2 ile elenen
   birkaç projenin adaylarını geri getirebilir. Bileşenler değişmez; yalnızca vaka hazırlığı
   değişir.
2. **Eksik test eklentileri:** pytest-benchmark gibi eklentilerin seçenekleri U1'deki gibi
   kaldırılır. Eksik bağımlılığı olan testler hedef dışı bırakılır.
3. **Mevcut projelerde ek turlar:** proje sınırı (5) korunur. Ancak sınırın altındaki projelerde
   yeni aday kalmamış olabilir.
4. **2.0.0 olduğu gibi kabul edilir:** 24 vaka ve 7 projeyle, düşük güç açıkça raporlanır.
   - Kesin işaret çevirme testinde en küçük iki yönlü p yaklaşık 0,016'dır.
   - Holm altında ilk karşılaştırmanın anlamlı olması için 7 projenin hepsinin aynı yönde olması
     gerekir.
- **Önerilmeyen:** X4 sınırını yükseltmek, bağlam bütçesiyle (3500 token) çelişir.
