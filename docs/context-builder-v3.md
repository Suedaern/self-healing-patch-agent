# Context builder v3 (FAZ 8C-1B)

Bu belge context builder v3'ün tasarımını, uygulamasını ve LLM'siz değerlendirmesini kaydeder.

- **Gerekçe:** FAZ 8C-0 kök neden analizi, bölüm 4 (`docs/faz8c0-root-cause-analysis.md`;
  mekanizmalar M1–M7, öneriler C1-a…g).
- **Kod:**
  - `app/services/context_builder_v3.py`: aday üretimi, öncelik ve bütçe.
  - `app/services/python_index.py`: AST indeksi, import/alias çözümleme, kullanım toplama.
  - `app/services/token_counter.py`: tahmin ve gerçek Qwen2 tokenizer'ı.
- **Değerlendirme:** `app/benchmark/context_eval.py`, `scripts/context_eval.py`; sonuçlar
  `experiments/context-eval/context-v3-eval-1/`.
- **Sürüm:**
  - `context_builder: v3` ayrı bir sistem sürümüdür ve deney yapılandırma karması yeni olur.
  - `system_version.context_builder_settings` v3 sınırlarının karmasını kaydeder.
  - v1 ve v2 değişmedi; golden testleri aynen geçiyor. v3'ün de golden dosyası var:
    `tests/fixtures/context/context_v3_golden.json`.
- **Bu aşamada yapılmayanlar:** gerçek LLM çağrısı, onarım denemesi veya başarı deneyi yapılmadı.
  Model, prompt, patch formatı, sınıflandırıcı, retry politikası ve `fail-closed-v1` değişmedi.

## 1. v2'nin yapısal sorunları

| Kod | v2 davranışı | Sonuç |
|---|---|---|
| M1 | Modül bütün olarak içe aktarılınca dosyanın ilk 200 satırı alınır | Testin çağırdığı fonksiyon görünmez (bytes2human, parse) |
| M2 | `OMD = OrderedMultiDict` gibi takma adlar çözülmez | Dosya başına düşülür; hatalı sınıf seçilmez (omd, research) |
| M3 | Parça başına 8 000 karakter kör kesme | Büyük sınıf ve fonksiyonlar baştan kesilir (`Schema`, `remap`) |
| M4 | Yalnızca üst düzey `def`/`class` seçilebilir | Modül düzeyi düzenli ifade ve sabitler görünmez (union-returns) |
| M5 | İçe aktarılan semboller dosya sırasıyla eklenir | İlgisiz semboller bütçeyi tüketir |
| M6 | Yalnızca birincil test dosyasının içe aktarmaları izlenir | İkinci hedef testin kaynağı görünmez (omd: `urlutils.py`) |
| M7 | Patch aşaması büyük dosyalarda analiz parçalarının ±20 satırını gösterir | Analizde görünmeyen satır patch'te de görünmez |

Ek olarak:
- v2 kesmeleri sessizdir: kesilen satırlar hiçbir yerde listelenmez.
- Bütçe `ceil(chars/4)` ile tahmin edilir; parça başlıklarının maliyeti sayılmaz.

## 2. v3 mimarisi ve algoritmaları

### 2.1 Aday üretimi (öncelik grupları)

| Grup | Kural etiketi | İçerik |
|---|---|---|
| P0 | `V3-TB` | Traceback'teki üretim kodu konumları (en derin önce): içinde bulunduğu fonksiyon veya metot |
| P1 | `V3-TEST`, `V3-MANIFEST` | Her başarısız test konumunun (birincil ve ikincil) test fonksiyonu ve test modülünün import bloğu; bağımlılık kategorilerinde manifestler ve `-r`/`-c` include'ları (v2 R3 ile aynı güvenlik kuralları) |
| P2 | `V3-CALL` | Başarısız test fonksiyonunun başvurduğu tanımlar: çağrılan fonksiyonlar, kurulan sınıflar (`__init__` dahil), bilinen sınıftan nesnelerde çağrılan metotlar, operatörlerin çağırdığı özel metotlar |
| P3–P5 | `V3-DEP1…4` | Seçilen tanımların kullandığı tanımlar: aynı modül fonksiyonları, `self` metotları, modül düzeyi sabit ve düzenli ifadeler, içe aktarılan depo sembolleri. Genişlik öncelikli, derinlik ≤ 4; 3 ve 4 aynı grupta (P5) |
| P5 | `V3-FALLBACK` | Yalnızca testten hiçbir depo tanımı çözülemezse: testin içe aktardığı tanımlar ve modül başları (v2 davranışı, en düşük öncelik); `unresolved` listesine yazılır |

- Test fonksiyonu ile çağrılan kod arasında yardımcı (helper) fonksiyon varsa izlenir: derinlik
  ≤ 2, her biri bir kez.
- İlk 4 başarısız test fonksiyonu P1/P2'de; sonrakiler bir grup aşağıda işlenir.

### 2.2 Tanım ve satır seçimi

- **Fonksiyon ve metot:** tanımın tamamı (dekoratörler dahil), ±20 satır penceresi değil.
- **Büyük sınıf** (> 60 satır): sınıf başlığı (sınıf satırı, docstring, sınıf öznitelikleri;
  ≤ 25 satır) artı yalnızca seçilen metotlar. Küçük sınıflar bütün gösterilir.
- **Modül düzeyi adlar:** atama deyimi (sabit, derlenmiş düzenli ifade, takma ad) satırları.
- **Tanım başına sınır:**
  - P0–P2 için bütçenin %60'ı, bağımlılıklar için %30'u.
  - Sınırı aşan tanım önce başlık + odak satırı penceresi (traceback satırı varsa) veya
    baş kısmıyla temsil edilir.
  - İkinci geçişte bütçe kalırsa tanım bütün olarak yeniden önerilir.
  - Sığmayan satırlar `dropped` listesine yazılır.
- **Sözdizimi ağacı kurulamayan dosya:** traceback satırı çevresinde deterministik pencere;
  sorun `unresolved` listesine yazılır.

### 2.3 Paketleme

1. Adaylar (öncelik, keşif sırası) ile sıralanır.
2. **1. geçiş:**
   - P3–P5 grupları için bütçe payı sınırı uygulanır (%50 / %30 / %20).
   - Tanım başına sınır uygulanır.
   - `max_files` (8) uygulanır.
3. **2. geçiş:** yalnızca pay sınırı yüzünden ertelenen adaylar ve kısaltılmış tanımların bütün
   hâli, kalan bütçeyle yine öncelik sırasıyla denenir.
4. **Sonuç:** parçalar dosya içinde birleştirilir ve en iyi önceliğe göre sıralanır.
   Analiz istemi, ilgili kodu önce gösterir; v2'deki dosya sırası kullanılmaz.
5. **Koruma döngüsü:** son metin bütçeyi aşarsa en düşük öncelikli aday çıkarılır ve kaydedilir.

**Değişmez:** her aday ya bağlamdadır ya da gerekçesiyle `RepositoryContext.dropped`
listesindedir. Gerekçeler:
- token bütçesi bitti;
- grup payı;
- tanım başına sınır;
- `max_files`;
- callee sınırı (24);
- aday sınırı (120).

Bu değişmezi testler doğrular. Geliştirme sırasında iki sessiz kayıp bu testlerle bulundu ve
düzeltildi:
- 2. geçişte bütçeye sığmayan ertelenmiş adaylar listeye yazılmıyordu;
- callee sınırını aşan tanımlar da listeye yazılmıyordu.

## 3. Değiştirilen ve eklenen modüller

| Dosya | Değişiklik |
|---|---|
| `app/services/context_builder_v3.py` | Yeni: v3 |
| `app/services/python_index.py` | Yeni: AST indeksi, çözümleyici, kullanım toplayıcı |
| `app/services/token_counter.py` | Yeni: `CharEstimate`, GGUF okuyucu, `BpeTokenizer`, `load_context_tokenizer` |
| `app/services/context_builder.py` | `ContextBuilderVersion` = v1/v2/v3; `version="v3"` v3'e yönlendirir; isteğe bağlı `tokenizer`. v1/v2 kodu değişmedi |
| `app/domain/analysis.py` | `RepositoryContext`'e isteğe bağlı v3 alanları (`builder_version`, `budget_counter`, `budget_tokens_used`, `measured_tokens`, `tokenizer`, `dropped`, `unresolved`) ve `DroppedRange`. `ContextSnippet` değişmedi; analiz isteminin sınır karması v1/v2 için aynı kalır |
| `app/core/config.py`, `app/main.py` | `CONTEXT_BUILDER_VERSION=v3` kabul edilir; isteğe bağlı `CONTEXT_TOKENIZER_GGUF` (yalnızca ölçüm) |
| `app/benchmark/config.py` | v3 için `system_version.context_builder_settings` |
| `app/benchmark/context_snapshot.py` | Kural etiketi deseni `V3-*` etiketlerini de tanır (v1/v2 çıktısı aynı) |
| `app/benchmark/context_eval.py`, `scripts/context_eval.py` | Yeni: LLM'siz değerlendirme |
| `tests/...` | Yeni: `test_context_builder_v3.py`, `test_python_index.py`, `test_token_counter.py`, `test_context_v3_benchmarks.py`; v3 golden dosyası |

Patch ajanı (`patch_agent.py`) ve patch servisi değişmedi. Patch aşamasının odak aralıkları
analiz parçalarından türetildiği için v3'ün tanım sınırlarına göre seçtiği parçalar, patch
kesitinde tanımın tamamının görünmesini kendiliğinden sağlar (C1-g).

## 4. AST, traceback ve alias çözümleme

- **Yalnızca AST:**
  - Hiçbir kod içe aktarılmaz veya çalıştırılmaz.
  - Yorumlar, docstring'ler ve dize sabitleri yorumlanmaz.
  - `ast.parse` hataları (`SyntaxError`, `RecursionError`, `MemoryError`) ve uyarıları yutulur.
- **Import tablosu:**
  - `import a.b [as x]`, `from m import n [as k]`, göreli importlar (`from .core import X`,
    paket `__init__.py` dahil).
  - Üst düzey `if`/`try` blokları içindeki importlar da işlenir.
  - Üst paketten dışarı çıkan göreli import reddedilir.
  - Modül adları `[A-Za-z_][A-Za-z0-9_]*(\.…)*` desenine uymazsa yola çevrilmez.
- **Çözümleme:**
  - Tanımlar, takma adlar (`OMD = OrderedMultiDict`, sınıf içi `__ne__ = _ne`), yeniden
    dışa aktarmalar (`pkg/__init__.py`) ve alt modüller izlenir.
  - Derinlik ≤ 6; `(modül, ad)` ziyaret kümesiyle döngüsel importlar sonlanır.
  - Sınıf metodu bulunamazsa taban sınıflara bakılır (derinlik ≤ 3).
- **Kısmi zincir:** `PATTERN.match`, `Class.attr` gibi zincirlerde en uzun çözülen *tanım*
  ön eki alınır. Yalnızca modülse alınmaz.
- **Alıcı türü:**
  - `v = Cls(...)`, `with Cls() as v` ve `Cls(...).m()` biçimleri izlenir.
  - Operatörler veri modeline göre özel metotlara eşlenir: `==`, `!=` → `__eq__`/`__ne__`;
    `[]` → `__getitem__`; `in` → `__contains__`; `len`, `iter`, `for` vb.
  - Türü bilinmeyen alıcıda (ör. fixture) **tahmin yapılmaz**; aynı adlı başka sınıflar
    seçilmez.
- **Aynı adlı semboller:** çözümleme yalnızca import tablosu üzerinden yapılır. Başka
  modüldeki aynı adlı fonksiyon veya metot okunmaz bile (test ediliyor).
- **Traceback:** üretim kodundaki her çerçeve P0'dır (en derin önce). Test dosyasındaki
  çerçeveler, test fonksiyonunu bulmak için kullanılır.

## 5. Token bütçesi

- **Bütçe:** `ContextBudget.max_tokens` (varsayılan 6000, v2 ile aynı).
  - Parça içerikleri ile analiz isteminin her parçanın etrafına yazdığı başlık ve bitiş
    satırlarını birlikte kapsar.
  - Başlık maliyetinin düşük kalması için parça gerekçesi en fazla 160 karakterdir.
    İlk gerekçeye "(+n more)" eklenir.
- **Paketleme sayacı:** ortamdan bağımsız, deterministik `ceil(chars/4)`.
  - İlk denemede daha temkinli `ceil(chars/3)` kullanıldı.
  - Gerçek tokenizer ile ölçünce, bu tahminin kaynak kodda bütçenin yaklaşık %40'ını boşa
    harcadığı görüldü (en fazla 3530 gerçek token) ve kapsam düştü. Bu yüzden bırakıldı.
  - Kaynak kodda `chars/4` gerçek sayıyı aşar; v2'de tahmini 3275'e karşı gerçek 2956.
- **Gerçek tokenizer:** Qwen2 byte-level BPE.
  - Yerelde zaten bulunan Ollama GGUF dosyasından salt okunur okunur (`BpeTokenizer.from_gguf`).
    Model indirilmez, yüklenmez, çalıştırılmaz.
  - 3B ve 7B aynı birleştirme listesini kullanır. 7B yalnızca 128 kullanılmayan dolgu tokenı
    ekler.
- **Tokenizer doğrulaması:** FAZ 8B arşivindeki istemler yeniden sayıldı ve Ollama'nın
  kaydettiği `prompt_eval_count` ile karşılaştırıldı.
  - Tek çağrılı analiz kayıtları: **44/44 birebir**.
  - Tek çağrılı patch kayıtları: **130/130 birebir**.
  - İki modelin kayıtları da dahildir.
  - İki çağrılı kayıtlar (JSON onarımı) iki isteğin toplamı olduğu için karşılaştırılmadı.
- **Kayıt:**
  - `estimated_tokens`: v1/v2 anlamı (içerik, chars/4).
  - `budget_tokens_used`: başlıklar dahil paketleme sayısı.
  - `measured_tokens`: tokenizer yapılandırılmışsa gerçek sayı.
  - Analiz ve patch aşamaları değerlendirmede ayrı ölçülür (bölüm 8).

## 6. Vaka bazında v2/v3 karşılaştırması (doğrulama kümesi, bütçe 6000)

**Uyarı (veri sızıntısı):**
- FAZ 8B vakaları FAZ 8C-0'da ayrıntılı incelendi ve v3 bu inceleme sonrasında geliştirildi.
  Bu nedenle aşağıdaki sonuçlar **bağımsız doğrulama değil, geliştirme ölçümüdür**.
- Kurallar genel AST, traceback, import ve sembol mekanizmalarıdır. Vaka adına özel koşul,
  referans satırı, önceki patch veya model çıktısından türetilmiş kural yoktur.
- Çalışma zamanı modüllerinin benchmark ve oracle verisine başvurmadığı test edilir.
- Referans düzeltme, bağlam oluşturulduktan **sonra** yalnızca oracle olarak okunur.
- **Gelecekte bağımsız doğrulama gerekirse:** FAZ 8C-0 bölüm 8.3'teki `validation-v2` gibi yeni,
  önceden kayıtlı bir küme gerekir.

**Tanımlar:**
- **Satır kapsamı:** referans düzeltmenin değiştirdiği satırların (ekleme: iki komşu satır;
  8C-0 ile aynı tanım) bağlamdaki payı.
- **Sembol tam:** bu satırları içeren en içteki tanımların (fonksiyon, metot veya modül düzeyi
  atama) bütün satırlarının bağlamda olması.
- **Patch A1:** patch ajanının gerçek görüntüleyicisiyle, 30 000 karakter sınırında ve referans
  dosyası ilk sırada, gösterilen satırların kapsamı. Bu, analizin doğru dosyayı adlandırdığı
  durumdur.
- **Gereksiz pay:** ne ilgili sembole ne test dosyasına ait bağlam karakterlerinin payı.

| Vaka | Satır kapsamı v2 → v3 | Tüm satırlar v2 / v3 | Sembol tam v2 / v3 | Patch A1 kapsamı v2 → v3 | Gereksiz pay v2 → v3 | Gerçek token v2 → v3 | Analiz istemi v2 → v3 | Gecikme ms v2 → v3 | v3 dışarıda kalan aralık |
|---|---|---|---|---|---|---|---|---|---|
| bytes2human-boundary | 0,00 → 1,00 | ✗ / ✓ | ✗ / ✓ | 0,00 → 1,00 | 0,89 → 0,11 | 2034 → 614 | 3784 → 2441 | 21,4 → 12,1 | 0 |
| iset-negative-index | sınıflandırıcı UNKNOWN: boru hattı bağlam oluşturmuyor | | | | | | | | |
| omd-eq-plain-mapping | 0,00 → 1,00 | ✗ / ✓ | ✗ / ✓ | 0,00 → 1,00 | 0,87 → 0,79 | 3330 → 3941 | 5776 → 8484 | 44,9 → 48,5 | 7 |
| research-shared-subtrees | 0,83 → 1,00 | ✗ / ✓ | ✗ / ✓ | 0,83 → 1,00 | 0,60 → 0,21 | 5941 → 3809 | 8918 → 6216 | 73,8 → 35,2 | 0 |
| epydoc-field-header | 1,00 → 1,00 | ✓ / ✓ | ✓ / ✓ | 1,00 → 1,00 | 0,29 → 0,29 | 2353 → 2390 | 4861 → 5398 | 55,2 → 21,7 | 0 |
| google-multiline-param | 1,00 → 1,00 | ✓ / ✓ | ✓ / ✓ | 1,00 → 1,00 | 0,85 → 0,85 | 2821 → 2969 | 5138 → 6461 | 33,0 → 32,3 | 0 |
| google-union-returns | 0,00 → 1,00 | ✗ / ✓ | ✗ / ✓ | 1,00 → 1,00 | 0,90 → 0,89 | 2956 → 3211 | 5241 → 6887 | 37,8 → 28,9 | 0 |
| rest-trailing-block | 1,00 → 1,00 | ✓ / ✓ | ✓ / ✓ | 1,00 → 1,00 | 0,42 → 0,55 | 1813 → 2433 | 3988 → 5310 | 32,2 → 22,5 | 0 |
| parse-microsecond-precision | 0,00 → 0,00 | ✗ / ✗ | ✗ / ✗ | 0,00 → 0,00 | 0,79 → 0,96 | 1651 → 5118 | 3410 → 8304 | 15,2 → 33,1 | 8 |
| json-null-type | 0,00 → 1,00 | ✗ / ✓ | ✗ / ✓ | 0,00 → 1,00 | 0,95 → 0,35 | 4370 → 4120 | 8012 → 6620 | 92,6 → 50,5 | 8 |
| json-subschema-title | 0,00 → 1,00 | ✗ / ✓ | ✗ / ✓ | 0,00 → 1,00 | 0,67 → 0,16 | 5161 → 4110 | 9533 → 7538 | 218,8 → 65,8 | 20 |
| wrong-key-custom-error | 1,00 → 1,00 | ✓ / ✓ | ✗ / ✓ | 1,00 → 1,00 | 0,66 → 0,54 | 4707 → 4084 | 8445 → 7535 | 125,3 → 67,3 | 1 |

**v2 yeniden üretimi:**
- Yeniden hesaplanan v2 bağlamları, FAZ 8B'de arşivlenen bağlamlarla 11/11 vakada bayt düzeyinde
  aynı (yol, satır aralığı, içerik SHA-256).
- Satır kapsamları FAZ 8C-0 değerleriyle aynı (`v2_reproduction.json`).

## 7. Satır ve sembol kapsamı (özet)

| Ölçüt (11 vaka) | v2 | v3 |
|---|---|---|
| Referans dosya bağlamda | 11/12 | 12/12 |
| Değişen satırlar kapsanan | 24/36 | 35/36 |
| En az bir değişen satır | 5 | 10 |
| Tüm değişen satırlar | 4 | 10 |
| İlgili semboller eksiksiz (vaka) | 3 | 10 |
| İlgili sembol payı (ortalama) | 0,27 | 0,91 |
| Gereksiz bağlam payı (ortalama) | 0,72 | 0,52 |
| Referans dışı üretim dosyası (toplam) | 5 | 6 |
| Referans dosyası var ama ilgili sembol yok | 5 | 1 |
| Sessiz kesme (parça) | 6 | 0 |
| Kaydedilen dışarıda kalan aralık | – | 44 |

**8C-0 mekanizmalarının durumu:**
- **Çözüldü:**
  - M1: bytes2human.
  - M2: omd, research.
  - M3: json-null, subschema, wrong-key.
  - M4: union-returns.
  - M6: omd'de `urlutils.py` ikinci hedef testten bulundu.
  - M7: patch A1 tam kapsam 5 → 10.
- **Kısmen çözüldü:**
  - M5: ilgi sırası var, gereksiz pay 0,72 → 0,52.
  - "Referans dışı üretim dosyası" sayısı arttı (5 → 6). Bunlar çoğunlukla seçilen
    fonksiyonların kullandığı gerçek bağımlılıklardır, örneğin `docstring_parser/common.py`
    (`Docstring`, `ParseError`).

**Geliştirme benchmark'ı (shpa-bench 1.0.0, 49 desteklenen vaka; geriye dönük uyumluluk):**
- Tüm değişen satırlar: v2 48/49, v3 49/49.
- Eksiksiz sembol: 48 → 49.
- **Gerileme yok:** 48 vaka aynı, 1 vaka iyileşti (`att-06-missing-return-none`).
- Gereksiz pay 0,195 → 0,224; gerçek token medyanı 60 → 64.

## 8. Analiz ve patch bağlamları (ayrı sonuçlar)

| Ölçüt (doğrulama, 11 vaka) | v2 | v3 |
|---|---|---|
| **Analiz:** tüm değişen satırlar | 4 | 10 |
| **Patch A1:** tüm değişen satırlar / sembol tam | 5 / 4 | 10 / 10 |
| **Patch A0** (analiz dosya adlandırmadı): tüm satırlar / sembol tam | 5 / 4 | 9 / 9 |
| Patch dosya blokları, gerçek token medyanı | 4046 | 4510 |

- **A1 ve A0 farkı:** A0'da editlenebilir dosyalar alfabetik sırayla gösterilir. omd vakasında
  30 000 karakter sınırı yüzünden ikinci referans dosyası (`urlutils.py`) gösterilemiyor.
- **Patch kodu:** patch ajanı veya patch servisinde değişiklik yok. Kazanç, analiz parçalarının
  tanım sınırlarıyla seçilmesinden geliyor.

## 9. Gecikme ve token maliyeti

| Ölçüt (doğrulama, bütçe 6000) | v2 | v3 |
|---|---|---|
| Bağlam gerçek token, medyan / en fazla | 2956 / 5941 | 3809 / 5118 |
| Bütçeyi aşan vaka (gerçek token) | 0 | 0 |
| Analiz istemi gerçek token (sohbet şablonu dahil), medyan / en fazla | 5241 / 9533 | 6620 / 8484 |
| Analiz istemi > 8192 (`num_ctx`) vaka | 3 | 2 |
| Analiz istemi > 6144 (`num_ctx` − 2048 çıktı) vaka | 4 | 8 |
| Builder gecikmesi, medyan / en fazla (5 tekrar, ms) | 44,9 / 218,8 | 33,1 / 67,3 |

- **Gecikme:** yalnızca `ContextBuilder.build` ölçülür; sınıflandırma ve dosya kopyası dahil
  değildir. v3 bu vakalarda daha hızlıdır. Olası neden, v2 gibi içe aktarılan her modülün
  başını ve bütün sembollerini işlememesidir; bu neden ayrıca profillenmedi.
- **Token maliyeti:** v3 bağlamı medyan %29, analiz istemi medyan %26 daha uzundur. 6000
  bütçede istemi 6144 sınırını aşan vaka sayısı 4'ten 8'e çıkar.

**Duyarlılık (bütçe 3500):**
- v3: tüm satırlar 8/11, sembol tam 7/11, bağlam gerçek tokeni en fazla 2638.
  Analiz istemi en fazla 6193; 6144 sınırını aşan 1 vaka, 8192'yi aşan 0 vaka.
- v2 aynı bütçede: tüm satırlar 3/11; 6144'ü aşan 3 vaka.
- v3, 3500 bütçede bile v2'nin 6000 bütçedeki kapsamının (4) iki katını, daha kısa
  istemlerle sağlar.
- **Karar gerekiyor:** FAZ 8C-1C için bütçe seçimi önceden kayıt gerektirir (bölüm 11).

### 9.1 Yeni bulgu (M8): FAZ 8B'de analiz istemleri model bağlam penceresini aşmış

FAZ 8B arşivindeki v2 istemleri gerçek tokenizer ile sayıldı (salt okunur):

| Ölçüt | Analiz istemleri (66) | Patch istemleri (138) |
|---|---|---|
| > 8192 token (`num_ctx`) | 18 | 0 |
| > 6144 token (2048 çıktı payıyla sığmıyor) | 24 | 34 |
| En fazla | 9533 | 6818 |

- **Yoğunlaşma:** `num_ctx`'i aşan 18 analiz isteminin hepsi 3 vakadadır: research,
  subschema ve wrong-key; her vakada 6 deneme. 6144'ü aşan 24 istem bu üç vakaya json-null'u
  ekler.
  - *Düzeltme (FAZ 8C-1C):* bu satırın ilk sürümü 18 istem için "4 vaka" diyordu; doğrusu 3
    vakadır. Bkz. Errata E3, `experiments/errata/validation-v1-1-e3/`.
- **Sonuçlar:** bu 18 istemin 18'i de sorunlu bitti:
  - JSON onarımı gerekti: 14 (sonuç 4 başarı, 7 model reddi, 3 geçersiz çıktı).
  - Çıktı kesildi: 4.
- **Karşılaştırma:** pencereye sığan 48 istemin 44'ü tek çağrıda başarılı oldu.
- **Yorum:** bu bir ilişkidir, nedensellik kanıtı değildir. Yine de 8C-0'da "şema ihlali,
  kesilme, ret" olarak sınıflanan analiz başarısızlıklarının bir kısmı için ek bir açıklamadır.
- **Arşiv:** dokunulmadı. Errata E3 önerisi bölüm 11'dedir.

## 10. Güvenlik ve geriye dönük uyumluluk testleri

- **Yeni testler:** 49 test (`test_context_builder_v3.py` 23, `test_token_counter.py` 12,
  `test_python_index.py` 7, `test_context_v3_benchmarks.py` 7).
- **İstenen 15 durumun hepsi:**
  - büyük modül ve 200. satırdan sonraki fonksiyon;
  - büyük sınıftaki metot;
  - takma ad;
  - modül sabiti ve düzenli ifade;
  - üç dosyalı çağrı zinciri;
  - aynı adlı semboller;
  - parametreli hatalar;
  - iç içe traceback;
  - döngüsel import;
  - eksik veya bozuk kaynak;
  - yetersiz bütçe;
  - güvenilmeyen içerik;
  - kök dışına erişim;
  - v2/v3 seçimi.
- **Ek testler:**
  - determinizm;
  - depoda dosya değişmemesi (ağaç karması);
  - büyük ve binary modüller;
  - symlink (bu sistemde atlanıyor);
  - her adayın bağlamda veya `dropped` listesinde olması;
  - patch kesitinde tanım bütünlüğü;
  - çalışma zamanı modüllerinin oracle verisine başvurmaması;
  - GGUF okuyucunun bozuk dosyalarda kontrollü hata vermesi.
- **Güvenlik:**
  - Bütün okumalar mevcut `SourceProvider` üzerinden yapılır: yol politikası, hassas dosya
    yasağı, symlink reddi, kök dışı kontrolü, boyut ve binary kontrolü.
  - Talimat benzeri yorumlar ve docstring'ler hiçbir dosya okumasını tetiklemez.
  - Sırlar `redact_secrets` ile maskelenir.
  - Sahte sınır işaretleri analiz isteminde etkisizleştirilir.
- **Patch güvenliği:** test, workflow ve secret dosyası yasakları, symlink/binary kontrolleri
  ve `fail-closed-v1` modüllerinde değişiklik yok.
- **Golden ve değişen eski test:**
  - v1 ve v2 golden testleri aynen geçiyor.
  - Değişen tek eski test `test_unknown_version_rejected`: geçersiz sürüm örneği "v3" idi, artık
    geçerli olduğu için "v4" yapıldı.

## 11. Hâlâ çözülemeyen sorunlar

1. **parse-microsecond-precision** (kapsam 0):
   - Hatalı `date_convert`, çağrı zincirinin 4. derinliğindedir:
     `parse` → `Parser.__init__` → `_generate_expression` → `_handle_field` → `date_convert`.
   - `_handle_field` içinde bir biçim tablosu üzerinden (`partial(date_convert, …)`) seçilir.
   - Aynı derinlikteki diğer dönüştürücüler keşif sırasında önce geldiği için bütçe bitti.
     `date_convert` "token budget exhausted" gerekçesiyle `dropped` listesinde.
   - Testteki biçim dizesini (`{:ti}`) koda bağlamak dinamik dağıtım çözümlemesi gerektirir;
     yapılmadı.
2. **boltons-iset-negative-index:** sınıflandırıcı v1 `Failed: DID NOT RAISE` satırını tanımıyor.
   Sınıflandırıcı bu aşamanın kapsamı dışında (K1).
3. **Token maliyeti ve `num_ctx`:**
   - 6000 bütçede v3 analiz istemi medyan 6620 tokendir; 8 vakada 6144'ü, 2 vakada 8192'yi aşar.
   - Bağlam bütçesine uyuluyor; ama model penceresi ayrı bir sınırdır.
   - FAZ 8C-1C için iki seçenek önceden kayıtla seçilmeli:
     - bütçe 3500 (duyarlılık sonuçları bölüm 9);
     - ya da daha büyük `num_ctx`.
4. **Gereksiz bağlam payı** hâlâ yüksek (ortalama 0,52). Bağımlılık genişletmesi gerçek ama
   hatayla ilgisiz tanımları da ekliyor (ör. `common.py` veri sınıfları).
5. **Büyük tanımlar:** 285 satırlık `Schema.json_schema` 6000 bütçede bütün sığıyor, 3500'de
   sığmıyor. Kısaltma kaydediliyor; kesilen kısım `dropped` listesinde.
6. **Türü bilinmeyen alıcılar:** fixture'dan gelen nesnelerde metot çağrısı tahmin edilmez.
   Bilinçli bir güvenlik ve doğruluk tercihi; kapsam kaybı olabilir.
7. **Errata E3 önerisi (onay gerekli):** M8 bulgusunun FAZ 8B errata kaydına eklenmesi. Bu
   aşamada errata veya arşiv dosyasına dokunulmadı.

## 12. Ölçümlerin yeniden üretimi

Bkz. `experiments/context-eval/context-v3-eval-1/README.md`. Gecikme dışındaki bütün sayılar
deterministiktir.
