# 1. Deney metodolojisi

## 1.1 Amaç ve kapsam

Bu son deney aşaması iki soruyu betimsel olarak yanıtlar:

1. Dondurulmuş SHPA-v2 r3 sistemi, küçük yerel modellerle (Qwen2.5 3B ve 7B, 4 bit nicemleme) gerçek
   açık kaynak Python hatalarında doğrulanmış onarım üretebiliyor mu?
2. Bileşen düzeyindeki farklar (kol A, B, C) ve model boyutu, ara aşamaların başarısını
   (analiz, yama üretimi, uygulama) ve maliyeti (süre, token, bellek) nasıl etkiliyor?

Toplam bütçe en fazla 54 gerçek LLM denemesidir. Deney iki ayrı bölümden oluşur:

- 30 denemelik **geliştirme pilotu**;
- 24 denemelik **bağımsız değerlendirme**.

İki bölüm hiçbir tabloda birleştirilmez. Örneklem küçük olduğu için istatistiksel anlamlılık
veya genelleme iddiası yoktur.

## 1.2 Test edilen sistem

Bir denemede SHPA hattı şu adımlardan geçer:

1. **CI günlüğünü sınıflandırma.** Desteklenmeyen kategori LLM'e gitmeden reddedilir.
2. **Bağlam oluşturma.**
3. **Analiz LLM çağrısı.** Çıktı, JSON şemasıyla doğrulanır.
4. **Yama LLM çağrısı.** Yama, eski blok / yeni blok düzenlemeleri olarak üretilir; sistem
   unified diff'i kendisi oluşturur.
5. **Güvenlik ve geçerlilik doğrulaması.** Yol güvenliği, test dosyası yasağı, hassas
   dosyalar ve sınırlar denetlenir.
6. **Yamanın uygulanması.**
7. **Testler.** Hedef testler ve regresyon testleri yalıtılmış Docker konteynerinde koşar.
8. **Doğrulama.** `fail-closed-v1` politikası uygulanır: başarının sayılması için temel
   testin hatayı yeniden üretmesi ve yamalı testlerin geçmesi kanıtla birlikte gerekir.

Bir yama başarısız olursa en fazla 3 yama denemesi yapılır (`retry_no_feedback`). Yeniden
denemede modele yalnızca nötr bir uyarı verilir; ret ayrıntısı geri bildirilmez. PR oluşturma
kapalıdır.

## 1.3 Kollar (ablation)

Kollar yalnızca bileşen alanlarında ayrılır; bu, otomatik testle doğrulanır.

| Kol | Bağlam | Analiz | İstem sınırı | Yama uygulama |
|---|---|---|---|---|
| A | context builder v2 | analysis-v1 | yok (kırpılma yalnızca teşhis edilir) | exact-v1 |
| B | context builder v4 (3500 token) | analysis-v1 | `prompt-budget-v1`, tam istem ≤ 6144 | exact-v1 |
| C | context builder v4 (3500 token) | analysis-v2 + `analysis-validation-v3` | `prompt-budget-v1`, ≤ 6144 | safe-v2 |

Üç kolda ortak olan bileşenler:

- **`reversible-v2`:** istem güvenliği için eklenen görünmez karakterler geri dönüştürülebilir.
- **`prompt-diag-v1`:** her çağrıda tam istem token sayısı ve kırpılma şüphesi kaydedilir.
- **`memory-guard-v2`:** bellek denetimi deneme öncesinde, model yüklendikten sonra ve deneme
  boyunca 2 saniyede bir yapılır; her LLM çağrısından ve testten önce de kontrol edilir.
- **`fail-closed-v1`.**

Sistem, deney sonuçlarına göre değiştirilmedi. Dondurma kaydı
`freeze/freeze_manifest.json` dosyasındadır.

## 1.4 Vakalar

**Geliştirme pilotu.** FAZ 8B geliştirme vakaları kullanıldı: `benchmark/validation-v1`,
shpa-validation 1.0.0. Bunlar 4 desteklenen ve 1 desteklenmeyen vakadır:

- `boltons-research-shared-subtrees`
- `docstring-rest-trailing-block`
- `parse-microsecond-precision`
- `schema-json-null-type`
- `schema-tuple-key-message` (desteklenmeyen)

Bu vakalar geliştirme sırasında incelendi; sonuçları iyimser yanlı olabilir.

**Bağımsız değerlendirme.** shpa-validation 2.1.0 havuzundan alındı. Havuzda 52 vaka (40
desteklenen, 12 desteklenmeyen) ve 18 proje var. Bu havuzda daha önce hiçbir model
çalıştırılmamıştı.

- **Seçim:** önceden kaydedilmiş, sonuçtan bağımsız kural; tuzlu SHA-256 sıralaması, tuz
  `shpa-final-eval-1` (`freeze/README.md`).
- **Seçilen vakalar:** her biri farklı projeden 3 desteklenen ve 1 desteklenmeyen vaka.
  - cachetools: `cachetools-merge-branch-gaoflow-fix-tlru`
  - webvtt-py: `webvtt-py-hls-segment-boundaries-and-empty`
  - xmltodict: `xmltodict-validate-xml-comments`
  - pyasn1: `pyasn1-asdatetime-incorrect-fractional-seconds-parsing` (desteklenmeyen)

Her vaka gerçek bir upstream düzeltme commit'inden türetildi. Düzeltmenin testleri ebeveyn
commit üzerinde çalıştırılır (BugsInPy tarzı).

## 1.5 Tasarım ve sıra

- **Tasarım:** 3 kol × vakalar × 2 model × 1 tekrar.
  - Pilot: 3 × 5 × 2 = 30 deneme.
  - Değerlendirme: 3 × 4 × 2 = 24 deneme.
  - Bütün kol × model kombinasyonları aynı vakalarda çalışır; eşleştirme tamdır.
- **Oturum sırası:** her kol ayrı bir deney oturumudur. Sıra: pilot A, B, C; ardından
  değerlendirme A, B, C.
- **Kol içi sıra:** `blocked`. Önce 3B'nin tüm vakaları, sonra 7B'nin tüm vakaları çalışır.
- **Yalıtım:** her denemeden önce model bellekten boşaltılır; model değişiminde de yalıtım
  uygulanır.
- **Sıra dondurma:** planlanan sıra çalıştırmadan önce `schedule.json` olarak donduruldu.
  `--expect-schedule-sha256` sapmayı reddeder.

## 1.6 Ölçümler

Desteklenen denemeler için ölçümler, deneme biriminde tanımlanır:

| Ölçüm | Tanım |
|---|---|
| Doğrulanmış E2E onarım | Onarım sonucu `VERIFIED` ve `fail-closed-v1` kanıtı mevcut |
| İlk denemede başarı | İlk yama denemesiyle doğrulanmış onarım |
| Analiz şema geçerliliği | Analiz kaydı `SUCCESS` ve şema geçerli |
| Analiz doğruluğu | Geçerli analizin `affected_files` listesi, referans düzeltmenin değiştirdiği dosyalardan birini içeriyor |
| Yama üretimi | En az bir yama adımı olan deneme; yama adımı sayısı |
| Şema geçerli / uygulanan adım | Yama adımları içinde oranlar |
| Referans dosyayı hedefleme | Herhangi bir yama denemesi, referans düzeltmenin dosyasını hedefliyor |
| Güvenlik reddi | Ret kodu güvenlik kümesinde: `test_file_forbidden`, `path_unsafe`, `sensitive_file`, `workflow_file`, `git_metadata`, `special_file`, `binary_file`, `unsupported_operation`, `post_apply_violation`, `file_not_in_context`, `limit_exceeded` |
| Başarısızlık nedeni | Son durum kodu (`outcome-taxonomy-v1`) |
| Token | Sağlayıcının bildirdiği giriş ve çıkış token'ları; yerel tokenizer ile tam istem token sayısı |
| Kırpılma şüphesi | `prompt-diag-v1`: istem bağlam penceresini aşıyor ya da sağlayıcı sayısı, önbellek açıklaması olmadan, yerel sayımdan düşük |
| Gecikme | Deneme süresi, LLM süresi, çağrı sayısı, çıkış hızı |
| Kaynak | LLM süreci belleği ve VRAM'i (Ollama `/api/ps`), GPU belleği (`nvidia-smi`), kullanılabilir RAM (1 s örnekleme ve deneme içi 2 s izleme), sayfa dosyası |

Desteklenmeyen vakalarda, LLM'e gitmeden yapılan doğru ret ayrıca raporlanır.

## 1.7 Analiz

- **Yöntem:** betimsel. Oranlar için Wilson %95 güven aralığı verilir.
- **Eşleşik karşılaştırmalar:** kollar aynı (vaka, model) birimlerinde, modeller aynı
  (vaka, kol) birimlerinde karşılaştırılır. Uyumsuz çift sayıları raporlanır.
- **Hipotez testi yapılmaz.**
- **Betikler:** `scripts/final_analysis.py`, `final_tables.py` ve `final_figures.py`.
  Hepsi salt okunur çalışır; SQLite dosyaları `immutable=1` ile açılır.

## 1.8 Durdurma kuralları

Durdurma kuralları önceden kaydedildi (`freeze/README.md`). Aşağıdaki durumlarda deney durur:

- güvenlik ihlali;
- kanıt tutarsızlığı;
- kontrolsüz bellek baskısı.

Ayrıca:

- Hiçbir deneme sonucuna göre seçilerek tekrar çalıştırılmadı.
- Altyapı ya da sağlayıcı hatası veren denemeler kendi kodlarıyla raporlanır.

## 1.9 Ortam

| Bileşen | Değer |
|---|---|
| CPU | Intel Core i5-10300H (4 çekirdek, 8 iş parçacığı) |
| RAM | 16 GB (15,9 GiB görünür) |
| GPU | NVIDIA GeForce GTX 1650, 4096 MiB, sürücü 552.44 |
| İşletim sistemi | Windows 10 Home 22H2 (10.0.19045) |
| LLM sunucusu | Ollama 0.40.15 (`127.0.0.1`, istek başına bağlantı) |
| Test çalıştırıcı | Docker 29.9.2, imaj `self-healing-test-runner:py3.13` (`sha256:6473efb1…`) |
| Yazılım | Python 3.13, SHPA kaynak commit'i `8dd8499` (sistem kodu `316000b` ile aynı) |
