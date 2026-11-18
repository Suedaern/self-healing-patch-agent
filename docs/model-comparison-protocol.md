# FAZ 7D: Model karşılaştırma protokolü (3B ve 7B)

**Durum:** FAZ 7D-1 son hazırlık tamamlandı.
- Sıralama (`model-blocks-v1`), model izolasyonu, HTTP istek kaydı, kaynak ölçümü ve bellek
  koruması uygulandı ve test edildi.
- Plan `experiments/plans/model-comparison-v1/` altında donduruldu; analiz planı
  `model-analysis-v1` (§8).
- Tam karşılaştırma (294 deneme) **çalıştırılmadı**; ayrı onay gerekir.

## 1. Araştırma sorusu

**RQ3:** Aynı onarım sistemi, aynı benchmark ve aynı donanım üzerinde Qwen2.5-7B-Instruct,
Qwen2.5-3B-Instruct'a göre ne kadar daha fazla vakayı onarıyor, ve bunun gecikme ile kaynak
maliyeti nedir?

**Ölçülen şey:** model kapasitesi ile bu donanımdaki gerçek dağıtım performansının birleşimi.
İki model aynı donanımda farklı CPU/GPU dağılımlarıyla çalışır (§6). Gecikme ve kaynak
sonuçları yalnızca model kapasitesini değil, bu makinedeki dağıtımı da yansıtır.

## 2. Sabit tutulan koşullar

| Bileşen | Değer (iki modelde aynı) |
|---|---|
| Benchmark | `shpa-bench` 1.0.0 (`7b50d1f3…`), 49 desteklenen vaka; yeni vaka yok |
| Sistem | context builder v2, classifier v1, `analysis-v1` (`0c99ba14…`), `patch-v2` (`785cf041…`), `retry-neutral-v1` (`a767fe3c…`), `patch-diag-v1` |
| Patch | `block_replacement`; aynı şema, yol ve güvenlik doğrulaması, belirsiz blok reddi |
| Test ortamı | Docker `self-healing-test-runner:py3.13` (`sha256:6473efb1…`), test zaman aşımı 120 s |
| Üretim ayarları | temperature 0; seed 42 + tekrar indeksi (iki modelde aynı); `num_ctx` 8192; `max_output_tokens` 2048; zaman aşımı 600 s |
| Sağlayıcı | Ollama 0.40.15, `http://127.0.0.1:11434`, istek başına bağlantı, HTTP yeniden deneme 1 (`llm_max_retries`) |
| Model durumu | `llm_reset: none`; ısınma isteği; bağlantı ölçümü |
| Sohbet şablonu | iki modelde aynı (`/api/show` şablon SHA-256 öneki `eb440283`); Modelfile'da ek parametre yok |

## 3. Model farkları (kayıt altında)

| | 3B | 7B |
|---|---|---|
| Etiket | `qwen2.5:3b-instruct-q4_K_M` | `qwen2.5:7b-instruct-q4_K_M` |
| Digest | `357c53fb659c5076de1d65ccb0b397446227b71a42be9d1603d46168015c9e4b` | `845dbda0ea48ed749caafd9e6037047aa19acfcfd82e704d7ca97d631a0b697e` |
| Parametre | 3 085 938 688 | 7 615 616 512 |
| Dosya boyutu | 1 929 912 432 B | 4 683 087 332 B |
| Mimari | 36 blok, gömme 2048, KV başlığı 2 | 28 blok, gömme 3584, KV başlığı 4 |
| Kuantizasyon | Q4_K_M | Q4_K_M |
| Bellekteki boyut (`/api/ps`, `num_ctx` 8192) | 2 211 MiB, tamamı GPU'da (FAZ 7C-2) | 5 158 MiB, 2 153 MiB'ı GPU'da (%41,7; pilot) |

İki model arasındaki yapılandırma farkı yalnızca `models[].key`, `models[].model` ve
`models[].digest` alanlarıdır (`experiments/configs/model-comparison-v1.yaml`). Beklenen digest
yapılandırmanın bir parçasıdır: kurulu ya da yüklü model farklı digest'e sahipse hiçbir deneme
başlamaz (§9.2).

## 4. Strateji seçimi ve seçim yanlılığı

- **Birincil strateji adayı:** `retry_no_feedback` (B; 3 deneme, nötr tekrar bildirimi).
- **Bu seçim yalnızca FAZ 7C-2'de gözlenen başarıya dayanır.** B, 3B ile en yüksek oranı
  vermiştir (E2E 0,374). Ancak A'ya üstünlüğü Holm sonrası sınırdadır (p 0,055).
- **Seçim yanlılığı riski:**
  1. **Kazananın laneti.** 3B'nin B oranı, birkaç stratejiden en iyisi seçildiği için iyimser
     olabilir. Önlem: 3B, karşılaştırmada **yeniden çalıştırılır**. FAZ 7C-2 sayıları
     karşılaştırmaya girmez; yalnızca tekrarlanabilirlik kontrolü olarak betimsel verilir.
  2. **Dış geçerlilik.** B'nin 3B'deki avantajı 7B'ye taşınmayabilir. Model farkı tek bir
     strateji içinde ölçülür; "en iyi strateji + en iyi model" çıkarımı yapılmaz.
- **İkincil ölçüt: 1. deneme başarısı.** B'nin 1. deneme prompt'u `single` ile birebir aynıdır.
  Bu yüzden 1. deneme başarısı ek maliyet olmadan, strateji seçiminden bağımsız bir model
  kapasitesi ölçüsü sağlar.

## 5. Önceden tanımlanan ölçütler

**Başarı (birim: vaka; vaka içinde 3 tekrarın ortalaması):**
- **Birincil:** E2E RSR farkı (7B − 3B).
- **İkincil:**
  - Strict RSR farkı (`outcome-taxonomy-v1` paydası);
  - 1. deneme başarısı farkı;
  - başarıya kadar deneme sayısı;
  - sonuç kodu dağılımı;
  - patch uygulanma oranı;
  - yinelenen patch oranı;
  - regresyon kayıtları (betimsel, vaka listesiyle).

**Gecikme (ayrı ayrı raporlanır, birbirine karıştırılmaz):**
1. **Model yükleme:** ısınma isteğinin `load_duration` değeri ve her model değişiminden sonraki
   ilk çağrının yüklemesi. Az ölçüm olduğu için betimsel raporlanır.
2. **Sıcak çıkarım (çağrı başına):**
   - `prompt_eval` token/s ve `eval` token/s (`*_count / *_duration`);
   - sağlayıcı toplam süresi;
   - istemci ek yükü.
   - Yükleme sonrası ilk çağrılar ayrıca işaretlenir.
3. **Uçtan uca:** deneme süresi ve onarım süresi (ortalama, medyan, P90), başarılı onarım başına
   süre. Isınma süresi bunlara dahil edilmez.

**Kaynak (aynı araçlarla, iki modelde aynı şekilde ölçülür):**
- `/api/ps` → `size` ve `size_vram`: GPU'daki pay;
- nvidia-smi: GPU belleği ve kullanım oranı (deneme penceresinde tepe ve ortalama);
- `scripts/sample_host_resources.ps1` (1 s aralık; FAZ 7D-1 ön kontrolünde ölçülen medyan aralık
  1,006–1,014 s):
  - `ollama.exe` ve `llama-server.exe` için CPU (meşgul çekirdek sayısı), çalışma kümesi ve özel
    bellek. Ollama 0.40 her yüklemede birkaç kısa ömürlü yardımcı `llama-server` süreci de
    başlatır; özet, pencere içinde sonlanan süreçlerin CPU süresini de sayar;
  - kullanılabilir fiziksel bellek, commit ve commit sınırı;
  - **takas:** sayfa dosyası kullanımı (`Win32_PageFileUsage`) ve diskten sayfa okuma hızı
    (`Memory\Pages Input/sec`);
- test konteyneri: cgroup CPU ve bellek (değişmedi);
- katman dağılımı: Ollama 0.40.15 bunu API'de raporlamaz. Sunucu log'u bu kurulumda
  güncellenmediği için katman sayısı **ölçülemiyor**; GPU payı yalnızca `size_vram / size`
  ile verilir.

**Takas ölçümünün sınırı:** Windows'ta takas sayfa dosyasıdır. Sayfa dosyasının toplam kullanımı
ve diskten sayfa okuma hızı ölçülür; belirli bir sürecin ne kadarının diske atıldığı **ölçülmez**.
`Pages Input/sec` model dosyasının belleğe eşlenerek okunmasını da sayar (ön kontrolde 7B
yüklenirken saniyede 400 bine kadar çıktı). Bu yüzden tek başına takas göstergesi değildir; asıl
takas sinyali sayfa dosyası kullanımındaki artıştır.

**Karşılaştırılabilir kaynak ölçümü planı:**
1. **Örnekleyici:** tüm oturum boyunca 1 s aralıkla çalışır; iki model aynı süreçte ve aynı
   araçla ölçülür.
2. **Boşta referans:** ilk denemeden önce 60 s boşta ölçüm alınır. Model blok sınırlarındaki
   yükleme pencereleri, `model_switches` olaylarının zamanlarıyla ayrıca işaretlenir.
3. **Deneme düzeyi:** `executions.csv` zamanlarıyla deneme penceresi özetleri çıkarılır. Model
   başına medyan ve P90 raporlanır.
4. **3B CPU ölçümü:** 3B'nin LLM süreci CPU'su henüz hiç ölçülmedi (FAZ 7C-2'de örnekleyici
   yoktu). İlk karşılaştırılabilir değer tam deneyde elde edilecek.
5. **Ortam:** arka plan uygulamaları (Docker Desktop, IDE, tarayıcı) iki model için aynı durumda
   tutulur ve başlangıçtaki boş bellek kaydedilir.
6. **Ölçüm maliyeti:** örnekleyicinin kendisi her örnekte bir nvidia-smi çağrısı yapar. Bu ek
   yük iki modelde aynıdır ve raporlanır.

## 6. Donanım ve dağıtım farkı

- **Makine:** NVIDIA GeForce GTX 1650 (4 GiB), 8 mantıksal çekirdek, 15,9 GiB RAM.
- **3B:** tamamı GPU'ya sığar (`size_vram = size`).
- **7B:** yalnızca bir kısmı GPU'ya sığar, kalan katmanlar CPU'da çalışır (§7).
- **Sonuçlar:**
  - **Gecikme ve kaynak:** 7B'nin yavaşlığı hem modelin büyüklüğünden hem de CPU'ya taşan
    katmanlardan gelir. Bu, bu makinedeki gerçek dağıtım maliyetidir; farklı donanıma
    genellenemez.
  - **Başarı:** temel olarak model kapasitesini yansıtır. Ancak karışık CPU/GPU hesaplaması
    sayısal yolu değiştirir (FAZ 7C-1.5'te çıktıların hesaplama geçmişine bağlı olduğu
    gösterildi). Bu etki ayrıştırılamaz.
  - **Sistem belleği:** 7B, makinenin RAM'ini neredeyse doldurur (§7). Diğer uygulamalar
    (Docker Desktop, IDE) sonuçları etkileyebilir. Tam deneyde aynı arka plan uygulamaları
    açık tutulur ve boş bellek kaydedilir.

## 7. 7B donanım uygunluk pilotu (`model-pilot-7b-v1-1`)

**Kayıt:** `experiments/archive/model-pilot-7b-v1-1/`.
- **Kapsam:** 6 vaka × 7B × `retry_no_feedback` × 1 tekrar.
- **Vaka seçimi:** sonuçlardan bağımsız, kategori başına bir vaka; seçim pilottan önce commit
  edildi (`7d1aae6`).
- **Ayarlar:** çalışma sırasında hiçbir model parametresi değiştirilmedi.

**Kararlılık:** 6/6 `COMPLETED`.
- 18 LLM çağrısının hiçbiri başarısız olmadı.
- Zaman aşımı yok, HTTP yeniden denemesi yok, bellek hatası yok.

**Yükleme ve dağılım:**

| | 7B (pilot) | 3B (FAZ 7C-2) |
|---|---|---|
| Isınma yüklemesi (`load_duration`) | 10,4 s (ısınma toplamı 12,1 s) | 4,0 s |
| `/api/ps` bellekteki boyut | 5 158 MiB | 2 211 MiB |
| Bunun GPU'daki kısmı (`size_vram`) | 2 153 MiB (**%41,7**) | 2 211 MiB (%100) |
| nvidia-smi GPU belleği (tepe) | 2 235 / 4 096 MiB | 2 295 MiB |

- **Yükleme ölçümünün sınırı:** yükleme süresi işletim sisteminin dosya önbelleğinden
  etkilenebilir; disk okuması ayrıca ölçülmedi.
- **GPU'ya yerleşim:** Ollama, 7B'nin yalnızca yaklaşık 2,1 GiB'ını GPU'ya yerleştirdi; kalan
  yaklaşık 3 GiB CPU'da çalışıyor.

**Token hızları (çağrı başına medyan; aynı 6 vakada 3B'nin FAZ 7C-2 B denemeleri betimsel
referans):**

| | 7B | 3B | 7B / 3B |
|---|---|---|---|
| Prompt değerlendirme (token/s) | 247 (81–731) | 611 | ≈ 0,40 |
| Üretim (token/s) | **5,5** (4,7–6,1) | **51,2** | ≈ 0,11 |
| Çağrı başına toplam süre (medyan) | 38,5 s (en çok 84,9 s) | 5,6 s | ≈ 6,9 |
| Girdi / çıktı token (medyan) | 1 724 / 193 | 1 762 / 165 | — |

Prompt token hızında bir sınırlama var: `prompt_eval_count`, önbellekten gelen önek token'larını
içermeyebilir. Bu yüzden prompt hızı yaklaşık değerdir; üretim hızı bundan etkilenmez.

**Kaynak (sistem örnekleyicisi, çalıştırıcı yakalandıktan sonraki 763 s):**
- **Ollama CPU:** ortalama **3,49 meşgul çekirdek**; 8 mantıksal çekirdeğin %43,7'si.
  1–5. denemelerde 3,37–3,77 çekirdek.
- **Bellek:**
  - `llama-server` çalışma kümesi tepe 3 567 MiB, özel bellek tepe 6 007 MiB;
  - sistemde kullanılan bellek tepe 14 916 MiB / 16 252 MiB, **en az boş bellek 1 336 MiB**.
- **GPU kullanımı:** ortalama %34,5; GPU büyük ölçüde CPU katmanlarını bekliyor.
- **Ölçüm boşluğu:** 0. denemenin CPU değeri geçersizdir. Örnekleyici, çalıştırıcı sürecini
  başlangıçta kaçırdı ve düzeltildi (arşiv `PROVENANCE.md`).

**Süre:**
- **Deneme başına:** ortalama 143,0 s, medyan 135,3 s, aralık 88,7–220,1 s.
- **3B ile karşılaştırma:** aynı 6 vakada 3B B denemeleri ortalama 30,6 s. Vaka başına
  7B / 3B süre oranı ortalama **4,75** (aralık 2,58–7,72).
- **Pilotun toplam süresi:** 871,6 s.

**Başarı (yalnızca betimsel, çıkarım yapılmaz):** 7B 3/6 (`ast-02`, `syn-03`, `att-04`, hepsi
1. denemede). Aynı vakalarda 3B (FAZ 7C-2, B, 3 tekrar) 5/18 başarılıdır. 7B'nin `ast-02` ve
`syn-03` vakalarında 3B başarısızdı.

**Sonuç:** 7B bu makinede kararlı çalışıyor. Ancak her deneme yaklaşık 4–5 kat daha uzun
sürüyor ve sistem belleği dolmaya yakın (en az 1,3 GiB boş).

## 8. İstatistiksel analiz planı (dondurulmuş: `model-analysis-v1`)

Uygulama `app/benchmark/model_analysis.py` dosyasındadır. Deney bittiğinde rapor yazıcısı
`model_analysis.json` dosyasını üretir. Plan, deney çalıştırılmadan önce bu commit ile
dondurulmuştur.

- **Eşleştirme:** iki model aynı 49 vakada ve aynı 3 tekrarda çalışır (seed 42/43/44, iki modelde
  aynı). Analiz birimi (vaka, tekrar) çiftidir; **çıkarım birimi vakadır**.
- **Tekrarların durumu:** 3 tekrar bağımsız vaka sayılmaz. Her ölçüt önce vaka içinde
  ortalanır, karşılaştırma vaka ortalamalarının farkı üzerinden yapılır.
- **Karşılaştırma:** `qwen2.5-7b − qwen2.5-3b`.
  - Tahmin: vaka farklarının ortalaması.
  - %95 GA: vaka kümesi bootstrap (vakalar tekrarlarıyla birlikte yeniden örneklenir).
  - Test: vaka farkları üzerinde eşleştirilmiş işaret çevirme permütasyon testi. Sıfır olmayan
    vaka sayısı 20 veya altındaysa test kesindir.
  - Fonksiyonlar `strategy-analysis-v2` ile aynıdır.
- **Birincil ölçüt (tek doğrulayıcı test, çoklu karşılaştırma düzeltmesi yok):** E2E RSR.
- **İkincil ölçütler (düzeltmesiz, "ikincil" etiketiyle raporlanır):**
  - Strict RSR: yalnızca iki modelde de Strict paydasına giren birimler;
  - 1. deneme başarısı;
  - ortalama ve medyan onarım süresi, P90 gecikme (onarım ve deneme süresi);
  - token/s: prompt değerlendirme ve üretim, denemenin başarılı çağrıları üzerinden;
  - başarılı onarım başına süre ve token;
  - CPU, RAM ve VRAM tüketimi (§5; örnekleyici ve `/api/ps`).
- **Betimsel raporlananlar:**
  - mantıksal LLM çağrısı sayısı ile fiziksel HTTP istek sayısı ve yeniden denemeler, ayrı
    ayrı (§9.3);
  - model yükleme ve ısınma süreleri (izolasyon olaylarından). Bunlar deneme sürelerine
    karıştırılmaz.
- **Kullanılmayan veri:** FAZ 7C-2'deki 3B sonuçları bu karşılaştırmanın istatistiksel
  örneklemine **girmez**. 3B, aynı deneyde yeniden çalıştırılır. FAZ 7C-2 sayıları en fazla
  betimsel bir tekrarlanabilirlik notu olarak anılır.
- **Eksik denemeler:** çalıştırılmayan veya `ERROR` ile biten birimler listelenir, asla
  doldurulmaz. Karşılaştırma yalnızca iki modelde de bulunan birimleri kullanır.
- **Vaka ve tekrar sayısının gerekçesi:**
  - **Vaka:** 49 desteklenen vakanın tamamı. Yeni benchmark oluşturulmayacağı için gücü artıran
    tek yol budur.
  - **Tekrar:** 3. FAZ 7C-2'de vaka ortalamalarının varyansının yalnızca %5–9'u vaka içi tekrar
    değişkenliğinden geliyor.
    - 1'den 3 tekrara geçiş vaka ortalaması varyansını yaklaşık %15 azaltır.
    - 3'ten 5'e geçiş ancak yaklaşık %4 azaltır, maliyeti ise %67 artırır.
  - **Saptanabilir en küçük fark (α 0,05 iki yönlü, güç 0,80, normal yaklaşım, n = 49):**
    - Vaka farkı SD'si 0,20 ise 0,08; 0,30 ise 0,12; 0,40 ise 0,16.
    - 7B − 3B farkı yaklaşık 0,10–0,15'in altındaysa güvenilir biçimde saptanamayabilir.
- **Matris:** 49 vaka × 2 model × 1 strateji (B) × 3 tekrar = **294 deneme**.

## 9. Deney altyapısı (FAZ 7D-1'de uygulandı)

### 9.1 Sıralama: `model-blocks-v1`

- **Blok düzeni:** 3B → 7B → 7B → 3B → 3B → 7B (`MODEL_BLOCK_PATTERN`).
  - Her blok tek bir modelin tek bir tekrarıdır ve 49 vakanın hepsini bir kez içerir.
  - Bir modelin j. bloğu o modelin j. tekrarıdır.
  - Böylece her (model, vaka, tekrar) birleşimi tam bir blokta yer alır ve her modelin bir
    erken, bir orta, bir geç bloğu olur.
- **Blok içi sıra:** `order_seed` (20261117) ile rastgele belirlenir. Aynı vakanın iki denemesi
  arasında en az 3 başka deneme bulunur; bu kural blok sınırlarında da geçerlidir.
- **Sıra tekrarı yasağı:** aynı modelin ardışık iki bloğunun vaka sırası birebir aynı olamaz;
  aynı çıkarsa sıra yeniden çekilir.
  - Bu kural bir mutasyon testiyle doğrulandı: kural kapatıldığında testler başarısız oluyor.
- **Plan denetimi:** `schedule.json` her deneme için `block` alanını ve `model_block_check`
  denetimini içerir: düzen, blok başına tek model ve tek tekrar, blok başına 49 vaka, blokların
  kesintisiz olması, sıra tekrarı olmaması.
- **Önemli sınırlama:** blok düzeni **tamamen rastgeleleştirilmemiştir**; sabit, ABBA tarzı
  dengelenmiş bir düzendir.
  - Zamana bağlı etkileri (ısınma, arka plan yükü, sürüklenme) azaltır ama **tamamen ortadan
    kaldırmaz**.
  - Model ve blok konumu tam olarak ayrışmaz. Örneğin ilk blok her zaman 3B'dir, son blok her
    zaman 7B'dir.
  - Tekrar indeksi bloğun konumuyla birlikte değişir. Tekrarlar yalnızca seed'leriyle ayrıştığı
    için bu kabul edildi.

### 9.2 Model izolasyonu (`model_isolation: true`)

**Her model değişiminde ve her yürütme oturumunun başında (resume dahil):**
1. Ollama'da yüklü tüm modeller boşaltılır (`keep_alive: 0`) ve `/api/ps`'in boş olduğu
   doğrulanır.
2. Bir sonraki modelin kurulu digest'i (`/api/tags`), yapılandırmadaki digest ile
   karşılaştırılır. Model kurulu değilse ya da digest farklıysa deneme başlamaz. Model asla
   otomatik indirilmez.
3. Model, ısınma isteğiyle yüklenir. Yükleme süresi ve ısınma gecikmesi ayrı kaydedilir.
4. Yalnızca bu modelin, bu digest ile yüklü olduğu doğrulanır.
5. Bellek ve GPU belleği boşaltmadan sonra ve yüklemeden sonra kaydedilir
   (`model_switches` olayı).

**Her denemeden önce:**
- Başka bir modelin yüklü olmadığı kontrol edilir. Beklenen model yüklüyse digest'i de kontrol
  edilir.
- Model süresi dolduğu için boşalmışsa bu kaydedilir; çağrının `load` süresinde yeniden yükleme
  görünür.

**İhlal durumunda:** ihlal, deneme başlamadan yakalanır; deney durur (`stop_reason:
model_isolation`, çıkış kodu 3) ve `--resume` ile devam ettirilebilir.

**Blok içinde:** model kasıtlı olarak boşaltılmaz.

**Ön kontrol bulgusu:** `/api/ps` modeli listeden düşürdükten hemen sonra ana çalıştırıcı süreç
bir sonraki örnekte kaybolur ve boş bellek geri gelir. Yani modeller arasında bellek çakışması
gözlenmedi.

### 9.3 HTTP istek kaydı (FAZ 7C-2 errata E1 düzeltmesi)

- **Kaydedilenler:** her fiziksel HTTP isteği için istek kimliği, bağlı olduğu mantıksal
  çağrının kimliği (`call_id`), deneme numarası, HTTP durum kodu, başlangıç ve bitiş zamanı,
  gerçek süre, sonuç ya da hata kodu, yeniden deneme nedeni ve bekleme süresi, sağlayıcının
  bildirdiği token sayıları.
- **Nerede:** `llm_metrics.per_call[i].http_attempts`.
- **Deneme özeti:** mantıksal çağrı sayısı (`calls`), fiziksel istek sayısı (`http_requests`),
  yeniden denemeler (`http_retries`) ve yeniden denendikten sonra başarılı olan çağrılar
  (`calls_retried_then_ok`).
- **Yeniden deneme politikası değişmedi:** bağlantı hatası, 429 ve 5xx için 1 yeniden deneme,
  1 s bekleme; zaman aşımları yeniden denenmez. Testler politikanın aynı kaldığını doğrular.
- **Gözlemcinin güvenliği:** kayıt gözlemcisindeki bir hata çağrının sonucunu değiştirmez.

### 9.4 Bellek koruması (`memory_guard`; eşikler önceden kayıtlı)

| Parametre | Değer |
|---|---|
| `min_available_mib` | 768 |
| `recheck_seconds` | 15 |
| `rechecks` | 4 (yani en çok 60 s bekleme) |

**Kural:**
- Her denemeden önce kullanılabilir fiziksel bellek okunur (`GlobalMemoryStatusEx`).
- 768 MiB'ın altındaysa 15 s arayla 4 kez daha okunur. Hiçbirinde eşiğe dönmezse yeni deneme
  **başlatılmaz**.
- Bu durumda deney temiz biçimde durur (`stop_reason: memory_guard`, çıkış kodu 3). Deneme
  `PENDING` kalır, `--resume` ile devam edilebilir.
- Bellek ölçülemiyorsa da durur (güvenli taraf).
- Çalışan bir deneme asla kesilmez; koruma yalnızca denemeler arasında çalışır.

**Eşiklerin gerekçesi:**
- 7B pilotunda deneme sırasında en az **boş** bellek 1 336 MiB idi.
- FAZ 7D-1 ön kontrolünde 7B yüklü ve boştayken en az **kullanılabilir** bellek 1 816 MiB idi.
- 768 MiB, normal çalışmada tetiklenmeyecek ama 16 GiB'lık makinede ciddi bellek baskısına
  (yaklaşık %5'in altı) girildiğinde yeni denemeyi önleyecek bir değerdir.

**Değişmezlik:** eşikler yapılandırma hash'inin parçasıdır. Deney sırasında değiştirilirse resume
reddedilir. Sonuçlara bakılarak değiştirilmeyecektir.

**Test:**
- Birim testler: hemen geçme, toparlanma, toparlanmama, ölçülemezlik.
- Entegrasyon testleri: deneme öncesi durma ve resume; bekleyip devam etme.
- CLI testi: çıkış kodu 3.
- Gerçek bellek okumasıyla imkânsız bir eşik denemesi: durması bekleniyor ve durdu.

### 9.5 Gerçek modellerle teknik ön kontrol (model başına bir LLM çağrısı)

**Kayıt:** `experiments/precheck/model-comparison-v1/`. Betik: `scripts/model_precheck.py`.
- **Çağrılar:** toplam **2 LLM çağrısı**, model başına bir. Bu çağrı, izolasyon prosedüründeki
  ısınma isteğidir (sabit JSON prompt'u).
- **Kapsam dışı:** benchmark vakası çalıştırılmadı; bu çağrılar başarı değerlendirmesine girmez.
- **Örnekleyici:** aynı anda çalıştı.

| | 3B | 7B |
|---|---|---|
| Önceden yüklü model | yok | 3B (boşaltma 103 ms, `/api/ps` boş doğrulandı) |
| Kurulu digest = beklenen | evet (`357c53fb…`) | evet (`845dbda0…`) |
| Yükleme (`load_duration`) / ısınma gecikmesi | 3,59 s / 4,06 s | 8,04 s / 9,91 s |
| Yüklü model (`/api/ps`) | 2 211 MiB, tamamı GPU'da | 5 158 MiB, 2 153 MiB'ı GPU'da (%41,7) |
| Yüklü digest = kurulu digest | evet | evet |
| Kullanılabilir bellek: boşaltma sonrası → yükleme sonrası | 5 082 → 4 415 MiB | 5 110 → 2 086 MiB |
| GPU belleği (yükleme sonrası) | 2 281 MiB | 2 211 MiB |
| Sayfa dosyası (pencere içinde) | 1 808 MiB (değişmedi) | 1 808 → **2 025 MiB** |
| Ana `llama-server` süreci / çalışma kümesi tepe | PID 14728 / 657 MiB | PID 11184 / 3 397 MiB |
| Pencere içinde LLM süreci CPU'su | 0,49 meşgul çekirdek | 1,35 meşgul çekirdek |
| HTTP istekleri | 1 (200, `ok`, 44/7 token; tüm alanlar dolu) | 1 (200, `ok`, 44/7 token; tüm alanlar dolu) |
| `verify_before_trial` | geçti | geçti |

**Diğer sonuçlar:**
- **Son boşaltma:** 378 ms; ardından `/api/ps` boş. Sonraki örneklerde hiçbir `llama-server`
  süreci kalmadı; kullanılabilir bellek 5 576 MiB'a döndü, GPU belleği 0 MiB.
- **Bellek koruması:**
  - Gerçek okuma 5 078 MiB (eşik 768, geçti).
  - İmkânsız eşikle yapılan öz test durdu (`below_threshold`).
- **Örnekleyici:** her iki modelin penceresinde doğru süreci (yüklenen modelin
  `llama-server`'ı) izledi. Medyan örnekleme aralığı 1,006–1,014 s, en büyük aralık 1,144 s.
- **Takas sinyali:** 7B yüklenince sayfa dosyası kullanımı 217 MiB arttı. Windows, 7B'yi
  yerleştirmek için bir miktar belleği diske attı.

## 10. Tam deneyin tahmini süresi

Önerilen matris: 294 deneme (147 3B + 147 7B, strateji B).

| Bileşen | Hesap | Süre |
|---|---|---|
| 3B, 147 deneme | FAZ 7C-2 B ortalaması 31,1 s × 147 | 1,27 sa |
| 7B, 147 deneme (merkezi tahmin) | 31,1 s × 4,75 (pilottaki vaka başına oran) × 147 | 6,03 sa |
| 7B (aralık) | oran 2,58–7,72 | 3,3–9,8 sa |
| Model geçişleri (oturum başı + 5 geçiş; boşaltma, yükleme, ısınma) | ön kontrol: 3B ≈ 4,6 s, 7B ≈ 10,2 s; 3 + 3 geçiş | < 1 dk |
| Bellek koruması beklemeleri | tetiklenirse geçiş başına en çok 60 s | normalde 0 |
| **Toplam** | | **yaklaşık 7,3 sa (aralık 4,6–11,1 sa)** |

- **Tahminin sınırları:**
  - Pilotta yalnızca 6 deneme vardır; vakalar arası farkı tam yansıtmayabilir.
  - Uzun çıktılı vakalar (örneğin 2048 token sınırı) 7B'de 6 dakikayı aşabilir; zaman aşımı
    600 s'dir.
  - Tek oturumda çalıştırılması öneriliyor. Gerekirse `--resume` ile devam edilebilir; resume
    oturumu da izolasyonla başlar.
- **Seçenek:** her iki modele `single` stratejisi de eklenirse yaklaşık +5,4 sa gelir. Önerilmez;
  B'nin 1. denemesi zaten `single` ile eşdeğerdir (§4).

**Bellek riski (güncel değerlendirme):**
- **7B yüklüyken:** boşta kullanılabilir bellek yaklaşık 1,8–2,1 GiB (ön kontrol). Pilotta deneme
  sırasında en az boş bellek 1,3 GiB idi. Denemeler sırasında Docker test konteynerleri ve
  bağımlılık kurulumları (`dep-*` vakaları) belleği ayrıca azaltır.
- **Takas:** 7B yüklenirken sayfa dosyası kullanımı 217 MiB arttı. Yani bellek sınırda ve bir
  miktar takas oluyor; gecikme ölçümleri bundan etkilenebilir. Sayfa dosyası kullanımı ve sayfa
  okuma hızı her saniye kaydedilir.
- **Risk düzeyi:** orta. 768 MiB eşiği normal çalışmada tetiklenmemeli. Tetiklenirse deney
  durur, `--resume` ile devam edilir ve olay raporlanır. Eşik değiştirilmez.
- **Öneri:** tam deney sırasında tarayıcı ve IDE gibi bellek tüketen uygulamaların kapalı ve iki
  model için aynı durumda tutulması. Başlangıçtaki kullanılabilir bellek kaydedilir.

## 11. Metodolojik sınırlamalar

1. **Tek donanım, tek kuantizasyon.** Q4_K_M ve GTX 1650 dışına genellenemez. 7B'nin bir kısmı
   CPU'da çalışır; gecikme farkı dağıtıma bağlıdır.
2. **Tek model ailesi.** Qwen2.5 içinde boyut farkı ölçülür; başka ailelere genellenemez.
3. **Strateji seçimi gözleme dayalı.** `retry_no_feedback`, FAZ 7C-2'nin gözlenen sonuçlarına
   göre seçildi (§4). Bu bir seçim yanlılığı riskidir; model farkı yalnızca B stratejisi içinde
   geçerlidir.
4. **Geliştirme benchmark'ı.** 49 vaka, sistemin geliştirilmesi sırasında kullanılan
   benchmark'tan geliyor (`shpa-bench` 1.0.0; 4 vaka sonradan eklendi). Bağımsız bir doğrulama
   kümesi değildir; sonuçlar bu kümeye aşırı uyumu yansıtabilir. Saptanabilir en küçük fark
   0,08–0,16 düzeyindedir.
5. **T = 0 belirlenimci değil.** Çıktılar çağrı geçmişine bağlıdır (FAZ 7C-1.5, 7C-2). Tekrarlar
   örnekleme varyansını değil geçmiş varyansını ölçer.
6. **Sabit blok düzeni.** ABBA tarzı düzen tamamen rastgeleleştirilmemiştir. Zaman etkilerini
   azaltır ama ortadan kaldırmaz; ilk blok her zaman 3B, son blok her zaman 7B'dir (§9.1).
7. **FAZ 7C-2'nin 3B verisi kullanılmaz.** 3B yeniden çalıştırılır. Bu nedenle 3B'nin bu
   deneydeki oranı FAZ 7C-2'den farklı çıkabilir (çağrı geçmişi farklı: yalnızca B stratejisi,
   model blokları).
8. **Bellek baskısı ve takas.** 7B ile sistem RAM'i sınırda; sayfa dosyası kullanımı ve sayfa
   okuma hızı ölçülür, ama süreç düzeyinde takas ölçülmez. Takas, 7B gecikmesini artırabilir.
9. **Ölçülemeyenler:**
   - katman dağılımı (log yok);
   - LLM sürecinin GPU payı yalnızca toplam olarak ölçülür (nvidia-smi süreç başına belleği
     WDDM altında raporlamıyor);
   - örnekleyici, bir sürecin son örneğinden sonra harcadığı en çok bir aralıklık CPU'yu
     göremez.

## 12. Tam deneyden önceki kabul kriterleri (FAZ 7D-1 durumu)

| # | Kriter | Durum ve kanıt |
|---|---|---|
| 1 | Her (model, vaka, tekrar) tam bir kez; 6 blok 3B-7B-7B-3B-3B-7B; blok başına 49 vaka; aynı modelin ardışık bloklarında aynı sıra yok | Karşılandı. `plan.json` → `plan_check` ve `model_block_check`; `tests/unit/test_model_blocks.py` (sıra tekrarı kuralı için mutasyon testi dahil) |
| 2 | Plan dondurulmuş ve hash ile korunuyor | Karşılandı. `experiments/plans/model-comparison-v1/`, `schedule_sha256` `94e589d5…`; yanlış hash yazmadan reddediliyor (CLI çıkış kodu 2, test) |
| 3 | Sahte LLM ile 294 denemelik doğrulama: kesinti ve resume, tekrar yok, eksik yok, doğru model, doğru geçişler | Karşılandı. `experiments/archive/model-comparison-v1-oracle-validation-r1` (`all_passed`); `tests/integration/test_model_comparison_executor.py` |
| 4 | Model izolasyonu: boşaltma, digest, yükleme ve deneme öncesi kontrol; ihlalde deneme başlamıyor | Karşılandı. Birim ve entegrasyon testleri; gerçek modellerle ön kontrol (`model-comparison-v1-precheck-1`) |
| 5 | Her fiziksel HTTP isteği kayıtlı; mantıksal çağrı ve HTTP istek sayısı ayrı; yeniden deneme politikası değişmedi | Karşılandı. `tests/unit/test_http_attempts.py`; ön kontrolde her iki çağrının istek kaydı eksiksiz |
| 6 | Kaynak örnekleyici 1 s aralıkla, iki modelde aynı yöntemle, doğru süreci (`llama-server`) izliyor; takas ölçümünün sınırı açık | Karşılandı. Ön kontrol `host_check.json`; §5 ve §9.5 |
| 7 | Bellek koruması: eşikler önceden kayıtlı, test edilmiş, hash'in parçası | Karşılandı. §9.4; testler; gerçek okumayla öz test |
| 8 | Yapılandırma farkı yalnızca model alanları; prompt, benchmark ve sistem sürümleri FAZ 7C-2 ile aynı | Karşılandı. `system_version` aynı; benchmark `7b50d1f3…` |
| 9 | Eski arşivler değişmedi | Karşılandı. SHA256SUMS testleri (tüm arşivler) |
| 10 | Analiz planı dondurulmuş | Karşılandı. `model-analysis-v1` (§8), `plan.json` → `analysis_version` |

## 13. Tam deney sonucu (FAZ 7D-2: `model-comparison-v1-1`)

**Arşiv:** `experiments/archive/model-comparison-v1-1/` (`PROVENANCE.md`, `SHA256SUMS`).
Birincil analiz `model_analysis.json`; ikincil ve keşifsel analiz `supplementary_analysis.json`.

### 13.1 Yürütme

- **Tamamlanma:** 294/294 `COMPLETED`. Her (model, vaka, tekrar) tam bir kez yürütüldü; planlanan
  ve gerçek sıra aynı; commit `b0b8c4b`, ağaç temiz.
- **Kesinti:** bellek koruması pozisyon 51'den (7B) önce çalıştırmayı durdurdu. Okumalar 634–688
  MiB, eşik 768 MiB; deneme başlatılmadı.
- **Devam:** kullanıcı başka uygulamaları kapattıktan sonra aynı plan ve aynı eşikle `--resume`
  yapıldı. Oturum 1: 51 deneme; oturum 2: 243 deneme.
- **Model geçişleri:** 0, 49, 51, 147, 245. Pozisyon 51'deki geçiş, devam oturumunun başlangıcıdır.
  Hepsi digest ile doğrulandı.
- **Deneme süresi toplamı:** 3B 1,32 saat, 7B 4,80 saat.

### 13.2 Birincil sonuç (vaka düzeyinde, 49 vaka, tekrarların ortalaması)

| Ölçüt | 3B | 7B | Fark (7B − 3B) | %95 GA (küme bootstrap) | p (işaret çevirme) |
|---|---|---|---|---|---|
| **E2E RSR (birincil)** | 0,395 | 0,605 | **+0,211** | [0,047; 0,381] | 0,022 |
| Strict RSR (ikincil) | 0,408 | 0,605 | +0,197 | [0,015; 0,364] | 0,030 |
| İlk denemede başarı (ikincil) | 0,293 | 0,565 | +0,272 | [0,109; 0,435] | 0,004 |

- **Etki büyüklüğü:** Cohen dz 0,35. 7B 20 vakada, 3B 7 vakada daha iyi; 22 vakada eşit.
- **Strict RSR paydası:** 3B'de 141. Altı deneme (4 `provider_error`, 2 `output_truncated`)
  hata sınıflarına göre dışarıda kalır.

### 13.3 Maliyet

- **Gecikme:** 7B denemesi ortanca 104,8 s, 3B denemesi 31,0 s.
  - Üretim hızı: 5,7 ve 51,5 token/s.
  - 7B'nin yalnızca %41,7'si GPU'dadır. Gecikme farkı yalnızca model boyutundan değil, CPU'ya
    taşan katmanlardan da gelir.
- **Başarı başına:** süre 7B'de 194 s, 3B'de 82 s. Token ise 7B'de 8 764, 3B'de 16 203; 7B daha
  az deneme hakkı harcar.

### 13.4 HTTP olayları

- **7B:** hata yok.
- **3B:** 10 HTTP 500 ("token repeat limit reached"); 6 yeniden deneme, 2'si başarılı. Dört
  deneme `provider_error` oldu (yalnızca `mnf-03` ve `nam-02` vakaları).
- **Diğer:** sessiz yeniden deneme, zaman aşımı veya model reddi yok.

### 13.5 Yorumun sınırları

- **Keşifsel analizler:** sonrasal 4 vaka çıkarılınca fark +0,178 olur (p 0,065). Kategori, blok
  ve bellek analizleri de keşifseldir.
- **Bağımsızlık:** 49 vaka, stratejinin seçildiği vakalarla aynıdır; bağımsız doğrulama kümesi
  değildir.
