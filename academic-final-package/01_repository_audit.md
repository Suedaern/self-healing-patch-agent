# 01. Depo ve dondurma denetimi

Bu denetim FAZ 9'da (2026-12-14) salt okunur olarak yapıldı. Kaynak kod, deney arşivleri ve dondurma dosyaları değiştirilmedi. Makine tarafından üretilen kanıt `data/integrity_report.json` dosyasındadır (`scripts/verify_integrity.py`).

## 1.1 Depo durumu

| Öğe | Değer | Durum |
|---|---|---|
| Dal | `main` | VERIFIED |
| HEAD | `a806ac37d29500dd1d4be57da882b81f24eeaba1` | VERIFIED |
| Dondurma kaynak commit'i | `8dd84998ad6dd21683411a14fadba8e149e52798` | VERIFIED |
| Dondurmadan bu yana `app/`, `scripts/`, `tests/`, `configs/` farkı | boş | VERIFIED |
| Çalışma ağacında `app/`, `scripts/`, `tests/`, `experiments/` farkı | boş | VERIFIED |
| İzlenmeyen dosyalar | yalnızca `academic-final-package/` | VERIFIED |
| Uzak depoya push / PR / merge | yapılmadı | VERIFIED |

## 1.2 Arşiv bütünlüğü

| Kontrol | Sonuç |
|---|---|
| `SHA256SUMS` dosyaları (`experiments/`) | 37 dosya, 1029 girdi; uyuşmazlık 0, eksik 0 |
| `experiments/final-results/freeze/freeze_manifest.json` | 22/22 dosya eşleşti; `passed = true`; `llm_calls_made = 0` |
| SQLite veritabanları | `mode=ro&immutable=1` ile açıldı; yazma yapılmadı |

Dosya bazında sonuçlar `data/integrity_report.json` içindeki `per_sums_file` alanındadır.

## 1.3 İncelenen arşivler

| Faz | Arşiv | Kullanım |
|---|---|---|
| 7C-2 | `experiments/archive/strategy-ablation-v1-1/` | Strateji karşılaştırması (441 deneme) |
| 7D-2 | `experiments/archive/model-comparison-v1-1/` | Model karşılaştırması (294 deneme) |
| 8B | `experiments/archive/validation-v1-1/` | Gerçek dünya doğrulaması (72 deneme) |
| Final r3 | `experiments/final-results/` (pilot ve değerlendirme r3 kolları) | Pilot 30 deneme (24 desteklenen), değerlendirme 24 deneme (18 desteklenen) |
| Errata | `experiments/errata/strategy-ablation-v1-1/` | E1 (sessiz HTTP yeniden denemeleri), E2 (Strict post hoc) |

Önceki ve kaynak arşivler (ör. `feedback-ablation-v2-1`, `comparison-v1-confirm-vs-v2`) yalnızca bütünlük için doğrulandı. Sonuç olarak raporlanmadılar.

## 1.4 Geliştirme geçmişi

- `git log`: 50 commit (2026-11-14 – 2026-11-21), Conventional Commits biçiminde, fazlara bölünmüş.
- 50 commit'in tamamında `Co-Authored-By: Claude` satırı vardır. Bu, YZ destekli geliştirmenin açık kaydıdır (bkz. `09_ethics_and_ai_disclosure.md`).
- Yazar kimliği bu pakette paylaşılmadı.

## 1.5 Ortam (deneylerin çalıştığı)

| Bileşen | Değer |
|---|---|
| CPU / RAM | Intel i5-10300H / 16 GB |
| GPU | NVIDIA GTX 1650 4 GB (sürücü 552.44) |
| İşletim sistemi | Windows 10 22H2 |
| LLM çalışma zamanı | Ollama 0.40.15 |
| Modeller | `qwen2.5:3b-instruct-q4_K_M`, `qwen2.5:7b-instruct-q4_K_M` |
| Üretim ayarları | temperature 0, seed 42 (tekrar başına), num_ctx 8192, çıktı 2048 token, zaman aşımı 600 s |
| Test izolasyonu | Docker 29.9.2, imaj `self-healing-test-runner:py3.13` |
| Python | 3.13.3 |

Kaynak: Tablo 2 (`tables/csv/tab02_environment_and_model_parameters.csv`) ve arşivdeki çalışma yapılandırmaları.

## 1.6 Belge–kod tutarsızlıkları

| Konu | Belge | Kod | Etki |
|---|---|---|---|
| Analiz DTO alan adı | `docs/architecture.md` alanı `is_fixable` olarak anar | `app/agents/output_models.py` `AnalysisResult.is_supported` | Paket boyunca koddaki ad (`is_supported`) kullanıldı. Raporda kod adı kullanılmalıdır. |
| RQ numaralandırması | `docs/research-questions.md`: RQ1 model başarısı, RQ3 yama formatı (BLOCK_REPLACEMENT / UNIFIED_DIFF), RQ4 ödünleşim | `docs/model-comparison-protocol.md` ve 7D-2 arşiv yapılandırması model karşılaştırmasını "RQ3" olarak adlandırır | Paket arşivdeki adı (7D-2 = RQ3) izler. Raporda RQ listesi tek bir numaralandırmaya bağlanmalıdır (bkz. `12_report_integration_guide.md`). Format karşılaştırması (research-questions RQ3) ve kategori analizi (RQ5) için bu pakette doğrulanmış sonuç yoktur. |

Bu tutarsızlıklar bu fazda düzeltilmedi, çünkü depo belgeleri dondurulmuş içeriğin parçasıdır.

## 1.7 Eksik belge türleri

- **SRS (IEEE 830 / ISO 29148):** depoda yoktur. `docs/research-questions.md` ve faz protokolleri gereksinimleri kısmen tanımlar. Durum: NOT_IMPLEMENTED.
- **SDD:** `docs/architecture.md` SDD benzeri bir belgedir. Standart uyumu iddia edilmez. Durum: PARTIALLY_SUPPORTED.
