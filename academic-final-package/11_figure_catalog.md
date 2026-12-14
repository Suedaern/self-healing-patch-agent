# 11. Şekil kataloğu

Bu katalog, nihai IEEE raporu için seçilen 10 şekli ve elenen adayları listeler. Her seçilmiş şekil `figures/selected/` altında üç biçimde bulunur:

- **PDF:** vektörel, tek sayfa; Arial alt kümeleri gömülü (`/FontFile2`).
- **PNG:** 300 DPI; `pHYs` bloğu 300 DPI olarak yazılmıştır.
- **SVG:** düzenlenebilir kaynak.

Üretim kaynakları `figures/source/` ve `scripts/` altındadır.

**Boyutlar:**

- Tek sütun: 252 pt (3,5 in).
- Çift sütun: 516 pt (7,16 in).
- Yazı boyutu baskıda 6–8 pt'dir. Yoğun diyagramlardaki dipnotlar 6 pt'dir.

**Görsel tasarım:**

- Renkler dataviz referans paletindendir: mavi `#2a78d6`, turuncu `#eb6834`, yeşil `#1baf7a`.
- Siyah-beyaz baskı için kategoriler ayrıca desenle (düz / çapraz / nokta) ve işaretçi biçimiyle (daire / kare / elmas) ayrılır.
- Şekillerde anlamlılık yıldızı yoktur.
- Çubuk eksenleri sıfırdan başlar.
- Sıfır değerler gizlenmez: çubuk çizilmez, ama "0" ya da "0/n" etiketi gösterilir.

**LaTeX kullanımı:** Ortak önsöz:

```latex
\usepackage{graphicx}
\graphicspath{{figures/selected/}}
```

Yollar rapor kök dizinine göredir. LaTeX derlemesi bu ortamda yapılamadı; bkz. `14_final_validation.md`.

---

## Seçim kararları (KEEP / MERGE / OMIT)

| Aday | Karar | Gerekçe |
|---|---|---|
| fig01_system_architecture | **KEEP** | Temel görsel. Gerçek bileşenleri gösterir; canlı çalıştırılmayan GitHub yolları kesik çizgiyle ayrılmıştır. |
| fig02_repair_workflow | **KEEP** | Temel görsel. Kodda doğrulanmış karar noktalarını ve bütün terminal başarısızlık çıkışlarını gösterir. |
| fig03_agent_interaction | **OMIT** | Strateji farkı (Tek / YD / YD+GB) fig02'deki deneme döngüsünde ve Tablo 5'te verilir. Ayrı bir sıralama diyagramı yeni bilgi eklemeyip fig02'yi tekrar ederdi. Deneysel strateji ile final kol A/B/C ayrımı Tablo 4 ve 5'tedir. |
| fig04_context_builder | **KEEP** | v3/v4 kuralları, öncelikler, bütçe ve eksik bağlamın işaretlenmesi yalnızca burada görselleşir. Tek sütundur. |
| fig05_security_guardrails | **KEEP** | Temel görsel. Altı katman, her denetimin kaynak dosyası ve OWASP eşlemesi yer alır. |
| fig06_retry_strategy_comparison | **KEEP** | RQ2'nin birincil sonucudur. Önceden kayıtlı ve post hoc sonuçlar ayrı işaretlenmiştir. |
| fig07_model_performance | **KEEP** | RQ3'ün birincil sonucudur (3B ile 7B karşılaştırması). |
| fig08_synthetic_real_generalization | **KEEP** | Sentetik ve gerçek dünya karşıtlığının ana kanıtıdır. Nedensel olmayan, betimsel bir karşılaştırmadır. |
| fig09_latency_distribution | **KEEP** | Ham süreler mevcut olduğu için dağılımlar kutu grafiğiyle gösterilmiştir; bütün noktalar çizilmiştir. |
| fig10_resource_utilization | **OMIT → Tablo 7** | Bellek ve VRAM, model başına tek skaler değerdir. Grafik yerine tablo daha doğrudur ve çift eksen gerektirmez. Bellek koruması olayları da tabloda ve metinde verilir. |
| fig11_repair_stage_analysis | **KEEP** | Final r3'ün ara metrikleridir. Deneme düzeyi ile yama adımı düzeyi ayrı panellerdedir. Aşamalar iç içe alt küme olmadığından huni grafiği kullanılmamıştır. |
| fig12_failure_taxonomy | **KEEP** | Son durum kodlarının dağılımıdır. Kodlar deneme başına tektir ve örtüşmez. |
| fig13_system_configuration_comparison | **MERGE → fig11** | A/B/C kolları fig11'de yan yana verilir. Ayrı bir şekil aynı sayıları tekrar ederdi. |
| fig14_quality_security_audit | **OMIT → Tablo 9 ve Tablo 8** | Test ve güvenlik bilgileri sayısal grafik için uygun değildir. Brief'in önerdiği gibi tabloyla verilmiştir. |

Seçilen şekil sayısı 10'dur; hedef aralık 7–10'dur.

---

## Şekil 1: fig01_system_architecture

| Alan | Değer |
|---|---|
| Dosya | `figures/selected/fig01_system_architecture.{pdf,png,svg}` (516 × 256 pt) |
| TR başlık | SHPA sistem mimarisi |
| EN başlık | SHPA system architecture |
| Bölüm | III. Sistem Mimarisi ve Yöntem: "Genel mimari ve veri akış şeması" |
| Sütun | Çift (`figure*`) |
| Amaç | Gerçek bileşenleri ve veri akışını göstermek. Deneylerde çalışan yolu, yalnızca testlerle sınanan GitHub yolundan ayırmak. |
| Veri kaynağı | Kaynak kod: `app/` (bileşen–dosya eşlemesi Tablo 1'de); `docs/architecture.md`. |
| Metrik / n | Yok (yapısal şema). |
| Yorum | İki LLM adımı (analiz, yama) vardır. Geri kalan bütün denetimler deterministiktir. Yama ajanı başarısız denemeden sonra en fazla 3 denemeye kadar döner. Yayın, fail-closed kanıt kontrolünden sonra gelir. |
| Sınırlılık | Canlı GitHub webhook alımı ve push/PR yalnızca FakeGitHub ve yerel bare depo ile test edildi (kesik çizgi). Bağlam oluşturucu deneylerde v2 (7C-2, 7D-2, 8B, r3 kol A) veya v4 (r3 kol B/C) idi. İnsan incelemesi sistem dışı bir adımdır. |
| Betik | `scripts/make_diagrams.py` → `fig01()` |
| Doğrulama | VERIFIED: her kutu koddaki bir modüle karşılık gelir (Tablo 1). Görsel olarak incelendi. |
| Yerleşim | "Genel mimari" alt bölümünün ilk paragrafından sonra. |

**Caption (TR).** SHPA sistem mimarisi. Mavi kutular LLM adımlarıdır: analiz ve yama ajanı, yerel Ollama üzerinde Qwen2.5 3B/7B (Q4_K_M). Gri kutular deterministik bileşenlerdir. Başarısız yama, yapılandırılmış geri bildirimle (YD+GB) ya da nötr bildirimle (YD) yeni denemeye döner; en fazla 3 deneme yapılır. Kesik çizgili GitHub girişi ve taslak PR yolu uygulanmıştır, ancak yalnızca FakeGitHub ve yerel bare depo ile test edilmiştir. Merge kararı insana aittir; kodda merge çağrısı yoktur.

```latex
\begin{figure*}[!t]
\centering
\includegraphics[width=\textwidth]{fig01_system_architecture.pdf}
\caption{SHPA sistem mimarisi. Mavi: LLM adımları (Ollama, Qwen2.5 3B/7B Q4\_K\_M); gri: deterministik bileşenler. Kesik çizgili GitHub webhook ve taslak PR yolu uygulanmış, ancak yalnızca FakeGitHub ve yerel bare depo ile test edilmiştir; kodda merge çağrısı yoktur.}
\label{fig:architecture}
\end{figure*}
```

## Şekil 2: fig02_repair_workflow

| Alan | Değer |
|---|---|
| Dosya | `fig02_repair_workflow.*` (516 × 270 pt) |
| TR başlık | Uçtan uca onarım iş akışı ve başarısızlık çıkışları |
| EN başlık | End-to-end repair workflow and failure exits |
| Bölüm | III: "Onarım algoritması" |
| Sütun | Çift (`figure*`) |
| Amaç | Gerçek uygulama sırasını, VERIFIED / FAILED / UNSUPPORTED terminal durumlarını ve koşullu PR'ı göstermek. |
| Veri kaynağı | `app/services/repair_controller.py`, `repair_pipeline.py`, `verification.py`, `prompt_budget.py`, `api/routes/webhooks.py`, `domain/state_machine.py` |
| Metrik / n | Yok. |
| Yorum | Webhook reddi, sınıflandırıcı reddi, bütçe reddi, `is_supported=false` (model reddi), yeniden üretilemeyen hata ve baseline altyapı hatası LLM yama döngüsünden önceki çıkışlardır. Döngü içinde ret, uygulama hatası ve test başarısızlığı yeni denemeye döner. 3 deneme biterse `FAILED (repair_failed)` olur. Kanıt eksikse yayın yapılmaz. |
| Sınırlılık | `fail-closed-v1` yalnızca final r3'te etkindi. 7C-2, 7D-2 ve 8B `verify-v1` ile çalıştı. 12. adım deneylerde hiç çalışmadı: benchmark yürütücüsü PR aşamasına geçmez. Bellek koruması yalnızca benchmark yürütücüsündedir. |
| Betik | `scripts/make_diagrams.py` → `fig02()` |
| Doğrulama | VERIFIED: çıkış kodları kaynak koddan ve arşiv kayıtlarından alındı (`prompt_budget_exceeded`, `failure_not_reproduced`, `baseline_*`, `repair_failed`). |
| Yerleşim | "Onarım algoritması" alt bölümünün başında, Tablo 5'ten önce. |

**Caption (TR).** Uçtan uca onarım iş akışı. Turuncu kutular terminal başarısızlık çıkışlarıdır. Üst sıradaki adımlar LLM yama döngüsünden öncedir. Alt sıra deneme döngüsüdür: her deneme temiz çalışma alanında başlar. Reddedilen, uygulanamayan ya da testte başarısız olan yama deneme bütçesinden düşer. VERIFIED, ancak baseline ve yamalı test kanıtı tutarlıysa verilir. Taslak PR adımı deneylerde çalıştırılmamıştır.

```latex
\begin{figure*}[!t]
\centering
\includegraphics[width=\textwidth]{fig02_repair_workflow.pdf}
\caption{Uçtan uca onarım iş akışı. Turuncu: terminal başarısızlık çıkışları. Alt sıra en fazla 3 denemelik onarım döngüsüdür; her deneme temiz çalışma alanında başlar. VERIFIED yalnızca baseline ve yamalı test kanıtı tutarlıysa verilir (fail-closed-v1). Kesik çizgili PR adımı deneylerde çalıştırılmamıştır.}
\label{fig:workflow}
\end{figure*}
```

## Şekil 3: fig04_context_builder

| Alan | Değer |
|---|---|
| Dosya | `fig04_context_builder.*` (252 × 403 pt) |
| TR başlık | Bağlam oluşturucu v4: aday seçimi, bütçe ve istem sınırı |
| EN başlık | Context builder v4: candidate selection, budget and prompt limit |
| Bölüm | III: "AST tabanlı denetim" ve "İstem mühendisliği" |
| Sütun | Tek (`figure`) |
| Amaç | Traceback analizini, ast ile tanım ve bağımlılık çözümlemesini, öncelikleri, bütçeyi, özet görünümü ve eksik bağlam kaydını (`dropped`, `unresolved`) göstermek. |
| Veri kaynağı | `app/services/context_builder_v3.py` (modül açıklaması ve `P_*` sabitleri), `app/services/prompt_budget.py`; `docs/context-builder-v3.md` |
| Metrik / n | Bağlam bütçesi 3500 token; tam istem ≤ 6144 token. |
| Yorum | Kod içe aktarılmaz veya çalıştırılmaz; yalnızca `ast` kullanılır. Hiçbir satır sessizce kesilmez. |
| Sınırlılık | v4 yalnızca final r3 kol B ve C'de kullanıldı. 7C-2, 7D-2, 8B ve kol A v2 ile çalıştı. Final r3 kol B ile C, bağlam dışındaki bileşenlerde de farklıdır; bileşen etkisi ayrıştırılamaz. |
| Betik | `scripts/make_diagrams.py` → `fig04()` |
| Doğrulama | VERIFIED: kural etiketleri ve öncelikler koddaki sabitlerle aynıdır. |
| Yerleşim | "Context Builder" paragrafından sonra. |

**Caption (TR).** Bağlam oluşturucu v4 (v3 kuralları ve özet görünüm). Adaylar öncelik gruplarına göre sıralanır (P0 traceback → P5 yedek) ve iki geçişte 3500 token'lık bağlam bütçesine yerleştirilir. Çıkarılan her satır aralığı nedeniyle kaydedilir. Tam istem bütçesi kritik hata konumunu hiçbir zaman çıkarmaz; istem sığmıyorsa LLM çağrısı yapılmaz.

```latex
\begin{figure}[!t]
\centering
\includegraphics[width=\columnwidth]{fig04_context_builder.pdf}
\caption{Bağlam oluşturucu v4. Adaylar öncelik grubuna göre seçilir ve iki geçişte 3500 token'lık bütçeye yerleştirilir; çıkarılan satırlar gerekçesiyle kaydedilir. Tam istem bütçesi (prompt-budget-v1) kritik hata konumunu korur; istem sığmazsa LLM çağrısı yapılmaz. v4 yalnızca final r3 kol B/C'de kullanılmıştır.}
\label{fig:context}
\end{figure}
```

## Şekil 4: fig05_security_guardrails

| Alan | Değer |
|---|---|
| Dosya | `fig05_security_guardrails.*` (516 × 322 pt) |
| TR başlık | Katmanlı güvenlik denetimleri ve kaynak kod karşılıkları |
| EN başlık | Layered security guardrails and their source files |
| Bölüm | III: "Güvenlik ve Guardrail katmanı" (ayrıca IV: "Güvenlik denetimleri") |
| Sütun | Çift (`figure*`) |
| Amaç | 6 katmanı, her denetimin kodunu ve OWASP LLM 2025 eşlemesini tek bakışta vermek. |
| Veri kaynağı | Şekilde adı geçen dosyalar; ayrıntı `06_security_and_owasp.md` ve Tablo 8'de. |
| Metrik / n | Yok. |
| Yorum | Politikalar deterministik Python kodudur. Webhook'ta sır yoksa istek reddedilir (fail-closed); yineleme reddi teslimat kimliğine göredir. |
| Sınırlılık | OWASP eşlemesi kavramsaldır; sızma testi yapılmadı. Replay koruması zaman penceresi içermez. ast sözdizimi kontrolü yalnızca safe-v2'dedir (r3 kol C). OPA/Rego kullanılmadı. Katman 1 ve 6'nın GitHub tarafı canlı çalıştırılmadı. |
| Betik | `scripts/make_diagrams.py` → `fig05()` |
| Doğrulama | VERIFIED: her denetim ilgili dosyada okundu; kod parçaları `appendix/security_code/` altında. |
| Yerleşim | "Güvenlik ve Guardrail katmanı" alt bölümünün başında. |

**Caption (TR).** Katmanlı güvenlik denetimleri. Güvenilmeyen girdi (CI logu, depo içeriği, LLM çıktısı) sırayla altı katmandan geçer. Her katman ret durumunda kapalı kalır (fail-closed). Sağ sütun, OWASP Top 10 for LLM Applications 2025 ile kavramsal eşlemedir; ayrı bir saldırı testi yapılmamıştır. Politikalar Python kodudur; OPA/Rego kullanılmamıştır.

```latex
\begin{figure*}[!t]
\centering
\includegraphics[width=\textwidth]{fig05_security_guardrails.pdf}
\caption{Katmanlı güvenlik denetimleri ve kaynak dosyaları. Her katman ret durumunda kapalı kalır (fail-closed). OWASP LLM 2025 sütunu kavramsal bir eşlemedir; sızma testi yapılmamıştır. Politikalar deterministik Python kodudur (OPA/Rego kullanılmamıştır). Katman 1 ve 6'nın GitHub tarafı yalnızca FakeGitHub/yerel bare depo ile test edilmiştir.}
\label{fig:security}
\end{figure*}
```

## Şekil 5: fig06_retry_strategy_comparison

| Alan | Değer |
|---|---|
| Dosya | `fig06_retry_strategy_comparison.*` (252 × 358 pt) |
| TR başlık | Yeniden deneme stratejilerinin karşılaştırılması (FAZ 7C-2) |
| EN başlık | Comparison of retry strategies (Phase 7C-2) |
| Bölüm | IV: "Yeniden deneme stratejileri" |
| Sütun | Tek (`figure`) |
| Amaç | RQ2. (a) Strateji başına E2E, Strict ve ilk deneme başarısı (k etiketli). (b) Eşleşik vaka düzeyi farklar ve %95 GA. |
| Veri kaynağı | `experiments/archive/strategy-ablation-v1-1/strategy_analysis.json` (birincil), `supplementary_analysis.json` (post hoc), `trials.csv` → `data/figure_data/fig06_*.csv` |
| Metrikler | E2E RSR, Strict RSR, ilk deneme başarısı; vaka ortalaması farkı, eşleşik işaret çevirme permütasyonu (tam), Holm. |
| n | 49 vaka × 3 tekrar = 147 deneme / strateji. Strict paydası 144 / 144 / 146. |
| Yorum | YD−Tek E2E +0,075 [0,020; 0,136], p = 0,027, Holm p = 0,055: düzeltilmiş eşikte anlamlı değildir. Geri bildirim eklemek (YD+GB−YD) başarıyı artırmadı: −0,048 [−0,116; 0,014]. İlk deneme başarısı stratejiler arasında farksızdır. Bu, aradaki farkın yeniden denemeden geldiğiyle tutarlıdır. |
| Sınırlılık | Strict ve ilk deneme analizleri post hoc'tur (errata E2). Sessiz HTTP yeniden denemeleri (errata E1) kaydedildi. Tek model (3B), sentetik benchmark. |
| Betik | `scripts/build_data.py` → `scripts/make_charts.py` → `fig06()` |
| Doğrulama | VERIFIED: 9 k/n etiketi CSV ile birebir aynıdır (`data/figure_qc.json`). Farklar arşivdeki değerlerdir. |
| Yerleşim | "Yeniden deneme stratejileri" sonuç paragrafından hemen sonra, Tablo 6'dan önce. |

**Caption (TR).** Yeniden deneme stratejileri (FAZ 7C-2; Qwen2.5-3B; shpa-bench 1.0.0; 49 vaka × 3 tekrar). (a) Başarı oranları; çubuk üstündeki sayılar başarılı deneme sayısıdır. (b) Eşleşik vaka düzeyi farklar ve %95 güven aralıkları. Dolu daireler önceden kayıtlı E2E karşılaştırmalarıdır; parantezdeki değerler Holm düzeltmelidir. Elmaslar deney sonrası (post hoc) analizlerdir ve doğrulayıcı değildir.

```latex
\begin{figure}[!t]
\centering
\includegraphics[width=\columnwidth]{fig06_retry_strategy_comparison.pdf}
\caption{Yeniden deneme stratejileri (FAZ 7C-2; Qwen2.5-3B; 49 vaka $\times$ 3 tekrar). (a) Başarı oranları; sayılar başarılı deneme sayısıdır. (b) Eşleşik vaka düzeyi farklar ve \%95 GA; daireler önceden kayıtlı, elmaslar post hoc (doğrulayıcı değil). Parantezde Holm düzeltmeli p.}
\label{fig:strategies}
\end{figure}
```

## Şekil 6: fig07_model_performance

| Alan | Değer |
|---|---|
| Dosya | `fig07_model_performance.*` (252 × 259 pt) |
| TR başlık | Qwen2.5-3B ve Qwen2.5-7B onarım performansı (FAZ 7D-2) |
| EN başlık | Repair performance of Qwen2.5-3B vs. Qwen2.5-7B (Phase 7D-2) |
| Bölüm | IV: "Model karşılaştırmaları" |
| Sütun | Tek (`figure`) |
| Amaç | RQ3. Başarı oranları ve eşleşik farklar. |
| Veri kaynağı | `experiments/archive/model-comparison-v1-1/model_analysis.json`, `trials.csv` → `fig07_*.csv` |
| Metrikler | E2E (birincil), ilk deneme ve Strict (ikincil, düzeltmesiz); eşleşik işaret çevirme permütasyonu (Monte Carlo). |
| n | 49 vaka × 3 tekrar = 147 deneme / model. Strict 3B paydası 141. |
| Yorum | 7B E2E 89/147 (0,605), 3B 58/147 (0,395); fark +0,211 [0,047; 0,381], p = 0,022. İlk deneme farkı +0,272 [0,109; 0,435]. |
| Sınırlılık | Tek donanım (GTX 1650 4 GB); 7B kısmen CPU'da çalıştı. Sentetik benchmark. İkincil karşılaştırmalar düzeltmesizdir. Maliyet ve süre Tablo 7'dedir. |
| Betik | `make_charts.py` → `fig07()` |
| Doğrulama | VERIFIED: 6 k/n etiketi CSV ile aynıdır. |
| Yerleşim | "Model karşılaştırmaları" ilk paragrafından sonra. |

**Caption (TR).** Model karşılaştırması (FAZ 7D-2; YD stratejisi; shpa-bench 1.0.0; 49 vaka × 3 tekrar / model). (a) Başarı oranları ve başarılı deneme sayıları. (b) 7B−3B eşleşik vaka düzeyi farkları ve %95 GA. E2E önceden kayıtlı birincil sonuçtur; ilk deneme ve Strict ikincildir ve çoklu karşılaştırma için düzeltilmemiştir.

```latex
\begin{figure}[!t]
\centering
\includegraphics[width=\columnwidth]{fig07_model_performance.pdf}
\caption{Model karşılaştırması (FAZ 7D-2; geri bildirimsiz yeniden deneme; 49 vaka $\times$ 3 tekrar/model). (a) Başarı oranları ve başarılı deneme sayıları. (b) 7B$-$3B eşleşik farklar ve \%95 GA. E2E önceden kayıtlı birincil sonuçtur; diğerleri ikincil ve düzeltmesizdir.}
\label{fig:models}
\end{figure}
```

## Şekil 7: fig08_synthetic_real_generalization

| Alan | Değer |
|---|---|
| Dosya | `fig08_synthetic_real_generalization.*` (252 × 230 pt) |
| TR başlık | Sentetik ve gerçek dünya benchmark'larında E2E onarım oranı |
| EN başlık | E2E repair rate on synthetic vs. real-world benchmarks |
| Bölüm | IV: "Sentetik ve gerçek dünya deneyleri" |
| Sütun | Tek (`figure`) |
| Amaç | Sentetikten gerçek dünyaya genelleme açığını göstermek. |
| Veri kaynağı | 7C-2, 7D-2 ve 8B `trials.csv`; final r3 `results/trials_long.csv` → `fig08_generalization.csv` |
| Metrik | E2E oranı (deneme). %95 aralıklar post hoc ve betimseldir: başarılı hücrelerde vaka kümeli bootstrap (10 000 örnek, seed 20261214); sıfır başarılı hücrelerde vaka düzeyi Wilson. |
| n | 147 / 147 / 147; 8B 36 / 36 (12 vaka); pilot r3 12 / 12 (4 vaka); değerlendirme r3 9 / 9 (3 vaka). |
| Yorum | Sentetik vakalarda 0,37–0,61; gerçek OSS vakalarında hiçbir doğrulanmış onarım yok (0/36, 0/36, 0/24, 0/18). |
| Sınırlılık | Kontrollü nedensel karşılaştırma değildir: benchmark, sistem sürümü (v2/verify-v1 ↔ SHPA-v2 r3) ve vaka sayısı farklıdır. 8B vakaları sonraki geliştirmede incelendi (†): holdout değildir. Final r3 kolları birleştirildi (kol başına n çok küçük). |
| Betik | `make_charts.py` → `fig08()`; aralıklar `build_data.py` |
| Doğrulama | VERIFIED: 9 k/n etiketi CSV ile aynıdır. |
| Yerleşim | "Sentetik ve gerçek dünya deneyleri" bölümünün başında. |

**Caption (TR).** Sentetik (shpa-bench 1.0.0) ve gerçek dünya (shpa-validation 1.0.0 / 2.1.0) deneylerinde E2E onarım oranı. Aralıklar betimsel ve post hoc'tur: başarılı hücrelerde vaka kümeli bootstrap, sıfır başarılı hücrelerde vaka düzeyi Wilson %95. Karşılaştırma nedensel değildir: benchmark, sistem sürümü ve örneklem farklıdır. † FAZ 8B vakaları sonraki geliştirmede incelenmiştir ve bağımsız holdout değildir.

```latex
\begin{figure}[!t]
\centering
\includegraphics[width=\columnwidth]{fig08_synthetic_real_generalization.pdf}
\caption{Sentetik ve gerçek dünya deneylerinde E2E onarım oranı. Aralıklar betimsel ve post hoc'tur (vaka kümeli bootstrap; sıfır başarıda vaka düzeyi Wilson). Benchmark, sistem sürümü ve örneklem farklı olduğundan karşılaştırma nedensel değildir. $\dagger$ FAZ 8B vakaları geliştirmede incelenmiştir; holdout değildir.}
\label{fig:generalization}
\end{figure}
```

## Şekil 8: fig09_latency_distribution

| Alan | Değer |
|---|---|
| Dosya | `fig09_latency_distribution.*` (252 × 296 pt) |
| TR başlık | Gecikme dağılımları: deneme, LLM, Docker testi ve model yükleme |
| EN başlık | Latency distributions: trial, LLM, Docker test and model load |
| Bölüm | IV: "Kod kalitesi ve performans metrikleri" |
| Sütun | Tek (`figure`) |
| Amaç | 3B/7B gecikme dağılımları; medyan ve çeyrekler. |
| Veri kaynağı | 7D-2 `trials.csv` ve `test.csv` (a–c); final r3 (d) → `fig09_latency.csv`, `fig09_latency_summary.csv` |
| Metrik | Kutu: Ç1–medyan–Ç3; bıyıklar 1,5 IQR (Tukey). Bütün gözlemler noktayla çizilmiştir; aykırı değer çıkarılmadı. |
| n | (a, b) 147 / 147 deneme; (c) 245 / 270 test koşusu; (d) 20 / 20 yükleme. |
| Yorum | Medyan deneme süresi 3B'de 31,0 s, 7B'de 104,8 s. Docker testi yaklaşık 1,4 s ile ihmal edilebilir. Fark LLM üretim süresinden gelir. |
| Sınırlılık | Kurulum hatası olan 61 test koşusunun süresi kayıtlı değildir ve (c)'de yoktur. 7D-2'de model önceden yüklendiği için yükleme süresi final r3'ten alındı. Tek donanım. Zaman aşımına uğrayan deneme yoktur; `llm_timeouts` = 0. |
| Betik | `make_charts.py` → `fig09()` |
| Doğrulama | VERIFIED: 8 kutunun medyan/Ç1/Ç3/n değerleri özet CSV ile aynıdır. |
| Yerleşim | Tablo 7'den hemen önce. |

**Caption (TR).** Gecikme dağılımları. (a) Uçtan uca deneme süresi, (b) LLM sağlayıcı süresi, (c) Docker test koşusu (FAZ 7D-2), (d) model yükleme (final r3). Kutular çeyrekleri, kalın çizgi medyanı, bıyıklar 1,5 IQR'ı gösterir. Bütün gözlemler noktayla çizilmiştir; aykırı değer çıkarılmamıştır. Kurulum hatası olan 61 test koşusunun süresi kayıtlı değildir.

```latex
\begin{figure}[!t]
\centering
\includegraphics[width=\columnwidth]{fig09_latency_distribution.pdf}
\caption{Gecikme dağılımları: (a) deneme, (b) LLM sağlayıcı, (c) Docker test koşusu (FAZ 7D-2), (d) model yükleme (final r3). Kutular çeyrekleri, bıyıklar 1{,}5 IQR'ı gösterir; tüm gözlemler çizilmiştir. Kurulum hatalı 61 test koşusunun süresi kayıtlı değildir.}
\label{fig:latency}
\end{figure}
```

## Şekil 9: fig11_repair_stage_analysis

| Alan | Değer |
|---|---|
| Dosya | `fig11_repair_stage_analysis.*` (516 × 351 pt) |
| TR başlık | Onarım aşamalarının ara metrikleri (final r3, kol A/B/C) |
| EN başlık | Intermediate repair-stage metrics (final r3, arms A/B/C) |
| Bölüm | IV: "Sentetik ve gerçek dünya deneyleri" / "Denetim testleri" |
| Sütun | Çift (`figure*`) |
| Amaç | Başarısızlığın hangi aşamada yoğunlaştığını göstermek. Geliştirme pilotu ve bağımsız değerlendirme ayrı panellerdedir. |
| Veri kaynağı | `experiments/final-results/results/trials_long.csv` → `fig11_stages.csv` |
| Metrik | Deneme düzeyi (payda: kol başına desteklenen deneme: pilot 8, değerlendirme 6) ve yama adımı düzeyi (payda: üretilen yama adımı). |
| n | Pilot: 3 × 8 deneme, 58 yama adımı. Değerlendirme: 3 × 6 deneme, 33 yama adımı. |
| Yorum | Kollar LLM'e ulaşmada eşittir; ayrışma doğru dosya ve yama uygulama aşamasındadır. Hiçbir kolda VERIFIED yoktur. Kol C'de güvenlik reddi 0'dır; A ve B'de 6/13, 6/24, 5/12, 6/12. |
| Sınırlılık | Kollar birden fazla bileşende farklıdır (bağlam, istem, bütçe, uygulama politikası); tekil bileşen etkisi iddia edilemez. Huni kullanılmadı, çünkü aşamalar iç içe alt küme değildir. n çok küçüktür; aralık verilmedi. |
| Betik | `make_charts.py` → `fig11()` |
| Doğrulama | VERIFIED: 54 sıfır olmayan k/n etiketi ve 12 sıfır etiketi CSV ile aynıdır. |
| Yerleşim | Final r3 sonuç paragrafından sonra, fig12'den önce. |

**Caption (TR).** Final r3 deneylerinde onarım aşamalarının ara metrikleri. Kollar A/B/C sistem yapılandırmalarıdır; 7C-2 stratejileriyle karıştırılmamalıdır. (a) Deneme düzeyi: payda, kol başına desteklenen denemedir. (b) Yama adımı düzeyi: payda, üretilen yama adımıdır. Düzeyler farklı paydalara sahiptir ve aşamalar iç içe alt küme değildir. Kollar birden fazla bileşende farklı olduğundan tekil bileşen etkisi çıkarılamaz.

```latex
\begin{figure*}[!t]
\centering
\includegraphics[width=\textwidth]{fig11_repair_stage_analysis.pdf}
\caption{Final r3 ara metrikleri (kol A/B/C = sistem yapılandırması). (a) Deneme düzeyi (payda: kol başına desteklenen deneme). (b) Yama adımı düzeyi (payda: yama adımı). Paydalar farklıdır ve aşamalar iç içe değildir. Kollar birden fazla bileşende farklı olduğundan tekil bileşen etkisi çıkarılamaz.}
\label{fig:stages}
\end{figure*}
```

## Şekil 10: fig12_failure_taxonomy

| Alan | Değer |
|---|---|
| Dosya | `fig12_failure_taxonomy.*` (516 × 283 pt) |
| TR başlık | Deneme sonuçlarının dağılımı (son durum kodu) |
| EN başlık | Distribution of trial outcomes (final outcome code) |
| Bölüm | V: "Deneysel bulguların yorumlanması" |
| Sütun | Çift (`figure*`) |
| Amaç | Başarısızlık belirtilerinin deneyler ve modeller arasında karşılaştırılması. |
| Veri kaynağı | `outcome_family` alanı (`outcome-taxonomy-v1`) → `fig12_outcomes.csv` |
| Metrik | Deneme oranı; çubuk etiketi = deneme sayısı. |
| n | 147, 147, 36, 36, 24, 18. |
| Yorum | Sentetik vakalarda baskın başarısızlık geçersiz/reddedilen yamadır. Gerçek vakalarda başarısızlık analiz, çıktı sınırı ve sınıflandırıcı aşamalarına yayılır. Değerlendirme r3'te 6/18 deneme sınıflandırıcı tarafından reddedildi: desteklenen xmltodict vakası (yanlış ret). |
| Sınırlılık | Kategori, gözlenen son belirtidir; kök neden değildir. Her denemenin tek bir son kodu vardır; kategoriler örtüşmez, ama bir denemede birden çok aşamada sorun olabilir. "Sağlayıcı / bütçe reddi" iki nedeni birleştirir. 7D-2'deki 4 deneme Ollama HTTP 500 hatasıdır ("token repeat limit"). r3'teki 2 bütçe reddi desteklenmeyen pyasn1 vakasındadır; bu panellerde yalnızca desteklenen denemeler sayıldığı için görünmez. |
| Betik | `make_charts.py` → `fig12()` |
| Doğrulama | VERIFIED: 35 k/n etiketi CSV ile aynıdır. |
| Yerleşim | "Deneysel bulguların yorumlanması" altında, başarısızlık analizi paragrafından önce. |

**Caption (TR).** Deneme sonuçlarının son durum koduna göre dağılımı. Her deneme tek bir kategoriye girer; kategori kök neden değil, gözlenen son belirtidir. Sayılar deneme sayısıdır. FAZ 7D-2 sentetik, FAZ 8B ve r3 gerçek dünya deneyleridir. r3 panelleri kol ve modelleri birleştirir.

```latex
\begin{figure*}[!t]
\centering
\includegraphics[width=\textwidth]{fig12_failure_taxonomy.pdf}
\caption{Deneme sonuçlarının son durum koduna göre dağılımı (outcome-taxonomy-v1). Her deneme tek bir kategoriye girer; kategori kök neden değil, gözlenen son belirtidir. FAZ 7D-2 sentetik, FAZ 8B ve r3 gerçek dünya deneyleridir; r3 panelleri kol ve modelleri birleştirir.}
\label{fig:outcomes}
\end{figure*}
```
