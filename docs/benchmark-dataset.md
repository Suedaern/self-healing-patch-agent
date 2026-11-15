# Benchmark Veri Kümesi (`shpa-bench` 1.0.0)

## 1. Amaç ve tasarım ilkeleri

`shpa-bench`, CI/CD kaynaklı Python hatalarının otomatik onarımını tekrarlanabilir biçimde
ölçmek için tasarlanmış, genişletilebilir bir vaka kümesidir. Tasarım ilkeleri:

1. **Bağımsızlık:** her vaka farklı bir mini projedir (54 farklı alan: envanter, faturalama,
   CRM, birim dönüşümü, ...) ve farklı bir *kök neden ailesine* (`family`) aittir. Aynı ailenin
   ikinci bir vakası doğrulayıcı tarafından reddedilir; kaynak kodlar arası benzerlik
   `difflib` oranıyla taranır (eşik 0,85; mevcut sürümde eşiği aşan çift yoktur). Böylece aynı
   şablonun değişken adları değiştirilmiş kopyaları bağımsız vaka sayılmaz.
2. **Gerçek yürütme:** her vakanın hatası testlerle gerçekten üretilir; CI logu, hatalı anlık
   görüntünün Docker test ortamında **gerçekten çalıştırılmasıyla** elde edilmiştir.
3. **Test tabanlı başarı:** referans düzeltme tek doğru çözüm değildir; başarı, testlerin
   baseline'a göre karşılaştırmalı kararıyla (`VERIFIED`) ölçülür.
4. **Bütünlük:** vakalar içerik hash'leriyle sabitlenir; deney sırasında değiştirilemez.
5. **Sızıntısızlık:** ajan yalnızca hatalı depoyu ve CI logunu görür.

## 2. Dizin yapısı ve şema

```text
benchmark/v1/
├── manifest.json                 ad, sürüm, şema sürümü; vaka başına sha256 + anlık görüntü commit'i
└── cases/<case_id>/
    ├── case.yaml                 meta veri (aşağıda)
    ├── repo/...                  hatalı depo (ajanın TEK girdisi; testler dahil)
    ├── reference/...             referans düzeltme: değişen dosyaların tam içeriği (yalnızca değerlendirme)
    └── ci.log                    başarısız CI çalıştırmasının logu (üretilmiş veya elle yazılmış)
```

| Alan (`case.yaml`) | Açıklama |
|---|---|
| `case_id` | benzersiz kimlik (`<kategori-öneki>-<no>-<ad>`) |
| `title`, `description` | kısa başlık ve hata açıklaması (ajana gösterilmez) |
| `category` | `ErrorType` (7 desteklenen kategori veya `UNKNOWN`) |
| `supported` | onarım kapsamında mı; değilse `out_of_scope_reason` ve `acceptable_outcomes` zorunlu |
| `difficulty` | `easy` / `medium` / `hard` (yazar değerlendirmesi) |
| `family` | kök neden ailesi (`kategori.mekanizma`), veri kümesinde benzersiz |
| `expected_behavior` | düzeltilmiş kodun beklenen davranışı (ajana gösterilmez) |
| `target_tests` | başlangıçta başarısız olan ve düzeltmeyle geçmesi gereken testler |
| `expected_baseline` | hatalı anlık görüntünün beklenen test durumu: `FAILED`, `COLLECTION_ERROR`, `INSTALL_FAILED` veya `PASSED` (yeniden üretilemeyen vaka) |
| `snapshot.repository` | depo/anlık görüntü kimliği (`synthetic/<proje>`) |
| `source` | `type` (`synthetic` / `open_source`), yazar, lisans, URL, türetildiği kaynak, upstream commit |
| `environment` | Python sürümü, test imajı, gereksinim dosyası |
| `ci_log` | `generated` (gerçek çalıştırmadan) veya `authored` |

**Başlangıç commit'i:** depo deterministik git kimliği ve zaman damgasıyla oluşturulur; aynı
dosyalar her ortamda aynı commit SHA'sını üretir. SHA `manifest.json`'a yazılır ve her denemede
yeniden oluşturulan deponun SHA'sı bununla karşılaştırılır (uyuşmazlık → deneme `ERROR`).

**Açık kaynak vakalar:** şema `open_source` türünü destekler ve bu türde URL, lisans ve upstream
commit'i zorunlu kılar. Sürüm 1.0.0'daki tüm vakalar **sentetiktir** (bu projenin yazarlarınca
MIT lisansıyla yazılmıştır); gerçek projelerden türetilmiş vaka henüz eklenmemiştir.

## 3. Kategori dağılımı

| Kategori | Vaka | easy | medium | hard | Beklenen baseline |
|---|---|---|---|---|---|
| SyntaxError | 7 | 6 | 1 | 0 | COLLECTION_ERROR |
| ImportError | 7 | 1 | 4 | 2 | COLLECTION_ERROR |
| ModuleNotFoundError | 7 | 3 | 3 | 1 | COLLECTION_ERROR |
| AttributeError | 7 | 4 | 3 | 0 | FAILED |
| NameError | 7 | 5 | 2 | 0 | FAILED |
| PytestAssertionFailure | 7 | 3 | 3 | 1 | FAILED |
| DependencyConflict | 7 | 3 | 2 | 2 | INSTALL_FAILED |
| **Desteklenen toplam** | **49** | 25 | 18 | 6 | |
| Kapsam dışı (UNKNOWN ×3, test kusuru ×1, yeniden üretilemeyen ×1) | 5 | | | | FAILED / PASSED |
| **Toplam** | **54** | | | | |

Mekanizma çeşitliliği (örnekler): eksik iki nokta, kapanmamış parantez, girinti, eksik virgül,
`=`/`==`, `else if`, kapanmamış f-string; yeniden adlandırılmış sembol, eksik yeniden dışa
aktarım, döngüsel import, yanlış alt modül, paket dışı göreli import, kaldırılmış sabit;
Python 3.12/3.13'te kaldırılan `imp`, `distutils`, `pipes` modülleri; örnek ve sınıf özniteliği
yazım hataları, `None` döndüren yardımcı, Python 2 API'leri; `global` eksikliği
(UnboundLocalError), `self.` eksikliği; sınır, öncelik, sıralama, tamsayı bölmesi, değiştirilebilir
varsayılan argüman, biçim belirteci hataları; çelişen sürüm aralıkları, paket adı yazım hatası,
geçişli bağımlılık uyumsuzluğu, iç içe `-r` dosyası, kısıt dosyası çakışması, ortam işaretleyicili
çakışma.

## 4. Vaka listesi

| case_id | Kategori | Zorluk | Mekanizma (aile) | Baseline |
|---|---|---|---|---|
| `ast-01-off-by-one-range` | PYTEST_ASSERTION_FAILURE | easy | `logic.off_by_one` | FAILED |
| `ast-02-operator-precedence` | PYTEST_ASSERTION_FAILURE | easy | `logic.precedence` | FAILED |
| `ast-03-boundary-comparison` | PYTEST_ASSERTION_FAILURE | easy | `logic.boundary` | FAILED |
| `ast-04-reversed-sort` | PYTEST_ASSERTION_FAILURE | medium | `logic.sort_order` | FAILED |
| `ast-05-integer-division` | PYTEST_ASSERTION_FAILURE | medium | `logic.integer_division` | FAILED |
| `ast-06-mutable-default` | PYTEST_ASSERTION_FAILURE | hard | `logic.mutable_default` | FAILED |
| `ast-07-format-padding` | PYTEST_ASSERTION_FAILURE | medium | `logic.format_spec` | FAILED |
| `att-01-string-method-typo` | ATTRIBUTE_ERROR | easy | `attribute.str_method_typo` | FAILED |
| `att-02-instance-attribute-typo` | ATTRIBUTE_ERROR | easy | `attribute.instance_typo` | FAILED |
| `att-03-module-function-typo` | ATTRIBUTE_ERROR | easy | `attribute.module_typo` | FAILED |
| `att-04-list-push` | ATTRIBUTE_ERROR | easy | `attribute.list_push` | FAILED |
| `att-05-dict-has-key` | ATTRIBUTE_ERROR | medium | `attribute.py2_has_key` | FAILED |
| `att-06-missing-return-none` | ATTRIBUTE_ERROR | medium | `attribute.none_missing_return` | FAILED |
| `att-07-renamed-class-attribute` | ATTRIBUTE_ERROR | medium | `attribute.renamed_class_attr` | FAILED |
| `dep-01-conflicting-pins` | DEPENDENCY_CONFLICT | easy | `dependency.conflicting_ranges` | INSTALL_FAILED |
| `dep-02-package-typo` | DEPENDENCY_CONFLICT | easy | `dependency.package_typo` | INSTALL_FAILED |
| `dep-03-incompatible-transitive` | DEPENDENCY_CONFLICT | medium | `dependency.transitive_incompatible` | INSTALL_FAILED |
| `dep-04-nested-requirements` | DEPENDENCY_CONFLICT | hard | `dependency.nested_include` | INSTALL_FAILED |
| `dep-05-impossible-minimum` | DEPENDENCY_CONFLICT | easy | `dependency.impossible_minimum` | INSTALL_FAILED |
| `dep-06-constraints-file` | DEPENDENCY_CONFLICT | hard | `dependency.constraints_conflict` | INSTALL_FAILED |
| `dep-07-marker-conflict` | DEPENDENCY_CONFLICT | medium | `dependency.marker_conflict` | INSTALL_FAILED |
| `imp-01-renamed-function` | IMPORT_ERROR | medium | `import.renamed_symbol` | COLLECTION_ERROR |
| `imp-02-missing-reexport` | IMPORT_ERROR | medium | `import.missing_reexport` | COLLECTION_ERROR |
| `imp-03-circular-import` | IMPORT_ERROR | hard | `import.circular` | COLLECTION_ERROR |
| `imp-04-wrong-submodule` | IMPORT_ERROR | medium | `import.wrong_module` | COLLECTION_ERROR |
| `imp-05-relative-import-top-level` | IMPORT_ERROR | medium | `import.relative_no_package` | COLLECTION_ERROR |
| `imp-06-typo-imported-name` | IMPORT_ERROR | easy | `import.typo_symbol` | COLLECTION_ERROR |
| `imp-07-removed-constant` | IMPORT_ERROR | hard | `import.removed_constant` | COLLECTION_ERROR |
| `mnf-01-misspelled-stdlib` | MODULE_NOT_FOUND | easy | `module.typo_stdlib` | COLLECTION_ERROR |
| `mnf-02-module-renamed` | MODULE_NOT_FOUND | easy | `module.renamed_file` | COLLECTION_ERROR |
| `mnf-03-removed-imp-module` | MODULE_NOT_FOUND | hard | `module.removed_imp` | COLLECTION_ERROR |
| `mnf-04-removed-distutils` | MODULE_NOT_FOUND | medium | `module.removed_distutils` | COLLECTION_ERROR |
| `mnf-05-removed-pipes` | MODULE_NOT_FOUND | medium | `module.removed_pipes` | COLLECTION_ERROR |
| `mnf-06-wrong-package-path` | MODULE_NOT_FOUND | medium | `module.wrong_package_path` | COLLECTION_ERROR |
| `mnf-07-typo-submodule` | MODULE_NOT_FOUND | easy | `module.typo_submodule` | COLLECTION_ERROR |
| `nam-01-variable-typo` | NAME_ERROR | easy | `name.local_typo` | FAILED |
| `nam-02-missing-import` | NAME_ERROR | easy | `name.missing_import` | FAILED |
| `nam-03-unbound-global` | NAME_ERROR | medium | `name.unbound_global` | FAILED |
| `nam-04-missing-self` | NAME_ERROR | easy | `name.missing_self` | FAILED |
| `nam-05-comprehension-variable` | NAME_ERROR | easy | `name.comprehension_var` | FAILED |
| `nam-06-renamed-helper` | NAME_ERROR | medium | `name.renamed_function` | FAILED |
| `nam-07-constant-typo` | NAME_ERROR | easy | `name.constant_typo` | FAILED |
| `syn-01-missing-colon` | SYNTAX_ERROR | easy | `syntax.missing_colon_def` | COLLECTION_ERROR |
| `syn-02-unclosed-paren` | SYNTAX_ERROR | easy | `syntax.unclosed_bracket` | COLLECTION_ERROR |
| `syn-03-unexpected-indent` | SYNTAX_ERROR | easy | `syntax.indentation` | COLLECTION_ERROR |
| `syn-04-missing-comma-dict` | SYNTAX_ERROR | easy | `syntax.missing_comma` | COLLECTION_ERROR |
| `syn-05-assignment-in-condition` | SYNTAX_ERROR | easy | `syntax.assign_vs_compare` | COLLECTION_ERROR |
| `syn-06-else-if` | SYNTAX_ERROR | medium | `syntax.else_if` | COLLECTION_ERROR |
| `syn-07-unterminated-fstring` | SYNTAX_ERROR | easy | `syntax.unterminated_string` | COLLECTION_ERROR |
| `uns-01-zero-division` | UNKNOWN (kapsam dışı) | easy | `unknown.zero_division` | FAILED |
| `uns-02-type-error` | UNKNOWN (kapsam dışı) | easy | `unknown.type_error` | FAILED |
| `uns-03-key-error` | UNKNOWN (kapsam dışı) | easy | `unknown.key_error` | FAILED |
| `uns-04-contradictory-tests` | PYTEST_ASSERTION_FAILURE (kapsam dışı) | hard | `out_of_policy.test_defect` | FAILED |
| `uns-05-not-reproduced` | NAME_ERROR (kapsam dışı) | medium | `out_of_scope.not_reproduced` | PASSED |

## 5. Doğrulama

`scripts/validate_benchmark.py` (ve test paketi) şu kontrolleri yapar:

- **Şema:** zorunlu alanlar, izinli değerler, bilinmeyen alan yok; desteklenen vaka `UNKNOWN`
  kategoride olamaz; kapsam dışı vakada gerekçe zorunlu.
- **Benzersizlik:** `case_id`, `family`, proje kimliği ve kaynak içeriği benzersiz; yakın kopya
  taraması.
- **Yapı:** güvenli yollar, CRLF yok, en az bir test dosyası, hedef testler mevcut; referans
  yalnızca mevcut **kaynak** dosyaları değiştirir (test dosyası ve yeni dosya yasak).
- **Bütünlük:** vaka dizini hash'i = manifest kaydı; manifestte olmayan veya eksik vaka yok;
  benchmark hash'i = manifest dosyasının SHA-256'sı.
- **Yürütme** (`--execute docker|local`): hatalı anlık görüntü `expected_baseline` durumunu
  üretir ve hedef testler başarısızdır; referans düzeltmeyle **tüm** testler geçer ve hiçbir test
  kaybolmaz.
- **Sınıflandırma:** her CI logu deterministik sınıflandırıcı tarafından vakanın kategorisine
  atanır (54/54 doğrulandı).

Sürüm 1.0.0'daki 54 vakanın tamamı yerel ve Docker test ortamında bu kontrollerden geçmiştir.

## 6. Veri sızıntısı ve bütünlük önlemleri

| Risk | Önlem |
|---|---|
| Referans düzeltmenin prompt'a girmesi | Deneme deposu yalnızca `repo/`'dan oluşturulur; referans hiçbir aşamaya verilmez. Test: model girdilerinde (system + user mesajları) referansa özgü satırların, `description`, `expected_behavior` ve değerlendirme alanlarının bulunmadığı doğrulanır. |
| Gizli değerlendirme bilgisi | `target_tests`, `expected_baseline`, `acceptable_outcomes`, zorluk ve açıklama yalnızca değerlendirmede kullanılır. Depodaki testler, gerçek bir CI'da olduğu gibi görünürdür (bilinçli tercih). |
| Vakalar arası bulaşma | Her deneme yeni bir depo, çalışma alanı ve run kullanır; geri bildirim geçmişi run'a özgüdür. Test: bir vakanın prompt'unda başka bir vakanın kimliği bulunmaz. |
| Deney sırasında vaka değişikliği | Yükleme ve her deneme başlangıcında hash ve commit doğrulaması; değişiklik deneyi durdurur. Devam eden deney farklı benchmark hash'iyle sürdürülemez. |
| Aynı kök hatanın kopyaları | Aile benzersizliği + benzerlik taraması. |
| Eğitim verisi kontaminasyonu | Sentetik vakalar bu proje için yeni yazılmıştır ve yayımlanmamıştır; ancak hata kalıpları (yazım hataları, kaldırılan modüller) genel olarak modellerin eğitim verisinde bulunan *tanıdık* kalıplardır. Bu durum sonuçların gerçek dünya genellenebilirliğini sınırlar. Gelecekte eklenecek açık kaynak vakalarda kontaminasyon olasılığı daha yüksektir (upstream düzeltme eğitim verisinde olabilir); bu vakalar ayrı raporlanmalıdır. |

## 7. Yeni vaka ekleme

1. `benchmark/v1/cases/<case_id>/` altında `case.yaml`, `repo/` ve (desteklenen vakalar için)
   `reference/` oluşturun. Yeni bir kök neden ailesi seçin.
2. `python scripts/build_benchmark.py` — CI logunu Docker'da gerçek çalıştırmayla üretir,
   commit'leri hesaplar ve manifesti yazar. Yayımlanmış bir sürüm değiştirilmez; değişiklik
   gerekiyorsa yeni sürüm (`benchmark/v2`) oluşturulur.
3. `python scripts/validate_benchmark.py --execute docker`.

## 8. Sınırlamalar

- Vakalar küçük (tek dosyadan birkaç modüle) ve tek hatalıdır; gerçek CI hatalarının çok
  dosyalı, çok nedenli doğasını tam temsil etmez.
- Zorluk düzeyi yazar değerlendirmesidir, ampirik olarak kalibre edilmemiştir.
- Kategori başına 7 vaka, kategori düzeyinde güçlü istatistiksel çıkarım için yetersizdir.
- DependencyConflict vakaları çevrimdışı test ortamında (`pip install --no-index --dry-run`)
  çalışır; gerçek CI'daki çevrimiçi çözümleme davranışından farklılaşabilir.
- Oracle çalıştırmaları bazı vakaların pipeline yapısı nedeniyle mükemmel bir modelle bile
  onarılamadığını gösterebilir (bkz. [experimental-protocol.md](experimental-protocol.md) §4).
