# Deney Protokolü

Bu belge Self-Healing Patch Agent'ın değerlendirme protokolünü tanımlar: deney koşulları,
prosedür, tekrarlanabilirlik kayıtları, istatistiksel analiz planı ve geçerlilik tehditleri.
Araştırma soruları: [research-questions.md](research-questions.md); veri kümesi:
[benchmark-dataset.md](benchmark-dataset.md); metrikler: [metrics-definition.md](metrics-definition.md).

> **Durum (FAZ 7C-1):** tamamlanan çalışmalar:
> - oracle ölçümleri (v1 orijinal, v1 doğrulama, v2);
> - 8 denemelik gerçek LLM **altyapı smoke testi** (`smoke-llm-1`, §11.1);
> - 98 denemelik tek tekrarlı geri bildirim ablasyonu (`feedback-ablation-v2-1`, §11.2);
> - üç koşullu deney altyapısı (§12) ve 42 denemelik pilot (`strategy-pilot-v1-1`, §12.11).
>
> 441 denemelik ana deney **çalıştırılmamıştır** ve ayrı onay gerektirir.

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

## 12. FAZ 7C-0: üç koşullu ve tekrarlı deney tasarımı (hazırlık; çalıştırılmadı)

§11.2'deki ablasyonda `feedback` koşulu hem test geri bildirimini hem de iki ek deneme hakkını
aldığı için fark geri bildirimin etkisine bağlanamıyordu. Bu bölüm, iki etkeni ayırmak için
hazırlanan tasarımı tanımlar. Yapılandırmalar: `experiments/configs/strategy-ablation-v1.yaml`
(ana deney, 441 deneme) ve `experiments/configs/strategy-pilot-v1.yaml` (pilot, 42 deneme).
İkisi de **çalıştırılmamıştır**.

### 12.1 Koşullar ve model girdilerindeki farklar

| Koşul | Patch denemesi | 2. ve sonraki denemelerde modele giden |
|---|---|---|
| A `single` | 1 | — |
| B `retry_no_feedback` | ≤ 3 | Önceden kaydedilmiş nötr bildirim `retry-neutral-v1` |
| C `retry_with_feedback` | ≤ 3 | `patch-v2` geri bildirimi (önceki patch, ret kodu, test sonucu) |

`feedback` adı (FAZ 7B) C ile aynı davranışın eski adıdır. Eski yapılandırmaların hash'i
değişmesin diye geçerli kalır. İkisi aynı deneyde birlikte kullanılamaz.

**Ortak olanlar (A, B, C):**
- Model ve sürüm digest'i, sıcaklık, `num_ctx`, `max_output_tokens`.
- Tekrar başına seed (42, 43, 44; aynı vaka ve tekrarda üç koşulda aynı).
- Context builder v2, `analysis-v1` analiz prompt'u.
- `patch-v2` sistem/görev şablonları ve patch doğrulama politikası.
- Docker imajı, kaynak sınırları, zaman aşımları.
- Temiz çalışma alanı: her deneme taban commit'ten başlar.

**1. deneme:** üç koşulda patch prompt'u **bayt düzeyinde aynıdır** (geri bildirim yuvası
boştur). Bu, test ile doğrulanmıştır. Sonuç: koşullar arasındaki 1. deneme farkları doğrudan
belirlenimsizliği ölçer.

**B ile C arasındaki fark (2. denemeden itibaren):** her iki koşulda da prompt'un aynı yuvası
dolar.
- **C** `patch-v2/feedback.md` başlığını ve güvenilmeyen veri bloğunu alır. Blokta şunlar
  bulunur: atılmış önceki patch diff'i, gerekçe, ret kodu ve ayrıntısı, test durumu, hâlâ
  başarısız testler, hata mesajları ve traceback'ler (≤ 8 000 karakter).
- **B** yalnızca `app/agents/retry_notices/retry-neutral-v1.md` metnini alır.
  - **İçeriği:** bir önceki denemenin kabul edilmediği (modelin yeniden istenmesinden zaten
    çıkarılabilir), önceki denemeler hakkında bilgi verilmediği, dosyaların taban commit olduğu
    ve `patch-v2` başlığındaki genel kurallar (aynı patch'i tekrarlama, testleri zayıflatma,
    güvenli değilse reddet).
  - **Değişkenleri:** yalnızca deneme sayaçları. Başarısızlık türü, ret kodu, test çıktısı veya
    önceki çözüm sızmaz.
  - **Kayıt:** metnin SHA-256 değeri `system_version.retry_notice_sha256` olarak kaydedilir.
  - **Konumu:** bildirim `patch-v2` dizininin dışında tutulur. Böylece `patch-v2` içerik hash'i
    (`785cf041…`) değişmez.

**B–C karşılaştırmasının sınırları:**
- **Prompt uzunluğu:** C'nin prompt'u daha uzundur (FAZ 7B'de geri bildirim 111–1 540
  karakter). Fark prompt değerlendirme süresini ve token sayısını da etkiler.
- **Yinelenen patch riski:** sıcaklık 0 ve sabit seed altında B'nin 2. ve 3. denemelerinin
  prompt'ları yalnızca sayaçlarda farklıdır. Model büyük olasılıkla aynı patch'i üretir; bu
  patch `duplicate_patch` ile reddedilir ve başarılı sayılmaz (politika değişmedi). Yani B,
  "bilgi vermeden yeniden sorma" stratejisini T = 0'da ölçer; ek denemelerin değeri burada
  büyük ölçüde belirlenimsizliğe bağlıdır.
- **Bilgi ile çeşitlilik karışır:** C'de prompt her denemede içeriğe bağlı olarak değişir ve bu
  da çıktıyı farklılaştırır. B–C farkı bu nedenle "bilgi içeriği" ile "prompt
  çeşitliliğinin" toplamıdır.
- **Önerilen ek koşul (bu fazda uygulanmadı):** deneme başına farklı seed veya T > 0 ile
  örnekleme. Ayrı bir tasarım kararıdır.

### 12.2 Tekrarlar, seed ve sıralama

- **Tekrarlar ve seed:** `repetitions` 1–20 arasında ayarlanır (öneri: 3).
  `seed_strategy: per_repetition` ile tekrar r'nin seed'i 42 + r'dir. Tekrarlar bağımsız vaka
  sayılmaz (§12.6).
- **Sıralama:** `order: counterbalanced` (algoritma `counterbalanced-v1`, `order_seed`
  20261116). Her model ve tekrar için şu adımlar uygulanır:
  1. Vaka blokları seed'li olarak karıştırılır.
  2. Her blokta üç koşul art arda çalışır.
  3. Koşul sırası, her permütasyonu eşit sayıda içeren bir havuzdan çekilir. Artan bloklara
     döngüsel (Latin kare) sıralar verilir.
- **Denge:** 49 vaka × 3 tekrarda her koşul her sırada tam **49'ar** kez bulunur (kuru
  çalıştırmada doğrulandı). Tekrarlar sırayla çalışır; böylece yarıda kalan bir deneyde bile
  tamamlanmış tekrarlar dengelidir.
- **Varsayılan ve hash:** varsayılan `blocked` (FAZ 7A sırası). Bu değer yapılandırma
  hash'ine girmez.
- **Planlanan ve gerçek sıra:**
  - Planlanan sıra deney başında `schedule.json`'a yazılır (konum, deneme kimliği, strateji,
    tekrar, vaka, seed). Her denemenin konumu `benchmark_trials.planned_position` alanında
    tutulur.
  - Gerçek sıra `trial_executions` tablosundadır: sıra numarası, oturum (her `--resume` yeni
    oturum), başlangıç/bitiş zamanı, durum, çalıştırma kimliği. Rapor bunu `executions.csv`
    olarak yazar.
- **Isınma ve önbellek:** model ısınması oturum başına kaydedilir (§11).
  - Çağrı başına Ollama `load` süresi yeniden yüklemeleri gösterir.
  - Ollama'nın istem önbelleği (KV cache) doğrudan ölçülmez. Dolaylı göstergeleri çağrı başına
    `prompt_eval` süresi ve token sayısıdır.
  - Dengeli sıra, önbellek ve zamana bağlı kaymanın koşullardan birine yığılmasını önler.
    `strategy_analysis.json` → `order_effects` planlanan sıranın üçte birlik dilimlerine göre
    başarıyı betimsel olarak verir.
- **Aynı girdide farklı çıktı:** her LLM çağrısı için iki hash kaydedilir. Girdi hash'i
  mesajları, şemayı, modeli ve üretim parametrelerini (seed dahil) kapsar; çıktı hash'i
  yanıt metnini. Analiz, birden çok kez görülen girdilerden kaçının farklı çıktı verdiğini
  raporlar (`nondeterminism`). FAZ 7C-0'dan önceki kayıtlarda hash yoktur; bunlar
  "belirlenimci" değil, "ölçülmedi" olarak sayılır.

### 12.3 Yeni kayıt alanları (migration 0009)

**`patch_attempt_diagnostics` tablosu** (`patch-diag-v1`): her patch denemesi için bir satır.
Reddedilen denemeler dahildir. Alanlar:
- Ham model çıktısı. JSON onarım turları varsa tümü sırayla etiketlenir.
- Ayrıştırılmış patch önerisi; yalnızca şemayı geçtiyse bulunur, ham çıktıdan ayrı tutulur.
- Hash'ler:
  - ham çıktı ve ayrıştırılmış öneri için hash'ler **orijinal** metin üzerinden hesaplanır;
  - kanonik diff hash'i, yinelenen patch reddinde bile kaydedilir.
- Ret kodu.
- Modelin gördüğü dosya sürümleri (yol → doğrulanmış içeriğin SHA-256'sı).
- Modele giden değişken geri bildirim:
  - tür: `none`, `test_feedback` veya `neutral_notice`;
  - sürüm: `attempt-feedback-v1` veya `retry-neutral-v1`;
  - metin, hash ve karakter sayısı.

Güvenlik önlemleri:
- **Maskeleme:** saklanan metinler `redact_secrets` ile maskelenir; bir şey maskelendiyse
  `secrets_redacted` alanı bunu gösterir.
- **Boyut sınırları:** ham çıktı 20 000, öneri 40 000, geri bildirim 10 000 karakter.
  Sınırı aşan metin kırpılır, uzunluğu kaydedilir.
- **Yürütme yok:** model metni hiçbir yerde yürütülmez veya pipeline'a geri okunmaz.
- **Davranış değişmedi:** `patch-v2` geri bildirim metni ve doğrulama kuralları aynıdır. Testler
  FAZ 6'dan beri aynı prompt'ları doğrular.
- **Bilinen boşluk:** `llm_output_truncated` durumunda ham metin sağlayıcı katmanında atıldığı
  için saklanmaz.

**Diğer yeni alanlar:**
- `trial_executions` tablosu (§12.2) ve `benchmark_trials.planned_position`.
- `benchmark_trials.feedback` alanının uzunluğu 32 karaktere çıkarıldı.
- Çağrı başına `started_at`, `input_sha256`, `output_sha256` ve `client_overhead_ms`
  (istemci süresi − Ollama `total_duration`). Deneme özetinde `client_overhead_ms` toplamı yer
  alır; kısmi toplam yapılmaz.
- `test_records.cgroup_memory_peak_bytes` ve `cgroup_cpu_usage_usec` (§12.5).

Rapor bu kayıtları `patch_diagnostics.jsonl`, `executions.csv` ve `strategy_analysis.json`
dosyalarına yazar.

### 12.4 Ollama bağlantı gecikmesi (ölçüm: `experiments/measurements/ollama-connection-probe-2026-11-16.json`)

Ölçüm yalnızca `GET /api/version` istekleriyle yapıldı; model çağrısı yoktur. Her satır 10
örnek içerir.

| Adres | Çözümleme sırası | Yeni bağlantı (medyan) | Yeniden kullanılan bağlantı (medyan) |
|---|---|---|---|
| `localhost` (öncesi) | `::1`, `127.0.0.1` | 2 033 ms (2 018–2 071) | 0,7 ms (ilk istek 2 026 ms) |
| `127.0.0.1` (sonrası) | `127.0.0.1` | 1,5 ms (1,1–27,0) | 0,8 ms |

- **Sonuç:** FAZ 7B'deki çağrı başına ≈ 2,04 s fark, her LLM çağrısında yeni bağlantı açılırken
  önce IPv6 `::1`'in denenip IPv4'e düşülmesinden kaynaklanıyor. Ölçülen yeni bağlantı maliyeti
  bu farkla örtüşüyor.
- **Seçilen yöntem:** iki yöntem de yapılandırılabilir.
  - **`ollama_url: http://127.0.0.1:11434`:** yeni yapılandırmalarda kullanılır. En az değişiklik
    budur; her çağrı önceki gibi bağımsızdır.
  - **`llm_connection: persistent`:** isteğe bağlı alternatif; model başına bir HTTP istemcisi
    paylaşılır, oturum sonunda kapatılır.
  - Varsayılan değerler (`localhost` / `per_request`) eski yapılandırmaların hash'ini korur.
- **Deney başına ölçüm:** `connection_probe: true` ile her oturumun başında aynı ölçüm
  `environment.connection_probe` alanına yazılır.
- **Ayrı raporlama:** model süresi (Ollama `total_duration` ve bileşenleri) ile istemci/iletişim
  süresi (`client_overhead_ms`) ayrı raporlanır.
- **Eski kayıtlar:** eski deneylerin gecikme kayıtları değiştirilmedi.

### 12.5 Kaynak ölçümü

- **Önceki durum ve yeni ölçüm:** FAZ 7B'de test konteynerinin CPU/RAM tepe değerleri tüm
  denemelerde `null` idi. `docker stats` örneklemesi 1–2 saniyelik konteynerleri yakalayamıyor.
  - **Alternatif:** pytest rapor eklentisi oturum sonunda konteynerin kendi cgroup v2
    sayaçlarını okur. `memory.peak` (tepe bellek) ve `cpu.stat` → `usage_usec` (toplam CPU
    süresi) okunur.
  - **Ölçülebilirlik:** test imajında ve WSL2 çekirdeğinde (6.18) bu dosyaların okunabildiği
    doğrulandı.
  - **Kapsam:** değerler yalnızca test aşamasını kapsar; kurulum aşaması ayrı bir konteynerdir ve
    kapsanmaz.
  - **Güvenilirlik:** değerler tanısaldır; test edilen kod aynı süreçte çalıştığı için kuramsal
    olarak değiştirilebilir.
  - **Eksik dosya:** dosya yoksa (cgroup v1, başka platform) değer `None` olur, tahmin edilmez.
- **LLM süreci CPU'su:** ölçülmüyor (`unavailable`). Önerilen alternatif: `ollama` sürecinin
  kümülatif CPU süresini (psutil) her çağrının öncesinde ve sonrasında okumak. Yeni bağımlılık
  gerektirdiği için uygulanmadı.
- **VRAM:** VRAM ve model belleği önceki gibi Ollama `/api/ps` ve `nvidia-smi` ile ölçülür;
  araç yoksa `unavailable` yazılır.

### 12.6 Sonuç sınıflandırması (`outcome-taxonomy-v1`)

`app/benchmark/taxonomy.py` saklanan kayıtları değiştirmeden her denemeye ve her patch
denemesine bir kod atar. Bütçesini tüketen bir deneme, **son** denemesinin koduyla etiketlenir;
tüm deneme kodları ayrıca saklanır.

| İstenen sınıf | Kod |
|---|---|
| Modelin onarımdan vazgeçmesi | `model_declined_analysis`, `model_declined_patch` |
| Şema hatası | `schema_invalid_analysis`, `schema_invalid_patch` |
| Geçersiz patch | `invalid_patch` |
| Patch uygulama hatası | `patch_apply_failed` |
| Test başarısızlığı | `test_failure`, `patched_install_failed`, `test_timeout` |
| Çıktı token sınırı | `output_truncated` |
| Ollama sağlayıcı hatası | `provider_error` |
| LLM zaman aşımı | `llm_timeout` |
| Docker / kurulum / test altyapı hatası | `infra_error` |

- **Kodların kapsamı:**
  - `invalid_patch`: politika veya geçerlilik reddi; test dosyası, no-op, yinelenen patch, yol,
    sınır ihlali.
  - `patch_apply_failed`: düzenleme taban dosyaya uygulanamıyor; blok bulunamadı veya belirsiz,
    diff uyuşmazlığı, `git apply`, taban değişti.
  - `test_failure`: patch uygulandı ama testler başarısız veya regresyon var.
- **Ek kodlar:** `verified`, `passed_unverified_baseline`, `not_reproduced`,
  `unsupported_by_classifier`, `harness_error`, `skipped`, `not_run`, `cancelled`.
- **Strict / E2E paydaları değişmedi:**
  - E2E: tüm yürütülen desteklenen denemeler.
  - Strict: onarım sonucu `ELIGIBLE` olan denemeler (VERIFIED, PASSED_UNVERIFIED_BASELINE,
    FAILED_MAX_ATTEMPTS, MODEL_DECLINED).
  - `STRICT_DENOMINATOR` hangi kodların Strict paydasına düştüğünü belgeler.
- **Eski metriklere etkisi:**
  - Sınıflandırma yalnızca yeniden etiketlemedir; başarı sayıları ve paydalar değişmez.
  - Eski tek alanlı `failure_code` korunur; yeni `outcome_code`, `outcome_family` ve
    `attempt_codes` alanları eklenir.
  - Farkın açıklaması: eski koddaki `FAILED_MAX_ATTEMPTS` artık son denemeye göre ayrışır.
    Ayrıca `block_not_found` artık "geçersiz patch" değil "uygulama hatası" ailesindedir.
    Bu nedenle §11.2'deki ret kodu sayımları ile aile sayımları bire bir karşılaştırılmamalıdır.
- **Yeniden analiz:** `feedback-ablation-v2-1` yeni sınıflandırmayla ayrı ve sürümlü olarak
  yeniden analiz edildi: `experiments/reanalysis/feedback-ablation-v2-1/strategy-analysis-v1/`,
  arşivin geçici kopyası üzerinden. Arşiv bayt düzeyinde aynı kaldı; orijinal sonuç (+6,12 yp,
  GA [0; 14,29], p = 0,25; Strict 14/47 ve 17/45) aynen yeniden üretildi.

### 12.7 İstatistiksel analiz planı (önceden kayıtlı; `strategy-analysis-v1`)

1. **Birim:** vaka. Vaka ve koşul başına başarı tekrarlar üzerinden ortalanır (k/r).
   Tekrarlar bağımsız gözlem sayılmaz.
2. **Önceden tanımlı temel karşılaştırmalar:** iki test Holm ile tek aile olarak düzeltilir;
   α = 0,05, çift yönlü.
   - **H1:** B − A, bilgi olmadan ek deneme bütçesinin etkisi.
   - **H2:** C − B, eşit bütçede geri bildirim içeriğinin etkisi.
3. **İkincil (keşifsel):** C − A, FAZ 7B ile karşılaştırılabilirlik için. Düzeltilmemiş ve kendi
   ailesinde Holm ile ayrıca raporlanır.
4. **Etki ve belirsizlik:**
   - **Etki büyüklüğü:** vaka başına farkların ortalaması.
   - **Güven aralığı:** %95 vaka-kümeli bootstrap; vakalar tüm tekrarlarıyla yeniden örneklenir,
     2 000 iterasyon, seed 20260101.
   - **Test:** vaka ortalamaları üzerinde eşleştirilmiş işaret çevirme (permütasyon) testi.
     Sıfır olmayan vaka sayısı 20'ye kadarsa kesin, üzerindeyse sabit seed'li Monte Carlo
     (100 000). Tek tekrarda bu test kesin McNemar'a eşittir (test edildi).
5. **Gecikme ve token:** deneme süresi, LLM çağrısı, giriş/çıkış token sayıları için aynı
   eşleştirilmiş vaka farkı ve bootstrap GA. Model süresi ile istemci süresi ayrı verilir.
6. **Kategoriler:** yalnızca betimsel (kategori başına 7 vaka, çıkarım yok).
7. **Kontroller ve duyarlılık analizleri:**
   - 1. deneme başarısının koşullar arası farkı (prompt'lar aynı, yani belirlenimsizlik).
   - `order_effects`.
   - Post-hoc dört vaka (`ast-04`, `ast-06`, `ast-07`, `dep-06`) hariç tutularak tekrar.
   - Strict ve E2E birlikte.
8. **Eksik veriler:** eksik veya yürütülmemiş denemeler listelenir, sıfırla doldurulmaz. Bir
   karşılaştırma yalnızca iki koşulda da bulunan (vaka, tekrar) birimlerini kullanır.
9. **Ara bakış yok:** deney sırasında sonuçlara göre durdurma veya değişiklik yapılmaz. Altyapı
   kesintisinde `--resume` kullanılır ve olay kaydedilir.

### 12.8 Maliyet tahmini ve pilot

Tahmin, `scripts/estimate_experiment_cost.py` ile `feedback-ablation-v2-1` denemelerinden
hesaplandı (`experiments/measurements/cost-estimate-441-2026-11-16.json`).
- **Kaldırılan gecikme:** "bağlantı düzeltilmiş" varyantta deneme başına ölçülen istemci
  fazlası çıkarılıp çağrı başına 1,5 ms eklendi.
- **B için varsayım:** B hiç çalışmadı. Merkez tahmin olarak C'nin vaka başına süresi alındı.
  Alt sınır: A süresi + C'nin ihtiyaç duyduğu her ek deneme için bir model çağrısı (≈ 8,0 s),
  test koşusu olmadan.

| 49 × 3 × 3 = 441 deneme | A (s/deneme) | B (s/deneme) | C (s/deneme) | Toplam |
|---|---|---|---|---|
| Ölçüldüğü gibi (`localhost`) | 29,5 | 39,2–45,8 | 45,8 | ≈ 4,7–5,0 saat |
| `127.0.0.1` ile | 25,5 | 35,2–39,4 | 39,4 | **≈ 4,1–4,3 saat** |

- **Tahmine dahil olmayanlar:** ısınma (oturum başına ≈ 6 s), rapor yazımı, kesintiler.
- **Belirsizlik:** B, C'den daha sık başarısız olursa tüm denemeleri kullanır. Yinelenen
  patch'ler testsiz reddedildiği için bu durum süreyi çok az artırır.

**Pilot seçenekleri:**
- **Önerilen: `strategy-pilot-v1`.** 14 vaka × 3 koşul × 1 tekrar = **42 deneme**, ≈ 25 dakika.
  - **Vakalar:** her kategoriden 2 vaka, `random.Random(20261116).sample` ile çekildi, önceki
    sonuçlara göre seçilmedi.
  - **Amaç:** B'nin kablolaması, yinelenen patch oranı, tanı kayıtlarının içeriği, cgroup
    değerleri ve süre.
  - **Kapsam dışı:** etki tahmini değildir, ana deneyle birleştirilmez.
- **Alternatif:** 49 × 3 × 1 = 147 deneme (≈ 1,4 saat). Tam kapsamlı ama tek tekrarlı.

### 12.9 Mevcut sonuçlarla uyumluluk

- **Arşivler değişmedi:** `experiments/archive/**` bayt düzeyinde değişmedi (SHA256SUMS testleri).
- **Yapılandırma hash'leri korunuyor:** yeni alanlar varsayılan değerlerindeyken hash'e girmez.
  `feedback-ablation-v2` → `1bdc58b3…`, `smoke-llm` → `1d9c1c63…` (test edildi).
- **Eski veritabanları:** eski deney veritabanları 0008 şemasındadır.
  - Yeni kod onları **yalnızca geçici bir kopya** üzerinde 0009'a yükselterek okur
    (`scripts/reanalyze_archive.py`).
  - Betik önce arşivin tüm SHA256SUMS değerlerini doğrular ve arşiv içine yazmayı reddeder.
- **Sistem sürümü:** `system_version` artık `patch_diagnostics` ve (ilgiliyse)
  `attempt_feedback` / `retry_notice` sürümlerini de içerir. Eski deneylerde kaydedilen sürüm
  bilgisi olduğu gibi kalır.

### 12.10 Bilinen sınırlamalar

- B–C farkı bilgi ile prompt çeşitliliğini birlikte içerir; T = 0'da B'nin ek denemeleri sık sık
  yinelenen patch üretebilir (§12.1).
- Tekrarlar seed'i değiştirir (42/43/44). Seed dışındaki belirlenimsizlik kaynakları (GPU
  çekirdekleri, Ollama önbelleği) kontrol edilemez, yalnızca ölçülür.
- cgroup değerleri yalnızca test aşamasını kapsar ve tanısaldır. LLM süreci CPU'su ölçülmüyor.
- Kesilen (`llm_output_truncated`) çıktıların ham metni saklanmıyor.
- Ana deney ve pilot aynı 49 geliştirme vakasını kullanır. Genelleme için bağımsız doğrulama
  kümesi gerekir: [validation-set-plan.md](validation-set-plan.md).

### 12.11 Pilot sonucu (`strategy-pilot-v1-1`, FAZ 7C-1; betimsel, etki tahmini değildir)

**Kayıt:**
- Arşiv: `experiments/archive/strategy-pilot-v1-1/` (`PROVENANCE.md`, `pilot_cases.csv`,
  `pilot_checks.json`, `SHA256SUMS`).
- Commit `a376f0e`, temiz ağaç; 42/42 `COMPLETED`, kesinti yok.
- Süre 21,5 dakika (tahmin ≈ 25).

**Başarı:**

| Strateji | Başarılı vaka | Başarının geldiği deneme |
|---|---|---|
| A | 1/14 (`att-07`) | 1. deneme |
| B | 2/14 | `syn-02` 1. denemede, `att-07` 2. denemede |
| C | 1/14 (`syn-02`) | 1. deneme |

- Ek denemeyle kazanılan tek vaka B'de `att-07`'dir.

**Yinelenen patch:**
- B: 13 çok denemeli denemenin 6'sında toplam 7 `duplicate_patch`. Bunların 5'inde ham model
  çıktısı önceki denemeninkiyle bayt düzeyinde aynıdır.
- C: 2 denemede toplam 3.

**İzolasyon:**
- B'nin 2. ve 3. deneme prompt'larında yalnızca beklenen nötr bildirim vardır (metin ve hash
  eşleşti). Ret kodu, önceki patch veya test çıktısı yoktur.
- C'nin tanı kaydındaki geri bildirim, prompt'taki metinle ve `feedback_chars` değeriyle eşleşir.
- A'da hiçbir deneme birden fazla patch denemesi yapmadı.

**Prompt önbelleği bulgusu (tasarımı etkiler):**
- Analiz girdisi 14/14 vakada üç stratejide aynıdır. Buna karşın 12 vakada bloğun ilk çağrısı
  farklı, 2. ve 3. çağrı birbirine eş analiz çıktısı üretmiştir ("ABB").
- İlk çağrı istemi tam değerlendirir (`prompt_eval` 2–9,5 s). Sonraki iki çağrı Ollama'nın prompt
  önbelleğinden yararlanır (≈ 20 ms; token sayısı değişmez).
- Bu yüzden ilk patch prompt'u stratejiler arasında yalnızca aynı analiz çıktısını alan çiftlerde
  (18/42 çift) aynıdır. Bu çiftlerin 4'ünde aynı prompt'a farklı patch çıktısı gelmiştir.
- §12.1'deki "1. deneme prompt'u aynıdır" önermesi yalnızca analiz çıktısı aynı olduğunda
  geçerlidir. Analiz çıktısı ise sıcaklık 0'da önbellek durumuna bağlıdır.
- Dengeli sıra bu etkiyi stratejiler arasında dağıtır ama ortadan kaldırmaz.
- Ana deneyden önce ayrı bir karar gerekir. Seçenekler:
  - aynı vakanın koşullarını art arda çalıştırmamak (blokları araya karıştırmak);
  - önbelleği her çağrıda geçersiz kılmak;
  - etkiyi bir kovaryat olarak kaydedip analiz etmek.

**Belirlenimsizlik:** birden çok kez görülen 28 LLM girdisinin 16'sı farklı çıktı vermiştir.

**Ölçümler:**
- **İstemci ek süresi:** çağrı başına ≈ 5 ms (FAZ 7B'de 2 041 ms).
- **cgroup:** 73 test kaydının 60'ında dolu. Eksik 13 kayıt bağımlılık kurulumu başarısız olan
  koşulardır.
- **Tanı kayıtları:** 93 kaydın tamamında ham çıktı, ayrıştırılmış öneri ve dosya hash'leri var.
  Secret eşleşmesi ve boyut kırpması yok.

**441 deneme için güncellenmiş tahmin:**
- Pilot süreleriyle (A 21,1 s, B 30,5 s, C 40,1 s / deneme) ≈ 3,7 saat.
- FAZ 7B verisinden bağlantı düzeltmeli tahmin 4,1–4,3 saattir. Pilot vakaları daha zordur
  (başarı oranı düşük) ve analiz çağrılarının üçte ikisi önbellekten yararlanmıştır.
- Bu nedenle beklenen aralık **≈ 3,7–4,3 saat**.

### 12.12 FAZ 7C-1.5: prompt önbelleği tanısı ve `interleaved` sıralama

**Tanı deneyi:** `experiments/archive/prompt-cache-v1-1/`.
- **Çağrılar:** 24 üretim çağrısı. 21'i önceden kayıtlı; 3'ü ilk sonuçları gördükten sonra
  tasarlanan, ayrıca commit'lenmiş bir takip testi.
- **Prompt'lar:** pilotun analiz prompt'ları. Girdi hash'leri pilotla birebir aynı; referans
  çözüm içermezler.
- **Soğuk sıfırlama:** `keep_alive: 0` ile model boşaltıldı. Ollama 0.40.15 yalnızca önbelleği
  temizleyen bir API sunmuyor; CLI ve ortam değişkenlerinde böyle bir seçenek yok.

**Bulgular (korelasyon; mekanizma ayrıştırılamadı):**
1. **Aynı geçmiş, aynı çıktı.** Aynı girdi ve aynı çağrı geçmişi 24 çağrının tamamında aynı
   çıktıyı verdi; rastgele dalgalanma gözlenmedi.
2. **Geçmiş değişince çıktı değişiyor.** Aynı girdili 85 çağrı çiftinin 53'ünde (%62) çıktı
   farklıdır. Çıktıyı etkileyen geçmiş öğeleri:
   - yükleme sonrası ilk çağrı olup olmaması;
   - ortak sistem prompt'unun ya da tüm önekin önbellekten gelmesi;
   - önbellekteki önekin hangi hesaplamadan geldiği.

   P prompt'u için 4 farklı çıktı gözlendi.
3. **Pilotun açılışı yeniden üretildi.** Boşalt, ısınma, P, P dizisi pilottaki iki çıktıyı
   bayt düzeyinde aynen üretti. Bu sonuç, pilottaki ABB deseninin çağrı geçmişinin belirlenimci
   bir sonucu olduğu hipoteziyle tutarlıdır.
4. **Mekanizma kesin değil.** Olası bir açıklama, farklı önek/yük yollarının farklı sayısal
   hesaplama yollarına (toplu işlem şekli, GPU çekirdeği) yol açmasıdır. Ancak yuva seçimi ve
   `OLLAMA_NUM_PARALLEL` gözlemlenemediği için bu kesin değildir.

**Sıcaklık 0'da seed ve tekrarlar:** sıcaklık 0'da açgözlü çözümleme nedeniyle seed'in çıktıyı
etkilememesi beklenir; ancak bu ölçülmedi. Bu durumda 3 tekrar örnekleme varyansını değil,
çağrı geçmişi varyansını ölçer.

**`interleaved-v1` sıralama:** ana yapılandırmada artık bu sıra kullanılıyor (`order:
interleaved`, `min_case_gap: 3`).
- **Bölüm atama:** her vakanın 9 denemesi (3 strateji × 3 tekrar), Latin kare ile üç bölüme
  (erken / orta / geç) dağıtılır. Her bölümde her vakanın her stratejisi ve her tekrarı tam bir
  kez bulunur. Böylece her strateji ve her tekrar her bölümde tam **49** kez yer alır.
- **Bölüm içi sıra:** bölüm içinde seed'li rastgele sıralama yapılır. Aynı vakanın iki denemesi
  arasında en az 3 başka deneme bulunur; bölüm sınırlarında da. Aynı vaka hiçbir zaman art arda
  gelmez.
- **Plan kontrolü:** `plan_check` 441 kombinasyonun her birinin tam bir kez planlandığını,
  konumların kesintisiz olduğunu ve en küçük vaka aralığını doğrular.
- **Kayıt:** `schedule.json` her deneme için bölümü ve vaka aralığını, ayrıca planın kimliğini
  (`schedule_sha256`) içerir. `--write-plan` planı dondurur, `--expect-schedule-sha256` farklı
  bir planla çalışmayı yazmadan önce reddeder.

**Eski ve yeni sıralamanın farkı:**

| | `blocked` (FAZ 7A/7B) | `counterbalanced-v1` (pilot) | `interleaved-v1` (ana deney önerisi) |
|---|---|---|---|
| Aynı vakanın koşulları | farklı bloklarda | art arda (aynı analiz prompt'u art arda) | en az 3 deneme arayla |
| Tam önbellek isabeti | nadir | sistematik (bloğun 2. ve 3. denemesi) | tasarım gereği yok (aynı prompt art arda gelmez) |
| Strateji dengesi | yok (bloklar sırayla) | blok içi konumda tam | erken / orta / geç dilimde tam |
| Tekrar dengesi | tekrarlar sırayla | tekrarlar sırayla | dilimlerde tam |

**Kalan bağımlılık:** `interleaved` sıra, tam önek isabetini ortadan kaldırır, ama çıktının
çağrı geçmişine bağlılığını kaldırmaz. Analiz çağrısından önceki çağrı ve ortak sistem
prompt'unun önbellekte olup olmaması deneme sırasına bağlıdır.

**Kovaryatlar ve duyarlılık analizi (`strategy-analysis-v2`):** her deneme için şu alanlar
kaydedilir:
- analiz ve ilk patch girdi/çıktı hash'leri;
- analiz çağrısının `prompt_eval` ve `load` süreleri;
- oturum içi çağrı sırası ve aynı girdinin hemen önceki çağrı olup olmadığı.

Analiz şunları raporlar:
- ilk analiz ve ilk patch eşitliği;
- aynı ilk patch girdisinden farklı çıktı sayısı;
- ilk deneme başarısının stratejiler arasında farklı olduğu birimler;
- ilk adımı aynı olan birimlerle sınırlı duyarlılık analizleri;
- tekrarlar arası çıktı farkları;
- çıkarılmış önbellek durumu.

Pilot verisinde bu sayılar elle yapılan sayımlarla birebir tutar: analiz çıktısı 12/14 vakada
farklı; aynı ilk patch girdili 18 çiftin 4'ünde çıktı farklı.

**İsteğe bağlı alternatif (`llm_reset: unload_before_trial`):**
- **Etkisi:** her denemeden önce model boşaltılır, böylece her deneme aynı soğuk durumdan
  başlar. Sıcaklık 0'da 1. deneme stratejiler arasında büyük olasılıkla birebir aynı olur.
- **Dezavantaj:** üç tekrar aynı sonucu verir ve tekrarlar anlamsızlaşır.
- **Maliyet:** deneme başına ≈ +10 s (yükleme ≈ 3–4 s ve daha yavaş ilk değerlendirme).
- **Durum:** uygulanıp test edildi ama ana yapılandırmada kapalı. Seçim ayrı bir karardır.

**Ön doğrulama (sahte LLM, 441 deneme):** `strategy-ablation-v1-oracle-validation.yaml`, ana
yapılandırmanın oracle modeli ve yerel çalıştırıcıyla birebir kopyasıdır.
- **Amaç ve yöntem:** 441 kombinasyonun tamamı, araya bir kesinti ve `--resume` konarak
  yürütüldü. Bu bir araştırma sonucu değildir.
- **Bulunan hata:** ilk denemede yeniden başlatma sonrası 2 denemede harness hatası çıktı.
  - **Neden:** süreç içi sayaç her süreçte 1'den başlıyor; aynı vaka aynı numaraya düşünce
    önceki oturumun anlık görüntü deposu yeniden kullanılıyor ve `git commit` başarısız oluyor.
  - **Düzeltme:** var olan dizinler artık asla yeniden kullanılmıyor. Düzeltme regresyon
    testiyle doğrulandı: test düzeltmeden önce başarısız, sonra başarılı.
  - **Etki:** hata yalnızca devam ettirilen deneyleri etkiler. Önceki gerçek deneylerin hiçbiri
    devam ettirilmediği için sonuçları etkilenmedi.
- **Sonuç:** doğrulama sıfırdan tekrarlandı (§12.12 rapor sonuçları).

### 12.13 Ana deney sonucu (`strategy-ablation-v1-1`, FAZ 7C-2)

**Kayıt:** `experiments/archive/strategy-ablation-v1-1/` (`PROVENANCE.md`, `SHA256SUMS`).
- **Plan ve sıra:** deney, dondurulmuş planla (`schedule_sha256` `28e611b7…`, `llm_reset: none`)
  tek oturumda kesintisiz çalıştı (13 554 s). 441/441 deneme `COMPLETED`; planlanan ve gerçek
  sıra birebir aynı; resume yok.
- **Başarısız çağrılar:** 6 başarısız LLM çağrısının hiçbiri altyapı hatası değildir.
  - 4'ü modelin tekrar döngüsüne girmesiyle oluşan Ollama HTTP 500 hatasıdır ("token repeat
    limit reached").
  - 2'si 2048 token sınırında kesilmiş çıktıdır.
  - Bu denemeler model sonucu olarak sayılır ve yeniden çalıştırılmadı.

**Başarı (vaka birimi; 3 tekrar ortalaması, 49 vaka):**

| Strateji | E2E RSR | Strict RSR | Ortalama süre / deneme |
|---|---|---|---|
| A `single` | 0,299 (44/147) | 0,306 (44/144) | 23,3 s |
| B `retry_no_feedback` | 0,374 (55/147) | 0,382 (55/144) | 31,1 s |
| C `retry_with_feedback` | 0,327 (48/147) | 0,329 (48/146) | 37,7 s |

**Önceden kayıtlı karşılaştırmalar (E2E; vaka kümesi bootstrap %95 GA; işaret çevirme testi;
Holm iki birincil karşılaştırma üzerinde):**
- **B − A:** +0,075, GA [0,020; 0,136], p = 0,027, Holm p = 0,055.
  - B, 8 vakada daha iyi; A, 1 vakada daha iyi.
  - Strict RSR (ek analiz): +0,095, Holm p = 0,047.
- **C − B:** −0,048, GA [−0,116; 0,014], p = 0,221 (Holm aynı).
- **C − A (ikincil):** +0,027, p = 0,629.
- **Sonradan eklenen 4 vaka hariç (45 vaka):** yön değişmiyor. B − A +0,074 (p = 0,047, Holm
  0,094); C − B −0,044 (p = 0,305).

**Belirlenimsizlik (sıcaklık 0, sabit seed):**
- Aynı girdiyle birden çok kez görülen 293 LLM girdisinin 105'i (%36) farklı çıktı verdi.
- Analiz girdisi 147 birimin tamamında stratejiler arasında aynıydı; analiz çıktısı 50 birimde
  farklıydı.
- Aynı ilk patch girdili 340 çiftin 103'ünde çıktı farklıydı.
- Tam önek önbelleği çıkarımı yapılan analiz çağrısı yoktur (0/441). Yani `interleaved`
  sıralama tam isabeti amaçlandığı gibi engelledi; çıktı farkları buna rağmen sürdü.

**Yorum sınırı:** B − A farkının önceden belirlenen düzeltilmiş eşiği (0,05) geçip geçmediği E2E
için sınırdadır (0,055). Fark, ek deneme bütçesinin ve nötr tekrar protokolünün birlikte
etkisidir. Ayrıntılı geri bildirimin (C) nötr tekrara (B) üstünlüğü gözlenmedi. Bu sonuç tek bir
3B model, tek bir benchmark ve tek bir makine için geçerlidir. Ayrıntılar FAZ 7C-2 raporundadır.

**Errata (FAZ 7D-0):** `experiments/errata/strategy-ablation-v1-1/ERRATA.md`.
- **Sessiz yeniden denemeler:** 7 HTTP yeniden denemesi kayıtlarda görünmüyordu. Bunların 3'ü
  C'nin başarılı denemelerindedir.
- **Strict analizleri:** deney sonrasında eklenmiştir; ön kayıtlı değildir.
- **Diğer düzeltmeler:** paydalar, B uzlaştırması, regresyonlar (hepsi `ast-06`'da) ve rapordaki
  etiket düzeltmeleri.
- **Ön kayıtlı E2E sonuçları değişmedi.**

## 13. FAZ 7D: model karşılaştırması

- **Protokol:** `docs/model-comparison-protocol.md` (taslak; tam deney çalıştırılmadı).
- **7B donanım uygunluk pilotu:** `experiments/archive/model-pilot-7b-v1-1/`.
  - 6/6 deneme tamamlandı, LLM hatası yok.
  - 7B'nin bellekteki 5 158 MiB'ının %41,7'si GPU'da.
  - Üretim hızı 5,5 token/s (3B: 51 token/s); deneme süresi 3B'nin yaklaşık 4,75 katı.
  - Sistemde en az 1,3 GiB boş bellek kaldı.
- **FAZ 7D-1 (son hazırlık; tam deney çalıştırılmadı):**
  - Uygulananlar: `model-blocks-v1` sıralaması, model izolasyonu, fiziksel HTTP istek kaydı
    (errata E1 düzeltmesi), önceden kayıtlı bellek koruması ve `model-analysis-v1`.
  - Dondurulmuş plan: `experiments/plans/model-comparison-v1/` (`schedule_sha256` `94e589d5…`).
  - Doğrulama: sahte LLM ile 294/294 (kesinti + resume) ve gerçek modellerle model başına bir
    çağrılık ön kontrol.