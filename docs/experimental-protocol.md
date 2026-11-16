# Deney Protokolü

Bu belge Self-Healing Patch Agent'ın değerlendirme protokolünü tanımlar: deney koşulları,
prosedür, tekrarlanabilirlik kayıtları, istatistiksel analiz planı ve geçerlilik tehditleri.
Araştırma soruları: [research-questions.md](research-questions.md); veri kümesi:
[benchmark-dataset.md](benchmark-dataset.md); metrikler: [metrics-definition.md](metrics-definition.md).

> **Durum (FAZ 7B, Onay C):** oracle ölçümleri (v1 orijinal, v1 doğrulama, v2), 8 denemelik
> gerçek LLM **altyapı smoke testi** (`smoke-llm-1`, §11.1) ve 98 denemelik tek tekrarlı geri
> bildirim ablasyonu (`feedback-ablation-v2-1`, §11.2) tamamlanmıştır. Daha büyük deney matrisleri
> ayrı onay gerektirir.

## 1. Sistem ve test ortamı

- **Değerlendirilen sistem:** git commit'i her deneyde kaydedilen pipeline'ın tamamı: log
  alma → deterministik sınıflandırma → bağlam → LLM analizi → patch üretimi → patch
  doğrulama → izole git çalışma alanı → Docker baseline testi → Docker patch testi → ≤ 3 deneme.
- **Test ortamı:** `self-healing-test-runner:py3.13` (Python 3.13, pytest 8.3.4), ağsız,
  root olmayan, kaynak sınırlı Docker konteyneri (FAZ 5). İmaj kimliği ve digest'i kaydedilir.
- **LLM'ler:** yerel Ollama modelleri; model dosyası digest'i `/api/tags`'den kaydedilir.
  **Kurulu olmayan model otomatik indirilmez**; denemeleri `SKIPPED` olarak raporlanır.
- **Sistem sürümü:** deneylerin değiştirebildiği bileşenler her deneyde kaydedilir
  (`system_version`: `context_builder` v1|v2, `classifier` v1, `patch_prompt`). Farklı sistem
  sürümleri ayrı yapılandırma hash'i ve ayrı deney kimliğiyle ölçülür; sonuçlar birbirinin
  üzerine yazılmaz. Ayrıntı: [architecture.md](architecture.md) §16.
- **Güvenlik:** model tarafından üretilen kod yalnızca Docker'da çalışır. Ana makinede çalışan
  `local` test çalıştırıcısı yalnızca `oracle` (güvenilir referans kodu) koşullarında
  kullanılabilir; yapılandırma doğrulaması başka kullanımları reddeder. GitHub'a bağlanılmaz.

## 2. Deney matrisi

Faktörler (YAML/JSON yapılandırmasından seçilir, her kombinasyon zorunlu değildir):

| Faktör | Düzeyler (varsayılan pilot) |
|---|---|
| Model | `qwen2.5:3b-instruct-q4_K_M`, `qwen2.5:7b-instruct-q4_K_M` (aynı aile, iki boyut) |
| Geri bildirim | `single` (1 deneme), `feedback` (≤ 3 deneme, test geri bildirimi) |
| Patch formatı | `block_replacement`, `unified_diff` |
| Tekrar | 3 (tohum = 42 + tekrar indeksi) |
| Vaka | 54 (49 desteklenen + 5 kapsam dışı) |

Bütün koşullar aynı vaka kimliklerini, anlık görüntü commit'lerini, CI loglarını ve test
ortamını kullanır. Deneme sırası deterministiktir: model → geri bildirim → format → tekrar → vaka.

### Toplam çalıştırma sayısı

$$N = |M| \times |F| \times |P| \times R \times |C| = 2 \times 2 \times 2 \times 3 \times 54 = 1296$$

| Yapılandırma | Formül | Deneme |
|---|---|---|
| `pilot.yaml` (tam protokol) | 2 × 2 × 2 × 3 × 54 | **1296** |
| `feedback-ablation-small.yaml` (RQ2 dilimi) | 1 × 2 × 1 × 1 × 49 | 98 |
| `oracle-docker.yaml` (harness doğrulaması, context v1) | 1 × 1 × 2 × 1 × 54 | 108 |
| `oracle-docker-v2.yaml` (harness doğrulaması, context v2) | 1 × 1 × 2 × 1 × 54 | 108 |
| `smoke-oracle.yaml` (yerel duman testi) | 1 × 1 × 2 × 1 × 54 | 108 |
| `smoke-llm.yaml` (gerçek LLM smoke, Onay B) | 1 × 1 × 1 × 1 × 8 | 8 |
| `feedback-ablation-v2.yaml` (RQ2 dilimi, 3B, context v2, Onay C) | 1 × 2 × 1 × 1 × 49 | 98 |

**Süre tahmini (pilot):** FAZ 5'teki sınırlı ölçümlere göre (7B, CPU, 5 senaryo: deneme başına
≈ 50–175 s), 7B için ortalama ≈ 80 s (`single`) / ≈ 120 s (`feedback`), 3B için kabaca yarısı
varsayılırsa: 7B ≈ 18 saat, 3B ≈ 9 saat, toplam **≈ 25–35 saat**. Bu tahmin kaba bir ön
kestirimdir; gerçek süre ilk pilot dilimle (ör. `feedback-ablation-small`) ölçülmelidir.
Deney yarıda kesilebilir ve kaldığı yerden devam ettirilebilir (§5).

## 3. Prosedür

1. **Veri kümesi doğrulaması:** `python scripts/validate_benchmark.py --execute docker`
   (54/54 geçmeli).
2. **Oracle tavanı (deneyde kullanılacak sistem sürümüyle):**
   `python scripts/run_benchmark.py --config experiments/configs/oracle-docker-v2.yaml`.
   Referans düzeltme oynatılır; oracle'ın onaramadığı vakalar modelden bağımsız pipeline
   sınırlamalarıdır ve raporda ayrıca belirtilir.
3. **Kuru çalıştırma:** `--dry-run` ile matris boyutu, yapılandırma hash'i, sistem sürümü, vaka
   listesi ve modelin kurulu olup olmadığı (indirme yapılmaz).
4. **Gerçek LLM smoke testi** (Onay B): `smoke-llm.yaml`, 8 deneme (§11).
5. **Geri bildirim ablasyonu** (Onay C): `feedback-ablation-v2.yaml`, 98 deneme; süre, zaman
   aşımı ve başarısızlık dağılımı ölçülür.
6. **Ana deney** (ayrı onaydan sonra): `pilot.yaml` (sistem sürümü ana deneyden önce
   sabitlenir). Deneyler sıralı çalışır (kaynak ölçümlerinin birbirini etkilememesi için tek
   GPU/CPU üzerinde paralellik yok).
7. **Analiz:** `python scripts/analyze_benchmark.py <deney-dizini>` → `metrics.json/csv`,
   `comparisons.json`, `trials.csv/jsonl`, `summary.json`; iki deneyin eşleştirilmiş
   karşılaştırması: `python scripts/compare_experiments.py --a <dizin> --b <dizin> --output <dizin>`.

## 4. Oracle tavanı (ölçülmüş)

Oracle, referans düzeltmeyi kusursuz bir modelin çıktısı gibi oynatır; sonuçlar **pipeline'ın
üst sınırıdır**, model başarısı değildir. Üç ölçüm vardır; hepsi aynı benchmark
(`7b50d1f3…`), aynı Docker imajı (`sha256:6473efb1…`), 120 s test zaman aşımı ve aynı
değerlendirme ölçütleriyle yapılmış, `experiments/archive/` altında ayrı ayrı dondurulmuştur:

| Deney kimliği | Sistem sürümü | Git commit | `git_dirty` | Yapılandırma hash'i | E2E RSR (desteklenen, her iki format) |
|---|---|---|---|---|---|
| `oracle-docker-1` (orijinal) | context v1 | `2405dc2` + commit edilmemiş FAZ 7A kodu | **True** | `6cd7688f…` | 45/49 = 0,918 |
| `oracle-docker-v1-confirm` | context v1 | `33e03eb` (`context-v1`) | False | `6cd7688f…` | 45/49 = 0,918 |
| `oracle-docker-v2` | context **v2** | `be79fa8` | False | `0d470d7e…` | **49/49 = 1,000** |

Orijinal ölçüm kirli çalışma ağacında yapıldığı için provenance bilgisi olduğu gibi korunmuş,
temiz commit üzerinde ayrı kimlikli bir doğrulama çalışması yapılmıştır; 108 birimin 108'inde de
sonuç sınıfı aynıdır.

### 4.1 Context builder v1 (FAZ 7A ölçümü, aşağıdaki tablo orijinal çalışmadır)

| Format | E2E RSR (desteklenen) | Strict RSR | Patch Generation / Application | Medyan onarım süresi |
|---|---|---|---|---|
| `block_replacement` | 45/49 = **0,918** | 45/45 = 1,000 | 1,000 / 1,000 | 7,5 s |
| `unified_diff` | 45/49 = **0,918** | 45/45 = 1,000 | 1,000 / 1,000 | 8,2 s |

Genel (vaka-kümeli bootstrap, %95): 0,918 [0,837; 0,980]. Kapsam dışı 5 vakanın 5'i de kabul
edilebilir sonuçla bitti (3 × `UNSUPPORTED_BY_CLASSIFIER`, `MODEL_DECLINED`, `NOT_REPRODUCED`);
yanlış onarım yok.

**Oracle'ın onaramadığı 4 vaka (pipeline sınırlaması, modelden bağımsız):**

| Vaka | Neden |
|---|---|
| `ast-04-reversed-sort`, `ast-06-mutable-default`, `ast-07-format-padding` | Testin import ettiği kaynak modül bağlama girmez; analiz, bağlamda olmayan dosyayı `affected_files`'tan düşürür (`dropped_ungrounded_file`) ve vaka `UNSUPPORTED_BY_MODEL` olur. **Kök neden (FAZ 7B incelemesi):** v1'de import takibi vardır, ancak yalnızca birincil bulgunun dosyası varsa çalışır. pytest'in çok satırlı assertion açıklaması boş bir `E` satırı içerdiğinden sınıflandırıcı tek hatayı iki bulguya böler; birincil seçilen bulgu konumsuzdur, `dosya:satır` ikinci bulgudadır. |
| `dep-06-constraints-file` | Çakışmanın kaynağı `constraints.txt` bağlama girmez ve aynı nedenle düşürülür. **Kök neden:** `requirements.txt` içindeki `-c constraints.txt` include satırı v1'de izlenmez. |

### 4.2 Context builder v2

`oracle-docker-v2` (108 deneme, 2026-11-16, 790 s):

| Format | E2E RSR (desteklenen) | Strict RSR | Medyan / P90 onarım süresi | Kapsam dışı kabul edilebilir |
|---|---|---|---|---|
| `block_replacement` | 49/49 = **1,000** | 49/49 = 1,000 | 7,4 s / 7,9 s | 5/5 |
| `unified_diff` | 49/49 = **1,000** | 49/49 = 1,000 | 7,3 s / 7,4 s | 5/5 |

**Vaka bazında değişen sonuçlar** (v1 doğrulama → v2, her iki formatta aynı;
`experiments/archive/comparison-v1-confirm-vs-v2/`):

| Vaka | v1 | v2 | v2'nin eklediği dosya | Tetiklenen kural |
|---|---|---|---|---|
| `ast-04-reversed-sort` | `UNSUPPORTED_BY_MODEL` | `VERIFIED` | `games/leaderboard.py` | R1 |
| `ast-06-mutable-default` | `UNSUPPORTED_BY_MODEL` | `VERIFIED` | `todo/items.py` | R1 |
| `ast-07-format-padding` | `UNSUPPORTED_BY_MODEL` | `VERIFIED` | `orders.py` | R1 |
| `dep-06-constraints-file` | `UNSUPPORTED_BY_MODEL` | `VERIFIED` | `constraints.txt` | R3 |

Diğer 50 vakada dosya seçimi aynıdır (altın kayıtlarla doğrulandı); yalnızca `dep-04`'te zaten
seçili `requirements-dev.txt` için gerekçe metnine R3 etiketi eklenir. R2 bu benchmark'ta hiçbir
vakada dosya eklemez (birim testleriyle doğrulanmıştır). Kötüleşen vaka yoktur; kapsam dışı
vakaların sonuç sınıfları değişmemiştir. Başarısız kalan desteklenen vaka yoktur.

Eşleştirilmiş analiz (49 vaka, her format için): fark (v2 − v1) +0,082, vaka-kümeli bootstrap %95 GA
[0,020; 0,163]; kesin işaret testi 4 iyileşen / 0 kötüleşen vaka, p = 0,125 (Holm, iki format:
0,25). Oracle deterministik olduğundan bu fark örnekleme değişkenliği değil yapısal bir
değişikliktir; p-değeri yalnızca 4 vakanın ne kadar az kanıt sunduğunu gösterir.

### 4.3 Yorum ve post-hoc uyarısı

- v2 kuralları, v1'de başarısız olan bu dört vaka **incelenerek** tasarlanmıştır; v1 → v2
  iyileşmesi **post-hoc** bir pipeline doğrulamasıdır, bağımsız bir genelleme kanıtı değildir
  (bağımsız doğrulama kümesi gereksinimi: §9).
- Model deneyleri hangi sistem sürümüyle yapılırsa sonuçlar o sürümün tavanıyla raporlanır
  (v1: 0,918; v2: 1,000). v2 ile tavan, mükemmel bir modelin tüm desteklenen vakaları
  onarabileceği düzeydedir.
- Sınıflandırıcı v1 bilinçli olarak değiştirilmemiştir (bağlam değişikliğinin etkisini izole
  etmek için); bölünmüş bulgu sorunu ileride ayrı bir `classifier-v2` çalışmasıdır.

## 5. Tekrarlanabilirlik

Her deney çalışmasının benzersiz bir `experiment_run_id`'si vardır
(`<ad>-<UTC zaman damgası>-<rastgele>`). Deney dizini (`data/benchmarks/<id>/`) şunları içerir:

| Kayıt | İçerik |
|---|---|
| `experiment.db` (`experiment_runs`) | yapılandırmanın kendisi ve SHA-256'sı (çıktı dizini hariç), benchmark adı/sürümü/hash'i, agent git commit'i ve kirli çalışma ağacı bayrağı, başlangıç/bitiş zamanları, devam ettirme zamanları |
| `environment` (aynı kayıt) | Python sürümü ve uygulaması, platform, paket sürümleri, CPU modeli/çekirdek sayısı, toplam RAM, GPU adı ve belleği (`nvidia-smi`) veya `unavailable`, Docker sunucu sürümü, test imajı kimliği/digest'i, Ollama sürümü, prompt sürümleri ve hash'leri, bağlam bütçesi, determinizm notu |
| `benchmark_trials` | her deneme: vaka, model ve **model digest'i**, geri bildirim, deneme limiti, format, tekrar, tohum, temperature, durum, bağlı run, sonuç, süreler, LLM belleği/VRAM, GPU belleği |
| `analysis_records`, `patch_records`, `test_records`, `repair_outcomes` | FAZ 3–5 kayıtları (prompt hash'i, girdi hash'i, model yapılandırması, `num_ctx`, maksimum çıktı token'ı, token sayıları, test ortamı, karşılaştırma) |
| `config.json`, CSV/JSONL dışa aktarımları | yapılandırma kopyası ve analiz çıktıları |
| `environment.system_version` (FAZ 7B) | bağlam oluşturucu, sınıflandırıcı ve patch prompt sürümü |
| `environment.warmup` (FAZ 7B) | model başına ısınma isteği: zaman, durum, soğuk yükleme süresi (`load_ms`), hata kodu |
| `benchmark_trials.llm_metrics` (FAZ 7B) | çağrı başına gecikme, Ollama faz süreleri, token, hata kodu; toplamlar ve LLM zaman aşımı sayısı |

**Yapılandırma hash'inin korunması:** FAZ 7A'dan sonra eklenen alanlar (`context_builder`,
`warmup`) varsayılan değerlerindeyken hash'e katılmaz ve varsayılanları FAZ 7A davranışını
üretir; mevcut yapılandırmaların hash'leri değişmemiştir (ör. `oracle-docker.yaml` =
`6cd7688f…`, testle sabitlenmiştir).

**Dondurulmuş sonuçlar:** tamamlanan oracle ölçümleri `experiments/archive/<deney>/` altında
byte düzeyinde, `SHA256SUMS` ve `PROVENANCE.md` ile saklanır; satır sonu dönüşümü kapalıdır.
Yerel git etiketi `context-v1` (`33e03eb`), v1 sistem sürümünü işaretler.

- **Devam ettirme:** `--resume <experiment_run_id>`; yapılandırma hash'i ve benchmark hash'i
  ilk çalıştırmayla aynı olmalıdır (aksi halde reddedilir). `COMPLETED`, `ERROR` ve `SKIPPED`
  denemeler korunur; çökme nedeniyle `RUNNING` kalanlar yeniden çalıştırılır (`executions`
  sayacı artar, yalnızca son run sayılır). Tamamlanan vakalar `trials.csv`'de açıkça görülür.
- **Determinizm:** sabit tohum ve temperature 0, aynı makine, model dosyası ve Ollama sürümünde
  çoğunlukla tekrarlanabilir çıktı verir; ancak donanım, sürücü, iş parçacığı sayısı, toplu
  işleme ve kütüphane sürümleri arasında **garanti edilmez** (kayan nokta işlemlerinin
  birleşmeli olmaması). Bu nedenle sonuçlar tekrarlar üzerinden raporlanır; `per_repetition`
  tohum stratejisi tekrarlar arası örnekleme değişkenliğini bilinçli olarak ölçer.

## 6. Başarısız ve eksik denemelerin raporlanması

Hiçbir deneme rapordan düşürülmez: `trials.csv` planlanan **her** denemeyi içerir; altyapı
hataları (`HARNESS_ERROR`, `INFRA_ERROR`, `PROVIDER_ERROR`), desteklenmeyen/yeniden üretilemeyen
sonuçlar, modelin vazgeçmesi ve gerçek onarım başarısızlıkları (`FAILED_MAX_ATTEMPTS`) ayrı
sınıflar olarak raporlanır. Atlanan (`SKIPPED`) ve çalışmamış (`NOT_RUN`) denemelerin sayısı her
hücrede yayımlanır.

## 7. İstatistiksel analiz planı

**İstatistiksel birim vakadır; tekrarlar bağımsız vaka kabul edilmez.**

1. **Betimsel:** her hücre için E2E ve Strict RSR, First-Attempt SR, başarısızlık taksonomisi ve
   başarısızlık kodları, zaman aşımı sayaçları (LLM / bağımlılık kurulumu / test),
   gecikme/token/bellek/yükleme süresi dağılımları (medyan, P90). Wilson %95 aralığı deneme
   düzeyindedir; birden fazla tekrarda yalnızca betimseldir.
2. **Vaka düzeyi belirsizlik:** her vakanın başarısı tekrarlarının ortalamasıdır; oran ve %95 GA
   vakalar üzerinden kümeli bootstrap ile (2000 tekrar, sabit tohum) hesaplanır
   (`e2e_rsr_case_level`). Çıkarım bu tahmine dayanır.
3. **Eşleştirilmiş karşılaştırmalar** (RQ1–RQ3 ve sistem sürümleri): yalnızca tek faktörde farklı
   hücreler veya aynı koşuldaki iki deney; eşleştirme (vaka, tekrar) üzerinden, test vaka
   düzeyinde: **kesin işaret testi** (vaka ortalaması hangi koşulda yüksek) ve başarı farkının
   vaka-kümeli bootstrap GA'sı. Deneme düzeyi McNemar yalnızca betimsel olarak raporlanır.
   Etki büyüklüğü olarak fark ve iyileşen/kötüleşen vaka listeleri raporlanır.
4. **Çoklu karşılaştırma:** her faktör ailesinde Holm–Bonferroni; birincil hipotez RQ2
   (geri bildirim) önceden belirlenmiştir, diğerleri ikincil kabul edilir.
5. **RQ4:** betimsel ödünleşim tablosu ve Pareto sınırı; RQ5: kategori başına betimsel analiz.
6. **Tek tekrar uyarısı:** tek tekrardan güçlü istatistiksel sonuç çıkarılmaz; varsayılan
   protokol, kaynak elverdiğinde her hücre/vaka için üç tekrardır.

**Sınırlamalar:** (i) 49 desteklenen vaka ile küçük–orta farkları saptama gücü sınırlıdır
(ör. %50 civarındaki iki oran arasında ≈ 15 puanlık farkı güvenle saptamak için çok daha fazla
uyumsuz vaka gerekir); (ii) vaka düzeyi işaret testi, vaka içindeki kısmi farkları (ör. 3
tekrarın 2'si ile 1'i) yalnızca yönüyle kullanır ve gücü düşüktür — fark ve bootstrap GA
birlikte raporlanır; (iii) çok sayıda karşılaştırma yanlış pozitif riskini artırır (Holm
düzeltmesi); (iv) kategori başına 7 vaka kategori düzeyinde çıkarım için yetersizdir.

## 8. Geçerlilik tehditleri

**İç geçerlilik**
- *Değerlendirme hatası:* başarı test kararıyla belirlenir; testler yetersizse yanlış onarımlar
  `VERIFIED` sayılabilir (testler her davranışı kapsamaz). Baseline karşılaştırması, test silme
  ve atlama durumlarını `REGRESSION` olarak yakalar.
- *Sızıntı:* referans ve değerlendirme meta verisi ajana verilmez (test edilmiştir).
- *Altyapı gürültüsü:* altyapı hataları ayrı sınıflanır; Strict RSR paydasından çıkarılır,
  E2E RSR'de başarısızlık sayılır.
- *Sıralama etkileri:* denemeler sıralı çalışır; model önbelleği (Ollama'da yüklü model)
  gecikmeyi etkileyebilir. FAZ 7B yapılandırmalarında (`warmup: true`) model ilk ölçülen
  denemeden önce bir kez ısıtılır ve soğuk yükleme ayrı kaydedilir; sonradan yeniden yükleme
  (ör. keep-alive süresinin dolması) çağrı başına `load_ms` ile görünür kalır.
- *Benchmark'a aşırı uyum:* context builder v2 kuralları, v1'de başarısız olan dört vaka
  incelenerek tasarlanmıştır; v2'nin aynı benchmark'taki iyileşmesi post-hoc'tur (§4.3, §9).

**Yapı geçerliliği**
- RSR yalnızca "testleri geçiren minimal değişiklik" kavramını ölçer; kod kalitesi, okunabilirlik
  veya bakım kolaylığı ölçülmez.
- Hata kategorileri deterministik sınıflandırıcının kategorileridir.

**Dış geçerlilik**
- Sentetik, küçük ve tek hatalı vakalar gerçek projelerin karmaşıklığını temsil etmez.
- Yalnızca Python/pytest; yalnızca yerel, kuantize edilmiş, tek model ailesi.
- Kontaminasyon: hata kalıpları eğitim verisinde tanıdık olabilir.
- Donanıma bağımlı gecikme ve bellek ölçümleri başka sistemlere doğrudan aktarılamaz.

**Sonuç geçerliliği**
- Küçük örneklem ve çoklu karşılaştırma (§7); çıkarım vaka düzeyindedir.
- LLM çıktısı sabit tohumla bile tam deterministik değildir.

## 9. Bağımsız doğrulama kümesi ve aşırı uyumun önlenmesi

**Neden gerekli:** context builder v2'nin üç kuralı genel pytest/pip semantiğine dayansa da,
v1 oracle ölçümünde başarısız olan dört vaka (`ast-04`, `ast-06`, `ast-07`, `dep-06`)
**incelenerek** tasarlanmıştır. Aynı vakalarda ölçülen iyileşme, kuralların bu vakalara
uydurulmuş olma olasılığını dışlayamaz (geliştirme verisi = değerlendirme verisi). Benchmark'ın
geri kalanında v2'nin hiçbir şeyi bozmaması gerekli ama yeterli değildir: kuralların **daha önce
görülmemiş** vakalarda da işe yaradığı gösterilmelidir. Bu nedenle v1 → v2 iyileşmesi bu
çalışmada yalnızca **post-hoc pipeline doğrulaması** olarak raporlanır; genel bir başarı iddiası
olarak sunulmaz.

**Gelecekteki deneyler için yöntem** (bu aşamada yeni vaka üretilmedi):

1. **Ayrık geliştirme ve doğrulama kümeleri:** pipeline değişikliklerini tasarlarken
   incelenebilecek vakalar (geliştirme) ile yalnızca bir kez, değişiklik dondurulduktan sonra
   değerlendirilen vakalar (doğrulama/held-out) ayrı manifest ve ayrı hash ile tutulur.
2. **Önce dondur, sonra ölç:** doğrulama kümesi, sistem sürümü (git etiketi + yapılandırma
   hash'i) sabitlendikten sonra çalıştırılır; sonuca bakıp kural eklemek yeni bir sistem
   sürümüdür ve yeni (görülmemiş) bir doğrulama kümesi gerektirir.
3. **Bağımsız yazım:** doğrulama vakaları, kuralları tasarlayan kişi bu vakaları görmeden
   yazılır veya gerçek projelerden (lisans, URL ve upstream commit ile) seçilir; vaka şeması
   bunu destekler (`source.kind = open_source`).
4. **Kör inceleme:** başarısız doğrulama vakaları incelenebilir, ancak bunlara dayanan düzeltme
   bir sonraki sürüme ve yeni doğrulama kümesine ertelenir.
5. **Sızıntı kontrolleri doğrulama kümesine de uygulanır:** prompt'larda referansa özgü satır,
   vaka meta verisi veya başka vakaya ait bilgi bulunmaması test edilir; bağlam oluşturucu
   okuma kaydı, yalnızca `repo/` altındaki yolların okunduğunu kanıtlar.
6. **Kontaminasyon:** doğrulama vakaları kamuya açık depolara konmadan önce kullanılır veya
   oluşturulma tarihi kaydedilir; mümkünse model eğitim kesim tarihinden sonraki gerçek
   hatalar tercih edilir.
7. **Raporlama:** geliştirme ve doğrulama kümesi sonuçları ayrı tablolarda verilir; yalnızca
   doğrulama kümesi sonuçları genelleme iddiasında kullanılır.

## 10. Genellenebilirlik sınırları

Sonuçlar sentetik, küçük ve tek hatalı vakalarla, yalnızca Qwen2.5 ailesinin iki kuantize
boyutuyla, yalnızca Python/pytest üzerinde ve tek bir donanımda elde edilir. Başka model
ailelerine, gerçek projelere, başka dillere veya donanımlara genellenemez. Ayrıntılı liste:
[research-questions.md](research-questions.md) → "Genellenebilirlik sınırları".

## 11. Gerçek LLM smoke testi ve ablasyon planı

**Smoke testi (Onay B)** — `smoke-llm.yaml`: `qwen2.5:3b-instruct-q4_K_M`, `feedback` (≤ 3
deneme), `block_replacement`, 1 tekrar, context v2, ısınma açık, Docker test ortamı. Vakalar:
her desteklenen kategoriden bir vaka (`syn-01`, `imp-01`, `mnf-02`, `att-02`, `nam-06`, `ast-05`,
`dep-01`) ve bir kapsam dışı vaka (`uns-02`); v2 tasarımında incelenen dört vaka **dahil
değildir**. Amaç çıkarım değil, gerçek model yolunun uçtan uca çalıştığını görmektir: Ollama
bağlantısı, JSON çıktısı, Docker testleri, zaman aşımı ve kaynak kayıtları.

- **Kabul:** 8/8 deneme yürütülmüş (`COMPLETED` veya kodlu başarısızlık), harness hatası yok,
  `llm_metrics` ve ısınma kaydı dolu, ölçülemeyen değerler `None`/`unavailable`.
- **Tahmini süre:** 3B model 4 GB VRAM'e tamamen sığar. Deneme başına analiz + 1–3 patch çağrısı
  ve Docker testleri (oracle ölçümünde medyan onarım ≈ 8 s) için **≈ 30–120 s**, ısınma ≈ 5–30 s:
  toplam **≈ 5–20 dakika**. Bu, FAZ 5'teki sınırlı ölçümlere ve donanım özelliklerine dayanan bir
  tahmindir; kötü durum üst sınırı (her çağrı 600 s zaman aşımına uğrarsa) saatlerce sürebilir,
  bu durumda deney durdurulup `--resume` ile devam ettirilebilir.

**Geri bildirim ablasyonu (Onay C)** — `feedback-ablation-v2.yaml`: aynı model, `single` ve
`feedback`, 49 desteklenen vaka, 98 deneme. İlk tahmin ≈ 1,5–4 saatti; smoke testinde ölçülen
sürelerle **≈ 45–80 dakika** (nokta tahmini ≈ 65 dakika) olarak güncellendi (§11.1). Tek tekrar olduğu
için vaka düzeyi işaret testi = vakalar üzerinde kesin McNemar; sonuç RQ2 için ön (pilot)
bulgudur. 7B model VRAM'e sığmadığından (≈ 4,7 GB > 4 GB) ablasyonda kullanılmaz; gecikmesi
zaman aşımlarıyla karışabilir.

### 11.1 Smoke testi sonucu (`smoke-llm-1`, altyapı testi — ana deney değildir)

Arşiv ve tam kayıt: `experiments/archive/smoke-llm-1/` (`PROVENANCE.md`, `SHA256SUMS`). Commit
`19b9876`, temiz çalışma ağacı, benchmark `7b50d1f3…`, yapılandırma `1d9c1c63…`, model digest
`357c53fb…`. 8 vaka **istatistiksel genelleme için yetersizdir**.

- **Kabul ölçütleri karşılandı:** 8/8 `COMPLETED`, harness hatası yok, ısınma kaydı dolu (yükleme
  5,6 s), `llm_metrics` tüm LLM denemelerinde dolu; ölçülemeyen değerler `null`.
- **Sonuç:** 2/7 desteklenen vaka onarıldı (`dep-01`, `nam-06`; ikisi de ilk denemede); kapsam
  dışı vaka doğru reddedildi. Patch Generation Rate 17/17, Patch Application Rate 5/17.
- **Baskın başarısızlık:** reddedilen patch'ler (12/17); `block_not_found` 6, `no_op_change` 3,
  `duplicate_patch` 2, `test_file_forbidden` 1. Zaman aşımı ve altyapı hatası yok.
- **Süre:** duvar saati 359 s; desteklenen deneme medyanı 52,9 s (P90 62,5 s); LLM çağrısı
  medyanı 11,4 s (P90 13,9 s); Docker test koşusu ≈ 1,4 s.
- **Ablasyon süresi:** 49 `feedback` denemesi × ≈ 49 s (smoke ortalaması) + 49 `single`
  denemesi × ≈ 30 s (smoke'taki tek denemelik vakaların ortalaması) ≈ 3 850 s ≈ 65 dakika;
  başarı oranı ve vaka uzunluklarına göre ≈ 45–80 dakika.

### 11.2 Geri bildirim ablasyonu sonucu (`feedback-ablation-v2-1`, tek tekrar, pilot)

Arşiv: `experiments/archive/feedback-ablation-v2-1/` (`PROVENANCE.md`, `paired_cases.csv`,
`paired_analysis.json`, `SHA256SUMS`). Commit `aa46a74`, temiz ağaç; 98/98 `COMPLETED`, kesinti
yok. Süre 61,7 dakika (tahmin ≈ 65).

- **Başarı (E2E, 49 vaka):** `single` 14/49 = %28,6; `feedback` 17/49 = %34,7. Fark +6,1 yp,
  vaka bootstrap %95 GA [0,0; 14,3] yp; uyumsuz vakalar 3 : 0, kesin McNemar p = 0,25. Üç
  uyumsuz çiftle ulaşılabilecek en küçük p değeri zaten 0,25'tir.
- **Yorum sınırı:** `feedback` koşulu iki ek deneme hakkına sahiptir; fark geri bildirimin
  bağımsız etkisi değildir. Üç kazanımdan biri (`ast-06`) ilk denemede, koşullar arası
  belirlenimsizlik nedeniyle gelmiştir; ek denemeyle gelen kazanım 2/49'dur.
- **Belirlenimsizlik:** aynı girdiye rağmen 5 analiz ve 3 ilk patch çıktısı koşullar arasında
  farklıdır; `att-02` smoke testinde başarısız, ablasyonda iki koşulda da başarılıdır.
- **Baskın başarısızlık:** `block_not_found` (`single` 13, `feedback` 39 deneme) ve `no_op_change`
  (4 / 16). Başarısız `feedback` denemelerinin 12/32'sinde üç denemede de aynı ret kodu tekrarlandı.
- **Gecikme ölçüm notu:** istemci süresi Ollama süresinden çağrı başına ≈ 2,04 s fazladır; tanı
  ölçümü `localhost` → `::1` (IPv6) bağlantı denemesini işaret eder (bkz. arşiv `PROVENANCE.md`).
