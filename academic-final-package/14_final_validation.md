# 14. Son doğrulama

Kontroller 2026-12-14'te yapıldı. Yapılmayan bir kontrol PASSED olarak gösterilmedi.

**Sonuç değerleri:**

- PASSED: kontrol yapıldı, sorun yok.
- NOT_EXECUTED: kontrol yapılamadı.
- NOTE: kontrol yapıldı, açıklama gerektiren bir durum var.

## 14.1 Kalite kontrol listesi

| # | Kontrol | Yöntem | Sonuç |
|---|---|---|---|
| 1 | Şekillerin veri kaynakları | Her veri şeklinin girdisi `data/figure_data/*.csv`; `build_data.py` arşivlerden üretir | PASSED |
| 2 | Şekil değerleri ↔ CSV | `check_figures.py`: SVG etiketleri ile CSV satırları (fig06, 07, 08, 09, 11, 12); fig11 sıfır etiketleri ayrıca sayıldı | PASSED (6/6; `data/figure_qc.json`) |
| 3 | Tablo değerleri ↔ şekil değerleri | Tablo 6 ve fig06/fig07 aynı karşılaştırma CSV'lerinden üretilir; Tablo 7/10 değerleri `verified_metrics.csv` ile aynı | PASSED |
| 4 | Önceki raporlarla tutarlılık | 19 çapraz kontrol (`data/verification_checks.json`) | PASSED (19/19) |
| 5 | Arşiv bütünlüğü | 37 SHA256SUMS dosyası, 1029 girdi; dondurma manifesti 22/22 | PASSED |
| 6 | Yeniden üretilebilirlik | Betik zinciri baştan çalıştırıldı; 89 çıktı dosyasının hash'i karşılaştırıldı | PASSED (bkz. §14.2) |
| 7 | Görsel inceleme | 10 PNG tek tek açılarak incelendi | PASSED |
| 8 | Türkçe karakterler | PNG/PDF'lerde ı, ş, ğ, ü, ö, ç, İ görsel olarak doğrulandı; PDF'lerde gömülü Arial alt kümeleri | PASSED |
| 9 | Eksen ve etiket taşması | Görsel inceleme; düzeltmeler: fig01 etiketleri, fig02 ana hat genişliği, fig04 yüksekliği, fig05 sütunları | PASSED |
| 10 | Siyah-beyaz okunabilirlik | fig11 ve fig12 gri tonlamaya çevrilerek incelendi; kollar desenle ayrılır, kategorik şekiller doğrudan etiketlidir. Şemalarda LLM/çıkış kutuları ayrıca kesik çizgi ve kenarlıkla ayrılır | PASSED |
| 11 | IEEE sütun genişliği | SVG genişlikleri 252 pt (tek sütun) ve 516 pt (çift sütun); PNG 300 DPI | PASSED |
| 12 | LaTeX referans yolları | 10 `\includegraphics` yolu `figures/selected/` içinde mevcut; 21 etiket (10 şekil + 11 tablo), yineleme yok | PASSED |
| 13 | LaTeX derleme | Ortamda pdflatex/xelatex/lualatex/tectonic yok | **NOT_EXECUTED** |
| 14 | Hassas bilgi taraması | §14.4 | PASSED |
| 15 | Dondurulmuş dosyalar değişmedi | `git diff` (app, scripts, tests, configs, experiments) boş; freeze manifesti 22/22 | PASSED |
| 16 | Yeni LLM çağrısı yapılmadı | Betiklerde LLM istemcisi yok; Ollama çağrılmadı; arşiv DB'leri salt okunur açıldı | PASSED |
| 17 | Yeni deney yapılmadı | `experiments/` altında değişiklik yok; yeni arşiv yok | PASSED |
| 18 | Paket betiklerinin kod kalitesi | `ruff check` ve `ruff format --check` (`scripts/ruff.toml`) | PASSED |
| 19 | Proje statik analizi | ruff, mypy (`data/static_checks.txt`) | PASSED |
| 20 | Proje test koşusu | Bu fazda çalıştırılmadı (yalnızca toplama) | **NOT_EXECUTED** (`13` E1) |

## 14.2 Yeniden üretilebilirlik ayrıntısı

Sıra: `verify_integrity`, `build_data`, `make_charts`, `make_diagrams`, `render_figures`, `check_figures`, `build_tables`, `build_appendix`.

| Çıktı türü | Sonuç |
|---|---|
| CSV (22), JSON (12), TeX (11), SVG (20), TXT (1), üretilen README'ler (3): 69 dosya | Bayt düzeyinde aynı |
| PNG (10) | Bayt düzeyinde aynı |
| PDF (10) | Yalnızca `/CreationDate`, `/ModDate` ve `/ID` meta verisi farklı; bunlar çıkarıldığında bayt düzeyinde aynı |

Elle yazılan `.md` belgeleri bu karşılaştırmaya dahil değildir.

## 14.3 Manifestler

- `manifests/sha256_manifest.txt`: paketteki bütün paylaşılabilir dosyaların SHA256 değerleri (önbellekler ve manifestin kendisi hariç).
- `manifests/provenance_manifest.json`: depo durumu, üretici betikler ve paketin kaynak olarak gösterdiği 63 depo dosyasının güncel SHA256 değerleri. Bütün kaynaklar bulundu.
- İkisi de `scripts/build_manifests.py` ile, bütün diğer betiklerden sonra üretilir.

## 14.4 Hassas bilgi taraması

Kapsam: paketin bütün metin dosyaları.

| Aranan | Sonuç |
|---|---|
| Git yazar adı ve e-postası | 0 eşleşme |
| Yerel kullanıcı adı | 0 eşleşme |
| E-posta adresi deseni | 0 eşleşme |
| Kullanıcı dizini yolu (`X:\Users\…`, `/home/…`) | Yalnızca anonimleştirme kuralını açıklayan satır (`appendix/agent_logs/README.md`) |
| Token/anahtar desenleri (GitHub, `sk-`, AWS, özel anahtar) | Yalnızca anonimleştirme deseni tanımları (`build_appendix.py`, ajan günlüğü README) |
| Ajan günlüklerinde anonimleştirme değiştirmesi | 0 (gerek olmadı) |

`build_appendix.py` içindeki yerel proje yolu deseni çalışma anında depo konumundan türetilir; betikte sabit yerel yol yoktur.

**ZIP dışında bırakılanlar:** `scripts/__pycache__/`, `scripts/.ruff_cache/`, ham arşivler, model ağırlıkları, Docker imajları, sanal ortam.

## 14.5 Faz sonucu

| Alan | Durum |
|---|---|
| Kanıt paketi (belgeler, şekiller, tablolar, ekler, betikler, manifestler) | Tamamlandı |
| Doğrulanmış sonuçlar | Arşivlerle tutarlı |
| Eksik kanıtlar | `13_missing_evidence.md` (E1–E7, U1–U3) |
| **Genel durum** | **PARTIAL** |

Eksik kanıtlar kapatılmadan genel durum PASSED olarak verilmemelidir.
