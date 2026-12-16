# Nihai IEEE Raporu Şekil Kataloğu

Bu klasör, nihai IEEE Conference raporunda kullanılması önerilen ve kalite kontrolünden geçmiş **10 şekli** içerir. Her şekil iki biçimde verilmiştir:

- **PNG:** 300 DPI raster.
- **PDF:** vektörel, tek sayfa, fontları gömülü.

**Kaynak:** Şekiller FAZ 9 kanıt paketinden alınmıştır: `academic-final-package/figures/selected/`. Paketteki ayrıntılı gerekçeler `academic-final-package/11_figure_catalog.md` dosyasındadır. Elenen ve birleştirilen adaylar bu klasöre kopyalanmamıştır: fig03 (OMIT), fig10 (OMIT → Tablo 7), fig13 (MERGE → fig11), fig14 (OMIT → Tablo 8/9).

**Numaralandırma:** Dosyalar rapordaki sırayla 01–10 olarak yeniden numaralandırılmıştır. Paket numarasıyla karşılığı aşağıdaki tablodadır.

**Değişmeyenler:** Orijinal şekiller, deney arşivleri ve üretim kodu değiştirilmemiştir. Yeni deney yapılmamış, LLM çağrılmamıştır.

---

## 1. Şekil özeti

| No | PNG dosyası | PDF dosyası | Piksel / çözünürlük (baskı boyutu) | Türkçe akademik açıklama | Bölüm ve alt başlık | Sütun | Veri kaynağı | Bilimsel amaç | QC |
|---|---|---|---|---|---|---|---|---|---|
| Şekil 1 | `fig01_system_architecture.png` | `fig01_system_architecture.pdf` | 2150 × 1069 px, 300 DPI (516 × 256 pt; 7,17 × 3,56 in) | SHPA sistem mimarisi: LLM adımları (analiz, yama ajanı) ve deterministik bileşenler; yalnızca testlerle sınanan GitHub yolu kesik çizgiyle gösterilir. | III. Sistem Mimarisi ve Yöntem: Genel mimari ve veri akışı | Çift (`figure*`) | Kaynak kod `app/` (bileşen–dosya eşlemesi Tablo 1), `docs/architecture.md` | Gerçek bileşenleri ve veri akışını göstermek; deneylerde çalışan yolu, yalnızca testlerle sınanan yoldan ayırmak. | GEÇTİ |
| Şekil 2 | `fig02_repair_workflow.png` | `fig02_repair_workflow.pdf` | 2150 × 1125 px, 300 DPI (516 × 270 pt; 7,17 × 3,75 in) | Uçtan uca onarım iş akışı, en fazla 3 denemelik onarım döngüsü ve terminal başarısızlık çıkışları. | III: Onarım algoritması | Çift (`figure*`) | `app/services/repair_controller.py`, `repair_pipeline.py`, `verification.py`, `prompt_budget.py`, `domain/state_machine.py` | Uygulama sırasını, VERIFIED / FAILED / UNSUPPORTED terminal durumlarını ve koşullu PR adımını göstermek. | GEÇTİ |
| Şekil 3 | `fig03_context_builder.png` | `fig03_context_builder.pdf` | 1050 × 1681 px, 300 DPI (252 × 403 pt; 3,50 × 5,60 in) | Bağlam oluşturucu v4: aday seçimi, öncelik grupları, 3500 token'lık bağlam bütçesi ve istem sınırı. | III: AST tabanlı denetim / İstem mühendisliği | Tek (`figure`) | `app/services/context_builder_v3.py`, `app/services/prompt_budget.py`, `docs/context-builder-v3.md` | Traceback analizi, `ast` ile çözümleme, bütçeleme ve eksik bağlam kaydının nasıl işlediğini göstermek. | GEÇTİ |
| Şekil 4 | `fig04_security_guardrails.png` | `fig04_security_guardrails.pdf` | 2150 × 1341 px, 300 DPI (516 × 322 pt; 7,17 × 4,47 in) | Katmanlı güvenlik denetimleri, kaynak dosyaları ve OWASP LLM 2025 ile kavramsal eşleme. | III: Güvenlik ve Guardrail katmanı | Çift (`figure*`) | Şekilde adı geçen `app/` dosyaları; `06_security_and_owasp.md`, Tablo 8 | Altı katmanı, her denetimin kodunu ve OWASP eşlemesini tek bakışta vermek. | GEÇTİ (uyarı: en küçük yazı 5,6 pt) |
| Şekil 5 | `fig05_retry_strategy_comparison.png` | `fig05_retry_strategy_comparison.pdf` | 1050 × 1494 px, 300 DPI (252 × 358 pt; 3,50 × 4,97 in) | Yeniden deneme stratejilerinin karşılaştırılması (FAZ 7C-2): başarı oranları ve eşleşik vaka düzeyi farklar, %95 GA. | IV: Yeniden deneme stratejileri | Tek (`figure`) | `experiments/archive/strategy-ablation-v1-1/` (`strategy_analysis.json`, `supplementary_analysis.json`, `trials.csv`) | RQ2: stratejiler arası başarı farkını önceden kayıtlı ve post hoc analizleri ayırarak göstermek. | GEÇTİ |
| Şekil 6 | `fig06_model_performance.png` | `fig06_model_performance.pdf` | 1050 × 1081 px, 300 DPI (252 × 259 pt; 3,50 × 3,60 in) | Qwen2.5-3B ve Qwen2.5-7B onarım performansı (FAZ 7D-2): başarı oranları ve 7B−3B eşleşik farklar. | IV: Model karşılaştırmaları | Tek (`figure`) | `experiments/archive/model-comparison-v1-1/` (`model_analysis.json`, `trials.csv`) | Model boyutunun onarım başarısına etkisini (önceden kayıtlı E2E karşılaştırması) göstermek. | GEÇTİ |
| Şekil 7 | `fig07_synthetic_real_generalization.png` | `fig07_synthetic_real_generalization.pdf` | 1050 × 956 px, 300 DPI (252 × 230 pt; 3,50 × 3,19 in) | Sentetik ve gerçek dünya benchmark'larında E2E onarım oranı (betimsel, post hoc aralıklarla). | IV: Sentetik ve gerçek dünya deneyleri | Tek (`figure`) | 7C-2, 7D-2, 8B `trials.csv`; final r3 `results/trials_long.csv` | Sentetikten gerçek dünyaya genelleme açığını göstermek (nedensel olmayan karşılaştırma). | GEÇTİ |
| Şekil 8 | `fig08_latency_distribution.png` | `fig08_latency_distribution.pdf` | 1050 × 1234 px, 300 DPI (252 × 296 pt; 3,50 × 4,11 in) | Gecikme dağılımları: deneme, LLM sağlayıcı, Docker test koşusu ve model yükleme süreleri. | IV: Kod kalitesi ve performans metrikleri | Tek (`figure`) | 7D-2 `trials.csv`, `test.csv`; final r3 model yükleme kayıtları | 3B/7B gecikme dağılımlarını ve sürenin hangi bileşenden geldiğini göstermek. | GEÇTİ |
| Şekil 9 | `fig09_repair_stage_analysis.png` | `fig09_repair_stage_analysis.pdf` | 2150 × 1466 px, 300 DPI (516 × 351 pt; 7,17 × 4,88 in) | Final r3 deneylerinde onarım aşamalarının ara metrikleri (kol A/B/C; deneme ve yama adımı düzeyi). | IV: Sentetik ve gerçek dünya deneyleri / Denetim testleri | Çift (`figure*`) | `experiments/final-results/results/trials_long.csv` | Başarısızlığın hangi aşamada yoğunlaştığını göstermek; geliştirme pilotu ile bağımsız değerlendirmeyi ayırmak. | GEÇTİ |
| Şekil 10 | `fig10_failure_taxonomy.png` | `fig10_failure_taxonomy.pdf` | 2150 × 1181 px, 300 DPI (516 × 283 pt; 7,17 × 3,93 in) | Deneme sonuçlarının son durum koduna göre dağılımı (outcome-taxonomy-v1). | V. Tartışma: Deneysel bulguların yorumlanması | Çift (`figure*`) | `outcome_family` alanı (7D-2, 8B, final r3 arşivleri) | Başarısızlık belirtilerini deneyler ve modeller arasında karşılaştırmak. | GEÇTİ |

**Baskı boyutu:** Tek sütun genişliği 252 pt (3,5 in, IEEEtran `\columnwidth`). Çift sütun genişliği 516 pt (≈ 7,16 in, `\textwidth`). Şekiller bu genişliklerde %100 ölçekte basılır. Bu yüzden ölçülen yazı boyutları basılı boyutlardır.

**Paket numarası karşılığı:**

| Yeni ad | Paketteki ad |
|---|---|
| fig01 | fig01_system_architecture |
| fig02 | fig02_repair_workflow |
| fig03 | fig04_context_builder |
| fig04 | fig05_security_guardrails |
| fig05 | fig06_retry_strategy_comparison |
| fig06 | fig07_model_performance |
| fig07 | fig08_synthetic_real_generalization |
| fig08 | fig09_latency_distribution |
| fig09 | fig11_repair_stage_analysis |
| fig10 | fig12_failure_taxonomy |

---

## 2. Kalite kontrol sonuçları

Ölçümler dosyaların kendisinden alınmıştır: PNG için `IHDR`/`pHYs` blokları, PDF için nesne taraması, SVG kaynak için yazı boyutları. Görsel inceleme 300 DPI PNG üzerinde yapılmıştır.

| Kontrol | Sonuç |
|---|---|
| Çözünürlük | 10/10 PNG 300 × 300 DPI (`pHYs`); piksel genişliği baskı genişliğiyle tutarlı (252 pt → 1050 px, 516 pt → 2150 px). |
| PDF yapısı | 10/10 tek sayfa; MediaBox şekil boyutuna eşit; TrueType font alt kümeleri gömülü (`/FontFile2`); Type 3 font yok. |
| Vektörellik | 10/10 PDF'de raster görüntü nesnesi yok (`/Image` = 0, `/Pattern` = 0). Ayrıntı için bkz. Bölüm 3. |
| Türkçe karakterler | Bütün şekillerde ç, ğ, ı, İ, ö, ş, ü doğru görünüyor; bozuk kodlama (Ã, Ä, �) yok. |
| Yazı boyutu (basılı) | En küçük yazılar: Şekil 1: 6,2 pt; Şekil 2: 6,0; Şekil 3: 6,0; **Şekil 4: 5,6**; Şekil 5: 6,8; Şekil 6: 6,8; Şekil 7: 6,8; Şekil 8: 6,6; Şekil 9: 6,2; Şekil 10: 6,4. Gövde metinleri ve eksen etiketleri 6–8 pt aralığındadır. |
| Eksen etiketleri | Veri şekillerinin (Şekil 5–10) hepsinde eksen adı ve birimi var. Çubuk eksenleri sıfırdan başlar. Sıfır değerler "0" ya da "0/n" olarak etiketlidir. |
| Veri doğruluğu | 6/6 veri şeklinde çubuk ve nokta etiketleri `figure_data` CSV'leriyle birebir aynı (FAZ 9 `check_figures`). |
| Siyah-beyaz baskı | Kategoriler renkle birlikte desen (düz / çapraz / nokta) ve işaretçi biçimiyle de ayrılır. Şekil 9 ve 10 gri tonlamada ayrıca kontrol edildi. |
| Dosya adları | 20/20 ASCII, sıralı (01–10) ve açıklayıcı. |
| Kopya bütünlüğü | 10 PNG ve 7 PDF, paketteki dosyalarla bayt düzeyinde aynı. 3 PDF bilerek yeniden basıldı (bkz. Bölüm 3). |

**Uyarılar:**

1. **Şekil 4 (güvenlik):** En küçük yazı 5,6 pt. Bunlar turuncu italik "GitHub tarafı canlı çalıştırılmadı" notlarıdır; 5,9 pt'lik alt dipnotlar da var. Baskıda okunabilir, ancak 6 pt'nin altındadır. Aynı bilgi şekil alt yazısında da verilmiştir. Orijinali değiştirmemek için yazı boyutu büyütülmedi.
2. **Şekil 6 (model):** (b) panelindeki "İkincil (düzeltmesiz, keşifsel)" başlığının sonu sıfır çizgisine çok yakın, ancak üst üste binmiyor.
3. **LaTeX derlemesi:** Ortamda LaTeX derleyicisi yok. Aşağıdaki kodlar derlenerek denenmedi (NOT_EXECUTED). Overleaf'te ya da yerel bir LaTeX kurulumunda kontrol edilmelidir.

---

## 3. Desen dolgularının vektörleştirilmesi (Şekil 5, 6 ve 9)

Paketteki PDF'ler Microsoft Edge `--print-to-pdf` ile üretilmiştir. Bu yöntem SVG `<pattern>` dolgularını (çapraz ve noktalı çubuklar) sayfa çözünürlüğünde, yaklaşık 72 DPI'da raster görüntüye çevirir.

Paketteki üç PDF'de bu tür görüntüler var:

| Paketteki PDF | `/Image` nesnesi |
|---|---|
| fig06_retry_strategy_comparison.pdf | 8 |
| fig07_model_performance.pdf | 4 |
| fig11_repair_stage_analysis.pdf | 37 |

Bu PDF'lerde metin ve eksenler vektörel kalır. Ancak taralı çubuklar baskıda bulanıklaşabilir.

**Teslim kopyasında yapılan işlem:** Bu klasördeki üç PDF, orijinal SVG'den şu dönüşümle yeniden basıldı:

1. Desenle dolu her dikdörtgen önce beyaz dikdörtgen olarak çizildi.
2. Desen döşemesi aynı 4 pt'lik ızgarada, kırpma yolu (`clipPath`) ile birebir vektör çizgi ya da daireye açıldı.
3. Kenar çizgisi en üste yeniden çizildi.

Bu işlem 8 + 4 + 37 = 49 dikdörtgene uygulandı.

**Doğrulama:**

- Dönüştürülmüş SVG aynı yöntemle 300 DPI'da basıldı ve orijinal PNG ile piksel piksel karşılaştırıldı.
  - Boyutlar aynı.
  - Farklı piksel oranı %1,69 / %1,56 / %2,37. Fark, kırpma kenarlarındaki kenar yumuşatmasından kaynaklanıyor.
  - Görsel incelemede fark görülmedi.
- Yeni PDF'lerde raster görüntü ve desen nesnesi yok.

**Değişmeyenler:** Veri, metin, renk ve yerleşim değişmedi. Paketteki orijinal SVG, PDF ve PNG dosyaları değiştirilmedi. Dönüşüm betiği proje dışında, geçici çalışma alanında çalıştırıldı.

---

## 4. LaTeX ekleme kodları (IEEEtran)

**Önsöz:**

```latex
\documentclass[conference]{IEEEtran}
\usepackage[T1]{fontenc}
\usepackage[utf8]{inputenc}   % pdfLaTeX için; XeLaTeX/LuaLaTeX'te gerekmez
\usepackage{graphicx}
\graphicspath{{final_report_figures/}}
```

**Kullanım notları:**

- PDF sürümleri tercih edilmelidir. PNG'ler yedek olarak verilmiştir: uzantı yazılmazsa pdfLaTeX önce `.pdf` dosyasını arar.
- Çift sütun şekiller (`figure*`) IEEEtran'da yalnızca sayfa başına (`[!t]`) yerleştirilebilir.
- Etiketler (`\label`) paketteki `11_figure_catalog.md` ile aynıdır.

### Şekil 1: Sistem mimarisi (çift sütun)

```latex
\begin{figure*}[!t]
\centering
\includegraphics[width=\textwidth]{fig01_system_architecture.pdf}
\caption{SHPA sistem mimarisi. Mavi: LLM adımları (Ollama, Qwen2.5 3B/7B Q4\_K\_M); gri: deterministik bileşenler. Kesik çizgili GitHub webhook ve taslak PR yolu uygulanmış, ancak yalnızca FakeGitHub ve yerel bare depo ile test edilmiştir; kodda merge çağrısı yoktur.}
\label{fig:architecture}
\end{figure*}
```

### Şekil 2: Onarım iş akışı (çift sütun)

```latex
\begin{figure*}[!t]
\centering
\includegraphics[width=\textwidth]{fig02_repair_workflow.pdf}
\caption{Uçtan uca onarım iş akışı. Turuncu: terminal başarısızlık çıkışları. Alt sıra en fazla 3 denemelik onarım döngüsüdür; her deneme temiz çalışma alanında başlar. VERIFIED yalnızca baseline ve yamalı test kanıtı tutarlıysa verilir (fail-closed-v1). Kesik çizgili PR adımı deneylerde çalıştırılmamıştır.}
\label{fig:workflow}
\end{figure*}
```

### Şekil 3: Bağlam oluşturucu (tek sütun)

```latex
\begin{figure}[!t]
\centering
\includegraphics[width=\columnwidth]{fig03_context_builder.pdf}
\caption{Bağlam oluşturucu v4. Adaylar öncelik grubuna göre seçilir ve iki geçişte 3500 token'lık bütçeye yerleştirilir; çıkarılan satırlar gerekçesiyle kaydedilir. Tam istem bütçesi (prompt-budget-v1) kritik hata konumunu korur; istem sığmazsa LLM çağrısı yapılmaz. v4 yalnızca final r3 kol B/C'de kullanılmıştır.}
\label{fig:context}
\end{figure}
```

### Şekil 4: Güvenlik denetimleri (çift sütun)

```latex
\begin{figure*}[!t]
\centering
\includegraphics[width=\textwidth]{fig04_security_guardrails.pdf}
\caption{Katmanlı güvenlik denetimleri ve kaynak dosyaları. Her katman ret durumunda kapalı kalır (fail-closed). OWASP LLM 2025 sütunu kavramsal bir eşlemedir; sızma testi yapılmamıştır. Politikalar deterministik Python kodudur (OPA/Rego kullanılmamıştır). Katman 1 ve 6'nın GitHub tarafı yalnızca FakeGitHub/yerel bare depo ile test edilmiştir.}
\label{fig:security}
\end{figure*}
```

### Şekil 5: Yeniden deneme stratejileri (tek sütun)

```latex
\begin{figure}[!t]
\centering
\includegraphics[width=\columnwidth]{fig05_retry_strategy_comparison.pdf}
\caption{Yeniden deneme stratejileri (FAZ 7C-2; Qwen2.5-3B; 49 vaka $\times$ 3 tekrar). (a) Başarı oranları; sayılar başarılı deneme sayısıdır. (b) Eşleşik vaka düzeyi farklar ve \%95 GA; daireler önceden kayıtlı, elmaslar post hoc (doğrulayıcı değil). Parantezde Holm düzeltmeli p.}
\label{fig:strategies}
\end{figure}
```

### Şekil 6: Model karşılaştırması (tek sütun)

```latex
\begin{figure}[!t]
\centering
\includegraphics[width=\columnwidth]{fig06_model_performance.pdf}
\caption{Model karşılaştırması (FAZ 7D-2; geri bildirimsiz yeniden deneme; 49 vaka $\times$ 3 tekrar/model). (a) Başarı oranları ve başarılı deneme sayıları. (b) 7B$-$3B eşleşik farklar ve \%95 GA. E2E önceden kayıtlı birincil sonuçtur; diğerleri ikincil ve düzeltmesizdir.}
\label{fig:models}
\end{figure}
```

### Şekil 7: Sentetik ve gerçek dünya karşılaştırması (tek sütun)

```latex
\begin{figure}[!t]
\centering
\includegraphics[width=\columnwidth]{fig07_synthetic_real_generalization.pdf}
\caption{Sentetik ve gerçek dünya deneylerinde E2E onarım oranı. Aralıklar betimsel ve post hoc'tur (vaka kümeli bootstrap; sıfır başarıda vaka düzeyi Wilson). Benchmark, sistem sürümü ve örneklem farklı olduğundan karşılaştırma nedensel değildir. $\dagger$ FAZ 8B vakaları geliştirmede incelenmiştir; holdout değildir.}
\label{fig:generalization}
\end{figure}
```

### Şekil 8: Gecikme dağılımları (tek sütun)

```latex
\begin{figure}[!t]
\centering
\includegraphics[width=\columnwidth]{fig08_latency_distribution.pdf}
\caption{Gecikme dağılımları: (a) deneme, (b) LLM sağlayıcı, (c) Docker test koşusu (FAZ 7D-2), (d) model yükleme (final r3). Kutular çeyrekleri, bıyıklar 1{,}5 IQR'ı gösterir; tüm gözlemler çizilmiştir. Kurulum hatalı 61 test koşusunun süresi kayıtlı değildir.}
\label{fig:latency}
\end{figure}
```

### Şekil 9: Onarım aşamaları (çift sütun)

```latex
\begin{figure*}[!t]
\centering
\includegraphics[width=\textwidth]{fig09_repair_stage_analysis.pdf}
\caption{Final r3 ara metrikleri (kol A/B/C = sistem yapılandırması). (a) Deneme düzeyi (payda: kol başına desteklenen deneme). (b) Yama adımı düzeyi (payda: yama adımı). Paydalar farklıdır ve aşamalar iç içe değildir. Kollar birden fazla bileşende farklı olduğundan tekil bileşen etkisi çıkarılamaz.}
\label{fig:stages}
\end{figure*}
```

### Şekil 10: Sonuç dağılımı (çift sütun)

```latex
\begin{figure*}[!t]
\centering
\includegraphics[width=\textwidth]{fig10_failure_taxonomy.pdf}
\caption{Deneme sonuçlarının son durum koduna göre dağılımı (outcome-taxonomy-v1). Her deneme tek bir kategoriye girer; kategori kök neden değil, gözlenen son belirtidir. FAZ 7D-2 sentetik, FAZ 8B ve r3 gerçek dünya deneyleridir; r3 panelleri kol ve modelleri birleştirir.}
\label{fig:outcomes}
\end{figure*}
```

---

## 5. SHA256 özetleri

```
f711bd0ea0ed91c06ac9d03584a2ea9523b31a2aeeba192d61f580954768215b  fig01_system_architecture.png
c7345b3d54e21e97d3e7dd851311a35a34b5bc828a1b8dafcbf5a516a7346464  fig01_system_architecture.pdf
c8d2f5ef7d622d6c86f4596f6fa1810783d703cd2dd7b185a8d9bd8a1762623d  fig02_repair_workflow.png
ff1d85f85559b1e64c5b2d66fb050c8be6b73bfbbc4bb075240a0be6113fa8fc  fig02_repair_workflow.pdf
59353a80a696964136c3aa3a34b67e280cc0037131ce6a0be810c08e9c553f14  fig03_context_builder.png
524b437485caefcc5a4df574d8bd74fe8491b63f9f7be3fc6da3d75be5250d39  fig03_context_builder.pdf
2d1684148c9e1bcf58925cfecb0d2d567d0a1872fe8e61b83d8d371ffadab2ab  fig04_security_guardrails.png
927511515fa760294946d7762009276cb860f322a68401ee3fe69344c7e71d78  fig04_security_guardrails.pdf
4e0218183878206f77ba8ce795b82ac2ec8b9bed8a5a73e3919121ab0f2e5efd  fig05_retry_strategy_comparison.png
363863da1c25fc6e97782d6dccf4bb560231d21e29d8ce11716a4eefc62a8271  fig05_retry_strategy_comparison.pdf
3e8d7beab0b57f341e1a0a3dab6688e3f24bda729b89e3a2c2a57195ed56363d  fig06_model_performance.png
5a7c20d087bc364fc8597f13b9cd3005734a5f2a033d595a30596d63019283d1  fig06_model_performance.pdf
4583719bb8e77a3de22ab9f794ed77c7f48a5ac51b254510b26c1853b2cadf56  fig07_synthetic_real_generalization.png
4403ff5e136728f719b6e9d2dfd6963d4dc3d3d850f5ec46964648a6845afa14  fig07_synthetic_real_generalization.pdf
7870b676ee45c08b3f9671c393952527e36069dc5c78c506e66c5e034b055aaa  fig08_latency_distribution.png
66147e45f6c91b1e96bb5c73ab9d6aeb28527911eabad818d9e543796664fc4a  fig08_latency_distribution.pdf
09435266238fbe06993b9b3818261c4920419d76b165a2f9b715ea00a119a96e  fig09_repair_stage_analysis.png
ecdb9776398eb707e837895f78eb11e428a7e0ecf65fc1f04098985512e9764f  fig09_repair_stage_analysis.pdf
524a692b79c530c3a138ef65784e22117182aa60c312f3ea22aa15ae7ccca386  fig10_failure_taxonomy.png
323bb610afd1a854c6a79de3410e18bb6e600b972968d6647c47a485511843ae  fig10_failure_taxonomy.pdf
```
