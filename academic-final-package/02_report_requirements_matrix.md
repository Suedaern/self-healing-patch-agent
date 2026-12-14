# 02. Rapor gereksinimleri matrisi

Bu belge iki şeyi eşler:

1. Final rapor yapısındaki (I–VI, EK-A) her alt başlık için pakette hangi kanıtın bulunduğunu.
2. Resmi değerlendirme kriterlerine göre her gereksinimin durumunu.

**Durum değerleri:** VERIFIED, PARTIALLY_SUPPORTED, NOT_IMPLEMENTED, NOT_EXECUTED, NOT_APPLICABLE, REQUIRES_USER_CONFIRMATION.

Kullanılmamış bir teknoloji, benzer bir mekanizma var diye VERIFIED sayılmadı (ör. OPA yerine Python politikaları). Bu belge tahmini not içermez.

## 2.1 Rapor bölümlerine göre kanıt

| Bölüm / alt başlık | Kanıt (paket içi) | Durum |
|---|---|---|
| **I. Giriş** | | |
| Problem ve motivasyon | `03_verified_methodology.md` §3.1 | VERIFIED (kapsam tanımı) |
| Kapsam | `03` §3.1; Tablo 3 (benchmark'lar) | VERIFIED |
| Bilişsel ortaklık (Cognitive Co-Pilot) rolü | fig01/fig02: sistem taslak PR açar, merge etmez, insan incelemesi zorunludur | PARTIALLY_SUPPORTED: mekanizma kodda var; insan incelemesi ve canlı GitHub çalıştırılmadı |
| Araştırma soruları ve katkılar | `docs/research-questions.md`; `05` §5.2; `01` §1.6 (RQ numaralandırma tutarsızlığı) | PARTIALLY_SUPPORTED: RQ2 ve model sorusu doğrulandı; format (RQ3, research-questions) ve kategori (RQ5) için sonuç yok |
| **II. İlgili çalışmalar** | Pakette literatür taraması yoktur | REQUIRES_USER_CONFIRMATION: kaynaklar kullanıcı tarafından yazılacak |
| **III. Mimari ve yöntem** | | |
| Genel mimari, veri akışı | fig01, fig02; Tablo 1 | VERIFIED |
| SDLC dokümantasyonu | `docs/`, git geçmişi (`01` §1.4) | PARTIALLY_SUPPORTED: SRS yok |
| İstem mühendisliği | `appendix/prompts/` (18 dosya, bayt düzeyinde kopya); `03` §3.4 | VERIFIED |
| Pydantic DTO | `appendix/dto/` (12 alıntı); `03` §3.5 | VERIFIED |
| API ve ajan entegrasyonu | `appendix/security_code/` (webhook); Tablo 1 | VERIFIED (FakeGitHub ile test edildi; canlı değil) |
| Güvenlik ve guardrail katmanı | fig05; `06_security_and_owasp.md`; Tablo 8 | VERIFIED (deterministik kontroller) |
| AST tabanlı denetim | `check_syntax` (`app/services/patching/safe_apply.py`) | PARTIALLY_SUPPORTED: yalnızca safe-v2 (final r3 kol C) içinde; ana deneylerde (7C-2, 7D-2, 8B) etkin değildi |
| İzole test ortamı | `DockerTestRunner._base_args`; Tablo 2 | VERIFIED |
| Onarım algoritması | fig02; `03` §3.3 | VERIFIED |
| Bağlam oluşturucu | fig04 | VERIFIED |
| **IV. Bulgular** | | |
| Kod kalitesi | `data/static_checks.txt` (ruff, mypy); Tablo 9 | VERIFIED (statik analiz, 2026-12-14) |
| Performans metrikleri | Tablo 7; fig09 | VERIFIED |
| Model karşılaştırması | fig07; `04` §4.2 | VERIFIED |
| Yeniden deneme stratejileri | fig06; Tablo 5, Tablo 6 | VERIFIED |
| Sentetik ve gerçek dünya | fig08; `04` §4.3–4.4 | VERIFIED |
| Test kapsamı | `07_testing_and_coverage.md` | PARTIALLY_SUPPORTED: coverage eski, son tam koşu arşivsiz |
| Mutasyon testi | `07` §7.5 | NOT_EXECUTED |
| Güvenlik denetimleri | `06`; Tablo 8 | PARTIALLY_SUPPORTED: birim/entegrasyon testleri; sızma testi yok |
| SPACE | `08_space_framework.md`; Tablo 10 | PARTIALLY_SUPPORTED: P/A/E var; S/C ölçülmedi |
| **V. Tartışma** | | |
| Bulguların yorumu | `05`; `04` §4.6 | VERIFIED |
| Sistem sınırlılıkları ve geçerlilik tehditleri | `10_limitations_and_validity.md` | VERIFIED |
| Etik ve YZ kullanım beyanı | `09_ethics_and_ai_disclosure.md` | REQUIRES_USER_CONFIRMATION: taslak; insan denetimi maddeleri kullanıcı onayı bekliyor |
| **VI. Sonuç** | `00_package_summary.md` (temel bulgular) | VERIFIED (kanıt); metin kullanıcıya ait |
| **Kaynaklar** | Pakette yok | REQUIRES_USER_CONFIRMATION |
| **EK-A: istem ve ajan günlüğü** | `appendix/prompts/`, `appendix/agent_logs/` (A1–A5) | VERIFIED |

## 2.2 Değerlendirme kriterleri matrisi

Ayrıntılı ve makine tarafından üretilmiş sürüm: Tablo 11 (`tables/csv/tab11_rubric_compliance_matrix.csv`).

| Kriter (ağırlık) | VERIFIED | PARTIALLY_SUPPORTED | NOT_IMPLEMENTED / NOT_EXECUTED | REQUIRES_USER_CONFIRMATION |
|---|---|---|---|---|
| Sistem mimarisi ve SDLC (%25) | Mimari, fazlı geliştirme, tekrarlanabilirlik | SDD, SOLID/modülerlik | SRS (NOT_IMPLEMENTED) | — |
| İstem müh. ve API/ajan (%20) | Sürümlü istemler, Pydantic DTO, yapılandırılmış çıktı, FastAPI webhook | — | Few-shot / CoT / GBNF (NOT_IMPLEMENTED); canlı GitHub (NOT_EXECUTED) | — |
| Zafiyet, istem güvenliği, OPA (%20) | Deterministik guardrail'ler | OWASP LLM Top 10 eşlemesi | OPA/Rego (NOT_IMPLEMENTED) | — |
| Test, mutasyon, LLM-Eval (%20) | Test tabanlı LLM değerlendirmesi (4 deney) | Test paketi, kapsam | Mutasyon (NOT_EXECUTED); LLM-as-a-Judge (NOT_IMPLEMENTED) | Son tam test koşusu sonucu |
| SPACE ve canlı savunma (%15) | — | SPACE P/A/E | SPACE S/C (NOT_EXECUTED) | Canlı savunma / demo planı |

## 2.3 Kullanıcının karar vermesi gereken noktalar

1. Son tam test koşusunun (2026-11-21: 1930 geçti, 5 atlandı) raporda kullanılıp kullanılmayacağı. Arşivlenmiş bir rapor yoktur. Yeniden çalıştırma bu fazda yapılmadı (bkz. `13_missing_evidence.md`).
2. Güncel coverage ölçümü yapılıp yapılmayacağı.
3. Mutasyon testinin ayrı bir fazda yapılıp yapılmayacağı.
4. Etik beyandaki insan denetimi maddeleri (`09` §9.3).
5. RQ numaralandırmasının raporda nasıl birleştirileceği (`01` §1.6).
