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

(Henüz yok.)
