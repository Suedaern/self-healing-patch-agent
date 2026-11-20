# FAZ 8C-2D-1: Sistem hatalarının giderilmesi ve çevrimdışı doğrulama

- **Temel:** commit `458b314` (FAZ 8C-2C kök neden analizi).
- **Yapılmayanlar:** gerçek LLM çağrısı, onarım denemesi, bağımsız benchmark (`shpa-validation`
  2.1.0) üzerinde model çalıştırma, eski arşiv/benchmark/sonuç/errata değişikliği.
- **Doğrulama yöntemi:** sahte LLM, sahte bellek ölçümleri, pilot arşivindeki kayıtlı çıktılar
  ve yerel tokenizer.
- **Düzeltilen ifade:** FAZ 8C-2C §4.1'deki "C/7B boltons'un 3 reddinin tek nedeni U+200B"
  iddiası yanlıştı. Düzeltme: `experiments/errata/shpa-v2-pilot-1-e3/ERRATA-E3.md`; ayrıntı §1.4.

## 1. P0-1: U+200B kaynaklı patch eşleşme hatası

### 1.1 Önceki davranış (`zwsp-v1`)

- **Nerede:** `app/agents/patch_agent.py` → `neutralize_markers`
  (`app/agents/analysis_agent.py`). Patch isteminde gösterilen her dosya gövdesine uygulanır.
- **Nasıl:** her `<<<` → `<​<<`, her `>>>` → `>>​>` (dosya içeriği istem sınırı
  işaretlerini taklit edemesin diye).
- **Ne zaman:** dosyada üç ardışık `<` veya `>` geçtiğinde: doctest, string, yorum, kaydırma
  işleci vb.
- **Sorunlar:**
  - Blok değiştirme biçimi `old_block`'un "karakteri karakterine" kopyalanmasını ister; kopyalanan
    blok dosyada hiç bulunmaz.
  - Kayıplıdır: gerçek bir `>>​>` ile eklenmiş olan ayırt edilemez.
  - Eksiktir: `>>>>>` → `>>​>>>` ve `<<<<` → `<​<<<` hâlâ işaret içerir.
  - `new_block`'a kopyalanan ayırıcı kaynak koda yazılabilir (pilotta A/7B docstring, 1. deneme).
- **Regresyon testleri (önceki davranışı yeniden üretir):**
  - `tests/unit/test_marker_escape.py::test_zwsp_v1_regression_block_copied_from_prompt_never_matches`,
    `::test_zwsp_v1_is_lossy_and_can_leave_markers`;
  - `tests/integration/test_marker_escape_stage.py::test_zwsp_v1_reproduces_the_pilot_rejection`
    (gerçek git çalışma alanı; istemden birebir kopyalayan sahte model → `block_not_found`).

### 1.2 Düzeltme: `reversible-v2` (`app/services/patching/marker_escape.py`)

- **Birebir eşlenebilir kaçış:**
  - Gerçek U+200B ikiye katlanır.
  - Üç veya daha uzun `<`/`>` dizilerinde en fazla ikili gruplar U+200B ile ayrılır.
  - Üçlü dizilerde çıktı `zwsp-v1` ile birebir aynıdır; arşivdeki kayıtlı çıktılar bu sayede doğru
    çözülür.
  - Çıktıda hiçbir zaman `<<<` veya `>>>` yoktur (20 000 rastgele girdiyle sınandı).
- **Konuma bağlı geri çevirme:**
  - Modelin `old_block`'u kaçışlı dosyada tam bir kez geçiyorsa, kaçış haritasıyla orijinal
    konuma eşlenir. Yalnızca sistemin o konuma eklediği ayırıcılar çıkar; gerçek U+200B kalır.
  - Geçmiyorsa konumsuz çözülür: çift U+200B tek gerçek karakterdir; iki aynı köşeli parantez
    arasındaki tek U+200B eklenmiştir; başka her tek U+200B geçersizdir
    (`marker_escape_invalid` ile ret).
  - `new_block` her zaman çözülür.
  - U+200B içermeyen metin değişmez.
- **Sonraki adımlar:**
  - Geri çevirme eşleştirmeden önce yapılır.
  - Ardından uygulama politikası (tekillik, normalleştirmeler, konum), yol/test/sır denetimleri ve
    sözdizimi denetimi değişmeden çalışır; kaynak koda yazılmadan önce.
  - Eşleşme tekil değilse `block_ambiguous` ile reddedilir.
- **Kayıt:** öneri kaydında `marker_escape` alanı (değişiklik başına mod ve çıkarılan ayırıcı
  sayısı); `zwsp-v1` önerileri bayt düzeyinde eskisi gibi serileşir.

### 1.3 Kabul testleri

`tests/unit/test_marker_escape.py` (22 test) ve `tests/integration/test_marker_escape_stage.py`
(2 test):

| Durum | Sonuç |
|---|---|
| Doctest bloğu, istemden birebir kopya | konuma bağlı eşleşir, doğru yere uygulanır, `>>>` geri gelir |
| Gerçek U+200B (kaynakta) | korunur (`LABEL = "a​b"` değişmez) |
| String literal ve yorum içinde `>>>`/`<<<` | doğru geri çevrilir |
| Sahte sınır işareti (`<<<END_UNTRUSTED_FILE ...>>>`) dosyada | etkisizleşir, geri çevrilir |
| Aynı blok iki yerde | `block_ambiguous`; asla başka yere uygulanmaz |
| Sistemin eklemediği tek U+200B | `marker_escape_invalid` |
| Geri çevirme sonrası sözdizimi hatası | `syntax_error_after_patch` (safe-v2) |
| Uçtan uca PatchStage | yalnızca hedef satır değişir; dosyada tek U+200B (gerçek olan) kalır |

### 1.4 Arşivdeki pilot kayıtlarıyla çevrimdışı yeniden uygulama

Değerlendirme yalnızca uygulanabilirliktir; onarım başarısı değildir, test çalıştırılmadı.

- **C/7B boltons, 3 reddedilmiş öneri** (tam bloklar, `patch_diagnostics.jsonl`):
  - `reversible-v2` bütün ayırıcıları kaldırıyor.
  - Ancak model docstring içindeki bir boş satırı da kopyalamamış; bu yüzden `exact-v1` ve
    `safe-v2` öneriyi yine haklı olarak reddediyor (`block_not_found`).
  - O satır doğru kopyalanmış olsaydı öneri `safe-v2` altında uygulanır ve derlenirdi; `zwsp-v1`
    ile birebir doğru bir kopya bile reddedilirdi.
  - **Sonuç:** U+200B zorunlu ama tek olmayan neden; ikinci neden model kaynaklı bir kopyalama
    hatası.
  - **Kaynak hatanın nedeni:** FAZ 8C-2C'deki "tek neden" sonucu 600 karakterde kesilmiş bloklardan
    çıkarılmıştı (Errata E3).
- **A/7B docstring, 1. deneme:**
  - Pilotta uygulanmış ve U+200B bir string sabitine, yani koda yazılmıştı.
  - `reversible-v2` ile ayırıcı `new_block`'tan çıkar; yeni dosyada U+200B yok ve dosya derleniyor.
- **Testler:** `test_archived_c7b_boltons_proposals_offline_replay`,
  `test_archived_a7b_docstring_patch_no_longer_writes_u200b_into_code`.

## 2. P0-2: Sessiz istem kırpılmasının tespiti (`prompt-diag-v1`)

- **Ne değişti:** yalnızca ölçüm. `prompt_diagnostics: true` olduğunda `RecordingProvider` her
  çağrıda şunları kaydeder:
  - gönderilen tam istemin kesin token sayısı (yerel Qwen2 tokenizer, sohbet şablonu dahil);
  - `num_ctx` ve çıktı rezervi (`max_output_tokens`);
  - sağlayıcının bildirdiği işlenen istem sayısı (ayrı alan).
- **Teşhis alanları:** `exceeds_context_window`, `output_reserve_violated`, `provider_count`
  (`equal`, `lower`, `higher`, `missing`), `prompt_cache_possible`, `diagnosis`,
  `prompt_truncation_suspected`.
- **Kurallar:**
  - **Şüphe nedenleri:** kesin sayı `num_ctx`'i aşıyorsa şüphe işaretlenir. Önbellek olasılığı
    yokken sağlayıcı sayısı daha düşükse de şüphe işaretlenir.
  - **Önbellek:** Ollama'nın `prompt_eval_count` değeri önbellekten gelen öneki saymaz. Bu yüzden
    aynı oturumdaki ikinci çağrıda (onarım turu) düşük sayı kırpılma sayılmaz.
  - **Eksik sayı:** sağlayıcı sayısı eksikse bu hiçbir zaman kanıt sayılmaz.
  - **Ayrı tutma:** teşhis model reddi veya analiz sonucuyla eşlenmez.
- **A kolunun davranışı değişmedi:** istem yine kesilmeden gönderilir.
  - Kırpılmayı önleyen yeni bir A davranışı önerilecekse, bu ayrı bir deney sürümü olmalıdır
    (§9.3).
- **Hata durumu:** tokenizer yüklenemezse deneme başlamadan durulur (fail-closed).
- **Kayıt biçimi:** teşhis kapalıyken çağrı kayıtları ve özet anahtarları eskisiyle aynıdır.
- **Doğrulama** (`tests/unit/test_prompt_diagnostics.py`, 13 test):
  - 8 kural durumu;
  - önbellek ve sıfırlama;
  - hata yolu;
  - teşhis kapalıyken kayıt biçiminin değişmemesi;
  - **arşiv:** FAZ 8C-2C'nin ölçtüğü kesin sayılarla yalnızca A/boltons'un iki çağrısı
    `exceeds_context_window` olarak işaretleniyor (8918 > 8192, sağlayıcı 4098). B/C'nin bütün
    çağrıları `consistent`. A/schema (8012) şüpheli değil, ama `output_reserve_violated`.

## 3. P0-3: Bellek koruması (`memory-guard-v2`, `app/benchmark/memory_guard.py`)

### 3.1 Durum makinesi (bir deneme)

```text
deneme öncesi kontrol (v1 kuralı) --düşük--> DURDU (deneme PENDING, hiçbir şey başlamadı)
   | yeterli
[model geçişi + yükleme] -> yükleme sonrası kontrol --düşük--> DURDU (PENDING)
   | yeterli
ÇALIŞIYOR: arka planda örnekleme (monitor_seconds = 2 s; en düşük değer, boşluklar, dönemler)
   |-- her LLM çağrısı / test çalıştırması öncesi: kapı = v1 kuralı, taze ölçüm
   |      düşük --> İPTAL (MemoryPressureAbort; deneme PENDING, yürütme ABORTED_MEMORY,
   |                oturum durur, --resume denemeyi baştan çalıştırır)
   |-- Docker testi sırasında: >= cancel_after_seconds (15 s) süren baskı
   |      --> çalıştırıcının iptal kancası konteyneri öldürür ve kaldırır --> İPTAL
   |-- LLM çağrısı sırasında: KESİLMEZ; düşüş kaydedilir, sonraki kapı karar verir
   v
TAMAMLANDI (memory_monitor özeti denemeyle saklanır; toparlanan düşüşler
            pressure_during_trial = true olarak raporlanır, gizlenmez)
```

- **Eşikler:** 768 MiB, 15 s arayla en fazla 4 yeniden ölçüm. v1'deki ön-kayıtlı değerlerle
  aynıdır ve değişmedi.
- **İptal güvenliği:**
  - **Docker testi:** iptal güvenli. Mevcut `cancel_check` yolu `docker kill` yapar; konteyner ve
    birimler her durumda kaldırılır.
  - **LLM çağrısı:** iptal güvenli değil. HTTP istemcisi eşzamanlı ve iş parçacığı güvenli değil;
    çağrıyı kesmek ancak bağlantıyı izleyici iş parçacığından kapatmakla olur. Ayrıca çağrıyı
    kesmek Ollama'nın tuttuğu model belleğini serbest bırakmaz. Bu yüzden çağrı tamamlanır, durum
    kaydedilir ve sonraki ağır işlem başlatılmaz.
- **Tekillik:**
  - `MemoryPressureAbort` bir `BaseException` türevidir; onarım akışının `except Exception`
    blokları onu deneme sonucuna çeviremez (mevcut `except BaseException` blokları yalnızca
    temizleyip yeniden fırlatır).
  - İptal edilen yürütme hiçbir zaman sonuç olarak kaydedilmez; resume ile her denemenin tam bir
    tamamlanmış yürütmesi olur.
- **Ölçüm aralığı ve boşluklar:** her denemenin `memory_monitor` özetinde şunlar yer alır:
  örnek sayısı, ölçülemeyen örnek, en büyük boşluk (`max_gap_s`), en düşük değer, eşik altı
  dönemler ve kapı kararları.
- **Davranış değişmedi:** `memory-guard-v1` yapılandırmalarının davranışı ve karması aynı
  (r2 kolları dahil).

### 3.2 Testler (sahte bellek ölçümleri; gerçek model yok)

`tests/integration/test_memory_guard_v2.py` (9 test):

| Senaryo | Sonuç |
|---|---|
| Model yüklendikten sonra düşük bellek | deneme başlamadan durur; olay `phase = after_model_load` |
| İkinci LLM çağrısından önce düşüş | iptal: deneme `PENDING`, yürütme `ABORTED_MEMORY`, sonuç yok; resume'dan sonra her deneme tam bir kez `COMPLETED` |
| Test çalıştırmasından önce düşüş | iptal, `phase = test_run:<label>` |
| Docker testi sırasında süren baskı | iptal kancası 10 s'lik baskıdan sonra devreye girer; `test_run_cancelled` ile iptal |
| İzleyicinin gördüğü, sonra toparlanan düşüş | deneme tamamlanır; `pressure_during_trial = true`, en düşük 500 MiB kayıtlı |
| Çökme (süreç ölümü) | deneme `RUNNING` kalır; resume onu bir kez yeniden yürütür |
| İzleyici özeti | boşluk 5 s, ölçülemeyen örnek eşik altı sayılır, dönem sınırları |

FAZ 8C-2C'nin v1 karakterizasyon testleri (`test_memory_guard_audit.py`) değişmeden geçer.

## 4. P1-4: Analiz doğrulamasındaki gereksiz ret (`analysis-validation-v3`)

- **Önceki davranış (`analysis-validation-v2`):**
  - Test dosyasını hedefleyen analizin onarım mesajı "ya da `is_supported=false` yaz" seçeneğini
    sunuyor.
  - Pilotta C/3B, 4 desteklenen vakanın 3'ünde bu çıkışı kullandı.
  - v2 değişmedi; yeniden üretilebilir.
- **v3 (`app/agents/output_models.py`):**
  - Test dosyası hedefleyen veya testi suçlayan analiz yine reddedilir. Ancak onarım mesajı çıkış
    önermez: "Re-read the traceback and the shown production code, name the production file(s)
    and function(s) whose behaviour must change".
  - Her ret gerekçesi deterministik olarak sınıflandırılır (`classify_decline`):
    `code_claimed_unmodifiable`, `insufficient_context`, `outside_repository_code`,
    `policy_or_sensitivity`, `limitation_describes_defect`, `unspecified`.
  - "Depo kodu değiştirilemez" ve "kusurun kendisini tarif eden" gerekçeler geçersizdir.
    Onarım hakkı varsa reddedilir; yoksa analiz geçersiz sayılır ve sınıf `invalid_reason`'a yazılır.
  - Diğer retler kabul edilir ve `decline_reason:<sınıf>` uyarısıyla kaydedilir.
- **Sürümleme:** yapılandırma alanı `analysis_validation: analysis-validation-v3` (yalnızca
  `analysis-v2` istemiyle). İstem metni değişmedi.
- **Doğrulama** (`tests/unit/test_analysis_validation_v3.py`, 11 test; sahte LLM ve pilotun kayıtlı
  çıktıları):
  - C/3B'nin üç kaydında v2 pilot davranışını birebir yeniden üretiyor: onarım mesajında çıkış
    var, ret kabul ediliyor.
  - v3'te onarım mesajında çıkış yok ve kayıtlı geçersiz ret kabul edilmiyor (iki
    `code_claimed_unmodifiable`, bir `limitation_describes_defect`).
  - Gerçek retler (bağlam eksik, ortam, hassasiyet, çelişkili kanıt, belirtilmemiş) korunuyor ve
    hiçbiri desteklenen analiz olarak kabul edilmiyor.
  - Yalnızca test dosyası adlandıran analiz hâlâ reddediliyor.
- **Sınır:** küçük model, yönlendirilmiş onarım turunda da geçerli bir ret gerekçesi
  uydurabilir. Bu ancak gerçek model pilotunda görülür.

## 5. P1-5: Bağlam bütçesinin daha verimli kullanılması (Context Builder v4)

- **v3'teki iki durum:**
  - **parse:** `date_convert` (177–273, düzeltilecek satır 222) çağrı zincirinde 4. derinlikte
    bulunuyor, ama "token budget exhausted" ile tamamen düşürülüyor.
  - **boltons:** `remap` tanım başına 1050 token sınırını aştığı için yalnızca "baş"ıyla
    (1058–1129: imza ve docstring) gösteriliyor; gövde ve önbellek kontrolü (satır 1198) atılıyor.
- **v4 = v3 + kısaltılmış görünüm** (`build_v4`, `condensed-v1`). v3'ün seçimi aynen çalışır;
  ardından üçüncü bir geçiş yapılır:
  - **(a) Yalnızca başı gösterilebilmiş tanım:** başın yerine aynı tanımın kısaltılmış görünümü
    gelir. Bedel, başın kendi bütçesi artı artan bütçedir; başka hiçbir parçanın yeri değişmez.
  - **(b) Bütçe yüzünden düşürülmüş aday:** artan bütçeye sığıyorsa kısaltılmış görünümle eklenir.
- **Kısaltılmış görünümün kuralları:**
  - İmza her zaman korunur.
  - Docstring, yalnızca yorum içeren ve boş satırlar çıkarılır.
  - Hâlâ büyükse, sığan en büyük derinliğe kadar iç içe satırlar tutulur.
  - Yerini aldığı baştaki bütün kod satırları mutlaka korunur. Bu yüzden v4, v3'ün gösterdiği
    hiçbir kod satırını kaybetmez; bu, 71 geliştirme vakasında testle doğrulandı
    (`benchmark/validation-v1` 17, `benchmark/v1` 54).
  - Satır seçimi yalnızca kodun yapısına dayanır; referans düzeltme girdi değildir.
- **Şeffaflık:**
  - Görünüm tek bir `truncated` parça olarak sunulur; atlanan her aralık içerikte
    `... [condensed view: lines a-b omitted] ...` satırıyla işaretlenir.
  - Aynı aralıklar `RepositoryContext.dropped` içinde "condensed view" gerekçesiyle kaydedilir.
  - Analiz doğrulaması ve değerlendirme yalnızca gerçekten gösterilen satırları sayar
    (`shown_line_ranges`; v1–v3 için önceki aralıklarla aynı).
- **Sınırlar korundu:** bağlam bütçesi 3500, tam istem sınırı 6144.
- **v3'ün kendisi** ve ayar özeti değişmedi (golden testler geçer).

### 5.1 Eski/yeni çevrimdışı karşılaştırma

Kayıt: `experiments/context-eval/context-v4-eval-1/`. Değerlendirme aracı bağlam üretilen vakaları
ölçer: `benchmark/validation-v1` 11, `benchmark/v1` 49. Bütçe 3500, yerel tokenizer.

| Ölçüt (validation-v1) | v3 | v4 |
|---|---|---|
| Referans satır kapsamı, analiz (ortalama) | 0,773 | 0,788 |
| Kapsanan referans satırı | 30/36 | 31/36 |
| Yama görünümü kapsamı (ortalama) | 0,803 | 0,818 |
| Tüm referans satırları gösterilen vaka (yama görünümü) | 8 | 9 |
| Bağlam token, kesin (medyan / en yüksek) | 2390 / 2638 | 2390 / 2667 |
| Sığdırma sonrası tam istem, en yüksek (B: analysis-v1 / C: analysis-v2) | 6068 / 5915 | 6068 / 5915 |
| 6144'ü aşan / kritik konum kaybı | 0 / 0 | 0 / 0 |
| Oluşturma süresi medyanı | 30,7 ms | 33,8 ms |

- **boltons:** analiz kapsamı 0,5 → 0,667, yama görünümü 0,833 → 1,0; satır 1198 artık modelde.
- **parse çözülmedi:** `date_convert` için 3500 token'lık bütçede kısaltılmış görünüme de yer
  kalmıyor. Çözüm, bütçe kararını veya çağrı zinciri önceliklendirmesini gerektirir (sonraki
  karar; §9.3).
- **Diğer vakalar:** 71 geliştirme vakasının 70'inde v3 ve v4 parçaları birebir aynı
  (`test_v4_is_identical_to_v3_where_nothing_was_reduced`).

## 6. Yeni bileşen sürümleri

| Bileşen | Önceki | Yeni | Yapılandırma alanı | `system_version` anahtarı |
|---|---|---|---|---|
| Patch istemi işaret kaçışı | zwsp-v1 | **reversible-v2** | `patch_marker_escape` | `patch_marker_escape` |
| İstem teşhisi (ölçüm) | yok | **prompt-diag-v1** | `prompt_diagnostics: true` | `prompt_diagnostics` |
| Bellek koruması | memory-guard-v1 | **memory-guard-v2** | `memory_guard.version` | `memory_guard` |
| Analiz doğrulaması | analysis-validation-v2 | **analysis-validation-v3** | `analysis_validation` | `analysis_validation` |
| Bağlam oluşturucu | v3 | **v4** (condensed-v1) | `context_builder: v4` | `context_builder`, `context_builder_settings` |

- **Varsayılanlar:** yeni alanların varsayılanları eski davranışı birebir üretir. Varsayılanda
  karmaya ve `system_version`'a girmezler.
- **Doğrulanan karmalar:** r2 kolları (`38268bf1…`, `0fbc4460…`, `7a23f000…`), pilot
  (`5b1df892…`, `5fde744d…`, `d95081e5…`) ve FAZ 8B (`a5ecd495…`) aynı kaldı.
- **r2 planı:** `analysis_validation` kol alanı varsayılanda bileşen sözlüğüne girmez; r2 planının
  kayıtlı bileşenleri değişmeden üretilir.

## 7. Güvenlik testleri

- **Doğrulama ve yama güvenliği:** `fail-closed-v1` ve yama güvenliği testleri değişmeden geçer:
  - `tests/integration/test_verification_safety.py`, `test_repair_loop.py`,
    `test_reliability_pipeline.py`, `test_reliability_records.py`, `test_patch_stage.py`;
  - `tests/unit/test_patch_validator.py`, `test_patch_post_apply.py`, `test_patch_properties.py`.
- **İşaret kaçışı:**
  - İstem sınırı işaretleri kaçış sonrasında hiçbir zaman dosya içeriğinde görünmez (rastgele
    sınama).
  - Geri çevirme yalnızca sistemin eklediği ayırıcıları kaldırır.
  - Geçersiz ayırıcı reddedilir; geri çevirme güvenlik ve sözdizimi denetimlerinden önce yapılır.
- **Bellek iptali:** onarım akışının yakalayıp sonuca çeviremeyeceği bir sinyaldir; iptal edilen
  yürütme sonuç sayılmaz.
- **Analiz doğrulaması:** test değişikliği yasağı korunur; desteklenmeyen durumlar desteklenen
  olarak kabul edilmez.

## 8. Yeni deney kollarının fark matrisi

Otomatik denetim: `tests/unit/test_r3_configs.py` (19 test; yeni kayıtların sağlama toplamları dahil). r2 → r3 (`model_dump` alanları):

| Alan | A | B | C |
|---|---|---|---|
| `name`, `description` | değişti | değişti | değişti |
| `patch_marker_escape` | zwsp-v1 → reversible-v2 | aynı | aynı |
| `prompt_diagnostics` | false → true | aynı | aynı |
| `memory_guard` | yalnızca `version` → memory-guard-v2 (eşikler aynı) | aynı | aynı |
| `context_builder` | v2 (aynı) | v3 → **v4** | v3 → **v4** |
| `analysis_validation` | – | – | (v2) → **analysis-validation-v3** |
| Diğer bütün alanlar | aynı | aynı | aynı |

- **Kollar arası farklar (r3):** yalnızca bileşen alanları (`check_arms`).
  - Context builder: A v2, B v4, C v4.
  - Doğrulama: A/B v1, C v3.
  - Uygulama politikası: A/B exact-v1, C safe-v2.
- **r3 pilot yapılandırmaları:** pilotlara aynı farkları uygular; bileşenleri r3 kollarıyla aynıdır.

## 9. r3 deney taslağı ve tahmini maliyet

### 9.1 Dondurulmuş ama çalıştırılmamış planlar

| Plan | Kimlik | Boyut |
|---|---|---|
| Ablation r3 (`experiments/plans/shpa-v2-ablation-r3/`) | `plan_sha256` `987407ee…`; r2 ile aynı tasarım, seed, yuva sırası, benchmark 2.1.0 | 936 deneme |
| Pilot r3 (`experiments/plans/shpa-v2-pilot-r3/`) | sıralar A `4a510cbd…`, B `18b56d5d…`, C `7d0ee96f…` | 30 deneme, 5 geliştirme vakası |

- **Pilot r3 ön kontrolü:** LLM yok; geçti. Kontrol edilenler: yalıtım, sıralar, model özetleri,
  her kolda tokenizer, fail-closed-v1, memory-guard-v2, reversible-v2.

### 9.2 Süre tahmini

Pilotta ölçülen deneme sürelerine dayanır (`cost_estimate_pilot_based.json`). r3 yeni LLM çağrısı
eklemiyor; kapı ölçümleri ve yerel token sayımı milisaniyeler sürüyor.

| Seçenek | Deneme | Merkez (aralık) | 7B payı |
|---|---|---|---|
| Pilot r3 (aynı 5 vaka) | 30 | 2,1 sa (1,6–3,2) | 1,8 sa |
| Genişletilmiş pilot r3 (12 + 5 geliştirme vakası) | 102 | 6,3 sa (4,8–9,5) | 5,4 sa |
| Orta (2.1.0, 1 tekrar) | 312 | 21,1 sa (15,9–31,7) | 18,0 sa |
| Tam ablation r3 (2.1.0, 3 tekrar) | 936 | 63,4 sa (47,6–95,1) | 54,0 sa |

### 9.3 Senin karar vermen gereken noktalar

1. **A kolunda U+200B düzeltmesi:** r3 taslağı düzeltmeyi bütün kollara uygular.
   - **Gerekçe:** kollar yalnızca amaçlanan bileşenlerde ayrılsın; doctest içeren vakalarda
     karşılaştırma bu sistem hatasını ölçmesin.
   - **Alternatif:** A'yı tarihsel `zwsp-v1` ile bırakmak.
2. **A kolunda istem kırpılması:** r3'te yalnızca ölçülüyor. Önleme ancak ayrı bir A sürümüyle
   yapılmalı; örneğin fail-closed istem boyutu reddi, ya da A'ya bütçe vermek ama bu B'ye yaklaşır.
3. **parse vakası:** 3500 token'lık bütçede `date_convert` gösterilemiyor. Seçenekler: bütçeyi
   değiştirmek (6144 tam istem sınırı korunarak) veya çağrı zinciri önceliklendirmesi
   (context builder v5).
4. **Sonraki gerçek LLM adımı:** aynı 30 denemelik pilot r3 (yaklaşık 2,1 saat) ya da 102
   denemelik genişletilmiş pilot (yaklaşık 6,3 saat).

## 10. Test, kapsam ve statik analiz

- **Yeni testler:**
  - `test_marker_escape.py`, `test_marker_escape_stage.py` (24);
  - `test_prompt_diagnostics.py` (13);
  - `test_memory_guard_v2.py` (9);
  - `test_analysis_validation_v3.py` (11);
  - `test_context_builder_v4.py` (145);
  - `test_r3_configs.py` (19).
- **Güncellenen testler:** sürüm listesine v4 eklendiği için iki testteki "bilinmeyen sürüm"
  örneği v4 → v9 yapıldı.
- **L6 testi uyarlandı:** FAZ 8C-2A'daki `test_shpa_components_are_unchanged_since_the_frozen_commit`
  "hiç değişiklik yok" diyordu. Artık `7113650`'den beri değişen bileşen dosyalarının tam olarak
  bu aşamada sürümlenen 10 dosya olduğunu denetliyor. Varsayılan davranışın korunduğunu karma,
  `system_version`, golden ve yeniden üretim testleri doğruluyor.
- **Tüm paket:** 1924 geçti, 5 atlandı, 1 başarısız (yukarıdaki L6 testi; uyarlandıktan sonra
  geçiyor). Paket başladıktan sonra yalnızca test ve belge dosyaları değişti: L6 testi ile sonradan
  eklenen 5 test (`test_marker_escape.py`, `test_r3_configs.py`) ayrıca çalıştırıldı ve geçti.
- **Kapsam:** %95 (`app`). Yeni modüller: `llm_recording.py` %100, `marker_escape.py` %97,
  `memory_guard.py` %96, `output_models.py` %94.
- **ruff format / ruff check / mypy (strict):** temiz.

## 11. Arşiv ve benchmark bütünlüğü

- **Sağlama toplamları:** önceki bütün arşiv, denetim, errata, plan, benchmark seçim ve bağlam
  değerlendirme dizinlerinin sağlama toplamları doğrulandı. Pilot arşivi, FAZ 8C-2C denetimi,
  errata E1/E2, r2 planı ve benchmark'lar değişmedi.
- **Yeni kayıtlar:** `experiments/context-eval/context-v4-eval-1/`,
  `experiments/plans/shpa-v2-ablation-r3/`, `experiments/plans/shpa-v2-pilot-r3/`,
  `experiments/errata/shpa-v2-pilot-1-e3/` (her biri `SHA256SUMS` ile).
