# Araştırma Soruları

Bu belge, Self-Healing Patch Agent'ın değerlendirilmesinde yanıt aranan beş araştırma sorusunu
(RQ), her soru için bağımsız, bağımlı ve kontrol değişkenlerini, sınanacak hipotezleri ve
kullanılacak analiz yöntemini tanımlar. Metrik tanımları [metrics-definition.md](metrics-definition.md),
deney prosedürü [experimental-protocol.md](experimental-protocol.md), veri kümesi
[benchmark-dataset.md](benchmark-dataset.md) belgelerindedir.

**Ortak kontrol değişkenleri (tüm RQ'lar):** benchmark sürümü ve hash'i (`shpa-bench 1.0.0`),
vaka kümesi ve her vakanın anlık görüntü commit'i, CI logu, test ortamı (Docker imajı ve digest'i,
Python 3.13, ağsız test), analiz prompt'u (`analysis-v1`) ve patch prompt'u (`patch-v2`) ile
hash'leri, bağlam bütçesi, patch güvenlik politikası (test ve workflow dosyaları değiştirilemez),
temperature (0.0), maksimum çıktı token'ı, model bağlam penceresi (`num_ctx`), donanım.
Bir RQ'nun bağımsız değişkeni dışındaki tüm koşullar sabit tutulur.

**Analiz birimi:** bir *deneme (trial)* = (model, geri bildirim koşulu, patch formatı, tekrar,
vaka). Karşılaştırmalar aynı vaka ve tekrar indeksinde **eşleştirilmiş** yapılır. Vakalar
istatistiksel küme (cluster) olarak ele alınır; aynı vakanın tekrarları bağımsız gözlem sayılmaz.

---

## RQ1 — Farklı LLM'ler CI/CD kaynaklı Python hatalarını hangi başarı oranıyla onarabiliyor?

| Değişken türü | Tanım |
|---|---|
| Bağımsız | Model (ör. `qwen2.5:3b-instruct-q4_K_M`, `qwen2.5:7b-instruct-q4_K_M`; model dosyası digest'i kaydedilir) |
| Bağımlı | End-to-End RSR (birincil), Strict RSR, First-Attempt SR, başarısızlık taksonomisi |
| Kontrol | Geri bildirim koşulu ve patch formatı her karşılaştırmada sabit; ortak kontroller |
| Metrikler | `e2e_rsr`, `strict_rsr` (Wilson %95 GA), vaka-kümeli bootstrap GA |

- **H0₁:** Modeller arasında eşleştirilmiş denemelerde başarı oranı farkı yoktur.
- **Analiz:** Her (geri bildirim, format) hücresi için model çiftleri; kesin McNemar testi
  (uyumsuz çiftler), farkın vaka-kümeli bootstrap %95 güven aralığı, model ailesi içinde
  Holm–Bonferroni düzeltmesi.

## RQ2 — Test geri bildirimiyle en fazla üç denemelik onarım, tek denemeye göre başarıyı artırıyor mu?

| Değişken türü | Tanım |
|---|---|
| Bağımsız | Geri bildirim koşulu: `single` (1 deneme) / `feedback` (≤ 3 deneme, `patch-v2` geri bildirim bölümü) |
| Bağımlı | End-to-End RSR; ek: Strict RSR, ortalama başarıya kadar deneme, onarım gecikmesi, token tüketimi |
| Kontrol | Model ve patch formatı sabit; ortak kontroller; aynı tohum stratejisi |
| Metrikler | `e2e_rsr`, `attempts_to_success`, `repair_latency_ms`, `input/output_tokens_per_trial` |

- **H0₂:** `feedback` koşulunun eşleştirilmiş başarı oranı `single` koşulununkine eşittir.
- **Yönlü beklenti:** `feedback` ≥ `single` (ek denemeler yalnızca başarısız ilk denemeden sonra
  yapılır). Raporlanan p-değerleri iki yönlüdür.
- **Not:** `feedback` koşulunun ilk denemesi `single` ile aynı girdiyi alır; fark, ek denemelerin
  ve test geri bildiriminin katkısını ölçer (maliyet: ek gecikme ve token).

## RQ3 — BLOCK_REPLACEMENT ve UNIFIED_DIFF formatları başarıyı, geçerli patch üretimini ve maliyeti nasıl etkiliyor?

| Değişken türü | Tanım |
|---|---|
| Bağımsız | Patch formatı (`block_replacement` / `unified_diff`) |
| Bağımlı | E2E RSR, Patch Generation Rate, Patch Application Rate, Schema Validation Rate, token ve gecikme |
| Kontrol | Model ve geri bildirim koşulu sabit; aynı kanonik diff ve aynı güvenlik doğrulayıcısı |
| Metrikler | `e2e_rsr`, `patch_generation_rate`, `patch_application_rate`, `schema_validation_rate` |

- **H0₃:** Format, eşleştirilmiş başarı oranını ve patch uygulama oranını etkilemez.
- **Analiz:** Başarı için eşleştirilmiş McNemar ve bootstrap; patch adımı düzeyindeki oranlar
  için Wilson GA (adımlar vaka içinde kümelendiğinden yorum betimseldir).

## RQ4 — Model boyutu ve yapılandırması; gecikme, token, CPU/GPU belleği ve başarı arasında nasıl bir ödünleşim oluşturuyor?

| Değişken türü | Tanım |
|---|---|
| Bağımsız | Model boyutu (aynı aile, farklı parametre sayısı), kuantizasyon, `num_ctx` |
| Bağımlı | E2E RSR; medyan / P90 onarım gecikmesi; çağrı başına LLM gecikmesi; giriş/çıkış token; yüklü model belleği ve VRAM (Ollama `/api/ps`); GPU bellek kullanımı (`nvidia-smi`); test konteyneri tepe belleği |
| Kontrol | Geri bildirim, format, donanım ve aynı anda çalışan iş yükü (deneyler sıralı çalışır) |
| Metrikler | `repair_latency_ms`, `llm_latency_per_call_ms`, `*_tokens_per_trial`, `llm_memory_bytes`, `llm_vram_bytes` |

- **Analiz:** Betimsel ödünleşim tablosu (başarı – medyan gecikme – token – bellek) ve Pareto
  sınırı; çıkarımsal test yalnızca başarı için (RQ1 yöntemi). Ölçülemeyen kaynaklar
  `unavailable` olarak raporlanır, tahmin edilmez.

## RQ5 — Hata kategorisi, onarım başarısını ve gereken deneme sayısını nasıl etkiliyor?

| Değişken türü | Tanım |
|---|---|
| Bağımsız | Hata kategorisi (7 desteklenen kategori); ek kırılım: vaka zorluğu (easy/medium/hard) |
| Bağımlı | Kategori başına E2E ve Strict RSR, başarıya kadar ortalama deneme, başarısızlık taksonomisi |
| Kontrol | Model, geri bildirim ve format her tabloda sabit |
| Metrikler | `by_category.e2e_rsr`, `by_category.mean_attempts_to_success` |

- **Analiz:** Kategori başına Wilson GA ile betimsel karşılaştırma. Kategori başına 7 vaka
  bulunduğundan kategoriler arası farklar için güçlü çıkarım yapılmaz; sonuçlar keşifsel
  (exploratory) olarak sunulur.

---

## Kapsam dışı vakalar

Desteklenmeyen hata türleri (ZeroDivisionError, TypeError, KeyError), test dosyasında kusur
(politika gereği düzeltilemez) ve yeniden üretilemeyen başarısızlık vakaları RQ1–RQ5 başarı
oranlarına **dahil edilmez**; ayrı olarak *kabul edilebilir sonuç oranı* (doğru çekimserlik) ve
*yanlış onarım* sayısı raporlanır.

## Oracle koşulu

`oracle` sağlayıcısı referans düzeltmeyi oynatır. Amacı ölçüm altyapısını doğrulamak ve
pipeline'ın **üst sınırını** (oracle tavanı) belirlemektir; araştırma sonuçlarına katılmaz.
Oracle'ın onaramadığı vakalar, modelden bağımsız pipeline sınırlamalarını gösterir.
Oracle tavanı **sistem sürümüne bağlıdır** (context builder v1 ve v2 için ayrı ölçülmüştür, bkz.
[experimental-protocol.md](experimental-protocol.md) §4); model sonuçları her zaman aynı sistem
sürümünün tavanıyla birlikte raporlanır.

## Bağlam oluşturucu sürümü (kontrol değişkeni)

RQ1–RQ5 deneylerinde bağlam oluşturucu sürümü **sabit tutulur** ve kaydedilir
(`system_version.context_builder`). v1 ve v2'nin karşılaştırılması bir araştırma sorusu değil,
pipeline iyileştirmesinin doğrulamasıdır; v2 kuralları, v1 oracle ölçümünde başarısız olan dört
vaka incelenerek tasarlandığı için bu karşılaştırma **post-hoc** niteliktedir ve aynı benchmark
üzerinde iyimser olabilir. Bağımsız doğrulama gereksinimi için bkz. protokol §9.

## Genellenebilirlik sınırları

Bu çalışmanın bulguları yalnızca aşağıdaki koşullar için geçerlidir; ötesine genelleme
**yapılmamalıdır**:

- **Veri:** sentetik, küçük (mini proje), tek hatalı 54 vaka; kategori başına 7 desteklenen vaka.
  Gerçek projelerin çok dosyalı, çok hatalı, uzun loglu ve bağımlılık ağaçları karmaşık
  başarısızlıklarını temsil etmez. Zorluk düzeyleri yazarın değerlendirmesidir, ampirik değildir.
- **Modeller:** yalnızca **Qwen2.5** ailesi (3B ve 7B, instruct, Q4_K_M kuantizasyon), yerel
  Ollama. Sonuçlar başka model ailelerine (ör. kod odaklı modeller, ticari API'ler), başka
  boyutlara veya kuantizasyon düzeylerine aktarılamaz; aynı ailenin iki boyutu "model boyutu
  etkisi" için yalnızca iki noktalı, aile içi bir gözlemdir.
- **Dil ve araçlar:** yalnızca Python 3.13 ve pytest; ağsız Docker test ortamı. Bağımlılık
  çakışması vakaları çevrimdışı pip denetimiyle değerlendirilir, gerçek CI'daki çevrimiçi
  çözümlemeden farklılaşabilir.
- **Donanım:** tek makine (8 çekirdek, 17 GB RAM, GTX 1650 4 GB). 7B Q4_K_M model dosyası
  (~4,7 GB) VRAM'e sığmaz, kısmen CPU'da çalışır; gecikme ve bellek ölçümleri bu donanıma özgüdür.
- **Kontaminasyon:** hata kalıpları (yazım hataları, kaldırılan standart kütüphane modülleri)
  modellerin eğitim verisinden tanıdık olabilir; başarı oranları gerçek dünyadaki yeni hatalar
  için üst tahmin olabilir.
