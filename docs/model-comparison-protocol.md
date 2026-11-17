# FAZ 7D: Model karşılaştırma protokolü (3B ve 7B)

**Durum:** taslak protokol (FAZ 7D-0). Tam karşılaştırma **çalıştırılmadı**; ayrı onay gerekir.
Sıralama algoritması ve donmuş plan, onaydan sonra ve çalıştırmadan önce hazırlanacaktır (§9).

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

Yapılandırma farkı yalnızca `models[].key` ve `models[].model` alanlarıdır. Ana deney
yapılandırması bu protokolün onayından sonra yazılır ve dondurulur.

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
- `scripts/sample_host_resources.ps1`:
  - `ollama.exe` ve `llama-server.exe` için CPU (meşgul çekirdek sayısı), çalışma kümesi ve özel
    bellek;
  - sistemde boş ve kullanılan fiziksel bellek;
- test konteyneri: cgroup CPU ve bellek (değişmedi);
- katman dağılımı: Ollama 0.40.15 bunu API'de raporlamaz. Sunucu log'u bu kurulumda
  güncellenmediği için katman sayısı **ölçülemiyor**; GPU payı yalnızca `size_vram / size`
  ile verilir.

**Karşılaştırılabilir kaynak ölçümü planı:**
1. **Örnekleyici:** tüm oturum boyunca 1 s aralıkla çalışır; iki model aynı süreçte ve aynı
   araçla ölçülür.
2. **Boşta referans:** ilk denemeden önce 60 s boşta ölçüm alınır. Model blok sınırlarında
   yükleme pencereleri ayrıca işaretlenir.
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

## 8. İstatistiksel tasarım

- **Eşleştirme:** iki model aynı 49 vakada, aynı 3 tekrarda (seed 42/43/44) çalışır. Birim =
  (vaka, tekrar); çıkarım birimi vakadır.
- **Birincil test:** vaka ortalamalarının farkı (7B − 3B) için kesin işaret çevirme permütasyon
  testi ve vaka kümesi bootstrap %95 GA (`strategy-analysis-v2` ile aynı fonksiyonlar). Tek
  birincil karşılaştırma vardır, çoklu karşılaştırma düzeltmesi gerekmez. İkinciller
  düzeltmesiz ve "ikincil" olarak raporlanır.
- **Gecikme:**
  - Vaka düzeyinde eşleştirilmiş fark ve oran: çağrı başına sıcak çıkarım süresi, deneme
    süresi.
  - Token hızları model düzeyinde betimsel verilir.
  - Yükleme süreleri ayrı tabloda verilir.
- **Vaka ve tekrar sayısı:**
  - **Vaka:** 49 desteklenen vakanın tamamı. Yeni benchmark oluşturulmayacağı için gücü artıran
    tek yol budur.
  - **Tekrar:** 3. FAZ 7C-2'de vaka ortalamalarının varyansının yalnızca %5–9'u vaka içi tekrar
    değişkenliğinden geliyor.
    - 1'den 3 tekrara geçiş vaka ortalaması varyansını yaklaşık %15 azaltır.
    - 3'ten 5'e geçiş ancak yaklaşık %4 azaltır, maliyeti ise %67 artırır.
    - 3 tekrar ayrıca çağrı geçmişi değişkenliğini ölçmeyi sağlar ve FAZ 7C-2 ile uyumludur.
  - **Saptanabilir en küçük fark (α 0,05 iki yönlü, güç 0,80, normal yaklaşım, n = 49):**
    - Vaka farkı SD'si 0,20 ise 0,08; 0,30 ise 0,12; 0,40 ise 0,16.
    - FAZ 7C-2'de stratejiler arası vaka farkı SD'si 0,22–0,28 idi. Model farkının SD'si
      büyük olasılıkla daha yüksektir.
    - Yani 7B − 3B farkı yaklaşık 0,10–0,15'in altındaysa bu tasarım onu güvenilir biçimde
      saptayamayabilir.
- **Önerilen matris:** 49 vaka × 2 model × 1 strateji (B) × 3 tekrar = **294 deneme**.

## 9. Sıralama (önerilen tasarım; henüz uygulanmadı)

- **Sorun:** mevcut `interleaved-v1` modelleri art arda bloklar halinde çalıştırır (önce
  tümüyle 3B, sonra 7B). Bu, model farkını zamanla karıştırır (ısı, arka plan yükü, sürüklenme).
- **Deneme başına model değiştirme uygun değil:** 4 GiB VRAM'e iki model birlikte sığmaz. Her
  değişim yeniden yükleme demektir, bu da çağrı geçmişini değiştirir ve süreyi artırır.
- **Öneri: `model-blocks-v1`.**
  - Her modelin 147 denemesi 3 dilime (erken, orta, geç) bölünür.
  - Dilim içinde `interleaved-v1` kuralları geçerlidir: aynı vaka art arda gelmez, en az 3
    deneme aralık olur, Latin kare ile tekrar dengesi sağlanır.
  - Bloklar ABBA düzeninde yürütülür: 3B-e, 7B-e, 7B-o, 3B-o, 3B-g, 7B-g. Her model erken,
    orta ve geç zamanda eşit yer alır; 5 model değişimi olur.
  - Her değişimden sonraki yükleme ve ilk çağrı ayrıca işaretlenir. Bunlar sıcak çıkarım
    ölçüsünden çıkarılır.
- **Uygulama:** sıralama kodu, testleri ve donmuş plan (`schedule_sha256`) tam deney onayından
  sonra hazırlanacaktır.

## 10. Tam deneyin tahmini süresi

Önerilen matris: 294 deneme (147 3B + 147 7B, strateji B).

| Bileşen | Hesap | Süre |
|---|---|---|
| 3B, 147 deneme | FAZ 7C-2 B ortalaması 31,1 s × 147 | 1,27 sa |
| 7B, 147 deneme (merkezi tahmin) | 31,1 s × 4,75 (pilottaki vaka başına oran) × 147 | 6,03 sa |
| 7B (aralık) | oran 2,58–7,72 | 3,3–9,8 sa |
| Model değişimleri (5) ve ısınmalar | 3 × 10,4 s + 3 × 4,0 s | < 1 dk |
| **Toplam** | | **yaklaşık 7,3 sa (aralık 4,6–11,1 sa)** |

- **Tahminin sınırları:**
  - Pilotta yalnızca 6 deneme vardır; vakalar arası farkı tam yansıtmayabilir.
  - Uzun çıktılı vakalar (örneğin 2048 token sınırı) 7B'de 6 dakikayı aşabilir; zaman aşımı
    600 s'dir.
  - Tek oturumda çalıştırılması öneriliyor. Gerekirse yeniden başlatma (`--resume`) desteklidir.
- **Seçenek:** her iki modele `single` stratejisi de eklenirse, +147 × 23,3 s × ~4,7 (7B) ve
  +147 × 23,3 s (3B) gelir; yaklaşık +5,4 sa. Önerilmez; B'nin 1. denemesi zaten `single`
  ile eşdeğerdir (§4).

## 11. Metodolojik sınırlamalar

1. **Tek donanım, tek kuantizasyon.** Q4_K_M ve GTX 1650 dışına genellenemez. 7B'nin bir kısmı
   CPU'da çalışır; gecikme farkı dağıtıma bağlıdır.
2. **Tek model ailesi.** Qwen2.5 içinde boyut farkı ölçülür; başka ailelere genellenemez.
3. **Strateji seçimi gözleme dayalı** (§4). Model farkı yalnızca B stratejisi içinde geçerlidir.
4. **Benchmark sınırlı.** 49 sentetik vaka; 4 vaka sonradan eklendi. Saptanabilir en küçük fark
   0,08–0,16 düzeyindedir.
5. **T = 0 belirlenimci değil.** Çıktılar çağrı geçmişine bağlıdır (FAZ 7C-1.5, 7C-2). Tekrarlar
   örnekleme varyansını değil geçmiş varyansını ölçer.
6. **Sıralama gerekli.** Model blokları zamanla karışmayı azaltır ama tümüyle kaldırmaz.
7. **Sessiz HTTP yeniden denemeleri** çağrı kaydında görünmüyor (FAZ 7C-2 errata E1). Tam
   deneyden önce kayıt eklenmezse, `generation_ms − llm_latency_ms` farkıyla dolaylı tespit
   edilecek.
8. **Bellek baskısı.** 7B ile sistem RAM'i dolmaya yakın. Takas (swap) gecikmeyi artırabilir; boş
   bellek kaydedilir ama takas doğrudan ölçülmüyor.
9. **Ölçülemeyenler:** katman dağılımı (log yok); LLM sürecinin GPU payı yalnızca toplam olarak
   (nvidia-smi süreç başına bellek WDDM altında raporlanmıyor).

## 12. Tam deneyden önceki kabul kriterleri

1. `model-blocks-v1` sıralaması: her (model, vaka, tekrar) tam bir kez; her model her dilimde
   eşit; plan dondurulmuş ve `--expect-schedule-sha256` ile korunuyor.
2. Sahte LLM ile 294 denemelik ön doğrulama, kesinti ve resume dahil.
3. Kaynak örnekleyici ve özet betiği her iki model için çalışıyor.
4. Yapılandırma farkı yalnızca model alanları; prompt, benchmark ve doğrulayıcı hash'leri aynı.
5. Eski arşiv checksum'ları değişmedi.
