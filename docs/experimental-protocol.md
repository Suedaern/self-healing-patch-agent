# Deney Protokolü

Bu belge Self-Healing Patch Agent'ın değerlendirme protokolünü tanımlar: deney koşulları,
prosedür, tekrarlanabilirlik kayıtları, istatistiksel analiz planı ve geçerlilik tehditleri.
Araştırma soruları: [research-questions.md](research-questions.md); veri kümesi:
[benchmark-dataset.md](benchmark-dataset.md); metrikler: [metrics-definition.md](metrics-definition.md).

> **Durum (FAZ 7A):** altyapı ve veri kümesi hazırdır; büyük ölçekli gerçek LLM deneyleri
> **çalıştırılmamıştır** (ayrı onay gerektirir). Bu belgedeki yalnızca oracle sonuçları ölçülmüştür.

## 1. Sistem ve test ortamı

- **Değerlendirilen sistem:** git commit'i her deneyde kaydedilen pipeline'ın tamamı: log
  alma → deterministik sınıflandırma → bağlam → LLM analizi → patch üretimi → patch
  doğrulama → izole git çalışma alanı → Docker baseline testi → Docker patch testi → ≤ 3 deneme.
- **Test ortamı:** `self-healing-test-runner:py3.13` (Python 3.13, pytest 8.3.4), ağsız,
  root olmayan, kaynak sınırlı Docker konteyneri (FAZ 5). İmaj kimliği ve digest'i kaydedilir.
- **LLM'ler:** yerel Ollama modelleri; model dosyası digest'i `/api/tags`'den kaydedilir.
  **Kurulu olmayan model otomatik indirilmez**; denemeleri `SKIPPED` olarak raporlanır.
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
| `oracle-docker.yaml` (harness doğrulaması) | 1 × 1 × 2 × 1 × 54 | 108 |
| `smoke-oracle.yaml` (yerel duman testi) | 1 × 1 × 2 × 1 × 54 | 108 |

**Süre tahmini (pilot):** FAZ 5'teki sınırlı ölçümlere göre (7B, CPU, 5 senaryo: deneme başına
≈ 50–175 s), 7B için ortalama ≈ 80 s (`single`) / ≈ 120 s (`feedback`), 3B için kabaca yarısı
varsayılırsa: 7B ≈ 18 saat, 3B ≈ 9 saat, toplam **≈ 25–35 saat**. Bu tahmin kaba bir ön
kestirimdir; gerçek süre ilk pilot dilimle (ör. `feedback-ablation-small`) ölçülmelidir.
Deney yarıda kesilebilir ve kaldığı yerden devam ettirilebilir (§5).

## 3. Prosedür

1. **Veri kümesi doğrulaması:** `python scripts/validate_benchmark.py --execute docker`
   (54/54 geçmeli).
2. **Oracle tavanı:** `python scripts/run_benchmark.py --config experiments/configs/oracle-docker.yaml`.
   Referans düzeltme oynatılır; oracle'ın onaramadığı vakalar modelden bağımsız pipeline
   sınırlamalarıdır ve raporda ayrıca belirtilir.
3. **Kuru çalıştırma:** `--dry-run` ile matris boyutu ve yapılandırma hash'i.
4. **Pilot dilim** (onaydan sonra): `feedback-ablation-small.yaml`; süre ve hata oranı ölçülür.
5. **Ana deney** (onaydan sonra): `pilot.yaml`. Deneyler sıralı çalışır (kaynak ölçümlerinin
   birbirini etkilememesi için tek GPU/CPU üzerinde paralellik yok).
6. **Analiz:** `python scripts/analyze_benchmark.py <deney-dizini>` → `metrics.json/csv`,
   `comparisons.json`, `trials.csv/jsonl`, `summary.json`.

## 4. Oracle tavanı (ölçülmüş)

`oracle-docker.yaml` ile ölçüldü (Docker test ortamı, 108 deneme, 2026-11-15; benchmark
`7b50d1f3…`). Oracle, referans düzeltmeyi kusursuz bir modelin çıktısı gibi oynatır; bu nedenle
sonuçlar **pipeline'ın üst sınırıdır**, model başarısı değildir.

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
| `ast-04-reversed-sort`, `ast-06-mutable-default`, `ast-07-format-padding` | Assertion hatasının traceback'i yalnızca test dosyasındadır; bağlam oluşturucu testin import ettiği kaynak modülü bağlama eklemez. Analiz, bağlamda olmayan dosyayı `affected_files`'tan düşürür (`dropped_ungrounded_file`) ve vaka `UNSUPPORTED_BY_MODEL` olur. |
| `dep-06-constraints-file` | Çakışmanın kaynağı `constraints.txt`, CI logunda adıyla geçmez; dosya bağlama girmez ve aynı nedenle düşürülür. |

Bu sınırlama FAZ 7A kapsamında bilinçli olarak **düzeltilmemiştir** (değerlendirilen sistemin
ölçüm sırasında değiştirilmemesi için). Sonuç olarak hiçbir model bu benchmark'ta 0,918'in
üzerinde E2E RSR elde edemez. Model sonuçları hem ham olarak hem de oracle tavanına oranla
raporlanmalıdır. Bağlam oluşturucunun iyileştirilmesi ayrı bir sistem sürümü olarak ele alınmalı
ve oracle tavanı yeniden ölçülmelidir.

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

1. **Betimsel:** her hücre için E2E ve Strict RSR, First-Attempt SR, Wilson %95 güven aralığı,
   başarısızlık taksonomisi, gecikme/token/bellek dağılımları (medyan, P90).
2. **Kümeli belirsizlik:** genel başarı oranı için vakalar üzerinden kümeli bootstrap (2000
   tekrar, sabit tohum) %95 GA — aynı vakanın tekrarları bağımsız sayılmaz.
3. **Eşleştirilmiş karşılaştırmalar** (RQ1–RQ3): yalnızca tek faktörde farklı hücreler; birim =
   (vaka, tekrar). Kesin McNemar testi (uyumsuz çiftler) ve başarı farkının vaka-kümeli bootstrap
   GA'sı. Etki büyüklüğü olarak fark ve uyumsuz çift sayıları raporlanır.
4. **Çoklu karşılaştırma:** her faktör ailesinde Holm–Bonferroni; birincil hipotez RQ2
   (geri bildirim) önceden belirlenmiştir, diğerleri ikincil kabul edilir.
5. **RQ4:** betimsel ödünleşim tablosu ve Pareto sınırı; RQ5: kategori başına betimsel analiz.
6. **Tek tekrar uyarısı:** tek tekrardan güçlü istatistiksel sonuç çıkarılmaz; varsayılan
   protokol, kaynak elverdiğinde her hücre/vaka için üç tekrardır.

**Sınırlamalar:** (i) 49 desteklenen vaka ile küçük–orta farkları saptama gücü sınırlıdır
(ör. %50 civarındaki iki oran arasında ≈ 15 puanlık farkı güvenle saptamak için çok daha fazla
uyumsuz çift gerekir); (ii) McNemar (vaka, tekrar) birimlerini bağımsız varsayar, tekrarlar vaka
içinde korele olduğundan p-değerleri iyimser olabilir — bu yüzden kümeli bootstrap GA birlikte
raporlanır ve yorumda önceliklidir; (iii) çok sayıda karşılaştırma yanlış pozitif riskini
artırır (Holm düzeltmesi); (iv) kategori başına 7 vaka kategori düzeyinde çıkarım için yetersizdir.

## 8. Geçerlilik tehditleri

**İç geçerlilik**
- *Değerlendirme hatası:* başarı test kararıyla belirlenir; testler yetersizse yanlış onarımlar
  `VERIFIED` sayılabilir (testler her davranışı kapsamaz). Baseline karşılaştırması, test silme
  ve atlama durumlarını `REGRESSION` olarak yakalar.
- *Sızıntı:* referans ve değerlendirme meta verisi ajana verilmez (test edilmiştir).
- *Altyapı gürültüsü:* altyapı hataları ayrı sınıflanır; Strict RSR paydasından çıkarılır,
  E2E RSR'de başarısızlık sayılır.
- *Sıralama etkileri:* denemeler sıralı çalışır; model önbelleği (Ollama'da yüklü model)
  gecikmeyi etkileyebilir — ilk deneme "soğuk başlangıç" içerebilir.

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
- Küçük örneklem, çoklu karşılaştırma ve bağımsızlık varsayımı (§7).
- LLM çıktısı sabit tohumla bile tam deterministik değildir.
