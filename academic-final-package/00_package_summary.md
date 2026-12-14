# 00. Paket özeti

**Proje:** Self-Healing Patch Agent (SHPA). CI hata loglarından Python hatalarını yerel LLM'lerle onarmaya çalışan, deterministik güvenlik katmanlı bir ajan sistemi.

**Paketin amacı:** IEEE biçimli final raporunun yazılabilmesi için doğrulanmış kanıtları tek yerde toplamak. Rapor metni bu fazda yazılmadı.

**Faz durumu:** PARTIAL. Paket eksiksizdir; ancak bazı kanıtlar eksiktir ya da kullanıcı teyidi bekler (`13_missing_evidence.md`).

## 0.1 Bu fazda ne yapıldı

- 4 deneyin arşivleri salt okunur olarak yeniden doğrulandı: 37 SHA256SUMS dosyası, 1029 girdi, uyuşmazlık 0; dondurma manifesti 22/22.
- 87 metrik arşivlerden betikle yeniden hesaplandı. Önceki raporlarla 19/19 çapraz kontrol geçti.
- 10 şekil (SVG, PDF, 300 DPI PNG), 11 tablo (CSV ve LaTeX) üretildi.
- Ekler hazırlandı:
  - 18 istem dosyası (bayt düzeyinde kopya);
  - 12 DTO ve 16 güvenlik kodu alıntısı;
  - 5 ajan günlüğü.
- Statik analiz yapıldı: ruff ve mypy temiz.

**Yapılmayanlar:**

- Yeni LLM çağrısı, yeni deney, yeni test koşusu yapılmadı.
- Kaynak kod ve arşivler değiştirilmedi.
- Push, PR veya merge yapılmadı.

## 0.2 Temel bulgular (doğrulanmış)

| Bulgu | Değer | Kaynak |
|---|---|---|
| Yeniden deneme (7C-2, 3B, sentetik) | Tek 44/147 → YD 55/147; fark +0,075 [0,020; 0,136], p = 0,027, **Holm p = 0,055** | `04` §4.1 |
| Geri bildirim | YD+GB − YD −0,048 [−0,116; 0,014]; fayda gösterilmedi | `04` §4.1 |
| Model (7D-2, sentetik) | 3B 58/147 (%39,5), 7B 89/147 (%60,5); fark +0,211 [0,047; 0,381], p = 0,022 | `04` §4.2 |
| Maliyet (7D-2) | Deneme süresi medyanı 31,0 s → 104,8 s; 7B'nin bir kısmı CPU'da | `04` §4.2 |
| Gerçek dünya (8B) | 0/36 ve 0/36 (12 vaka; Wilson üst sınırı 0,24) | `04` §4.3 |
| Final r3 | Pilot 0/24, bağımsız değerlendirme 0/18. Doğru dosya 12/24 ve 4/18 | `04` §4.4 |
| Başarılı onarım başına maliyet, final r3 | TANIMSIZ (0 başarı) | M069, M078 |
| Aynı yapılandırmanın iki koşusu | 55/147 ve 58/147 (tekrarlanabilirlik varyansı) | `04` §4.6 |

**Ana sonuç:** sistem sentetik benchmark'ta orta düzey başarı gösterdi. Bu başarı gerçek açık kaynak hatalarına taşınmadı: gerçek dünya deneylerinde (8B, final pilot r3, final değerlendirme r3) doğrulanmış onarım gözlenmedi. Bütün deneylerde VERIFIED kararı Docker içindeki testlerin sonucuna dayandı; LLM-as-a-Judge veya insan puanlaması kullanılmadı.

## 0.3 Değerlendirme kriterleri özeti

Ayrıntı: `02_report_requirements_matrix.md`, Tablo 11. Tahmini not verilmez.

| Kriter (ağırlık) | Özet durum |
|---|---|
| Mimari ve SDLC (%25) | Mimari, fazlı geliştirme ve tekrarlanabilirlik VERIFIED; SRS NOT_IMPLEMENTED |
| İstem müh. ve API/ajan (%20) | Sürümlü istemler, DTO, webhook VERIFIED; GBNF/few-shot/CoT NOT_IMPLEMENTED; canlı GitHub NOT_EXECUTED |
| Zafiyet, istem güvenliği, OPA (%20) | Deterministik guardrail'ler VERIFIED; OWASP eşlemesi PARTIALLY_SUPPORTED; OPA NOT_IMPLEMENTED |
| Test, mutasyon, LLM-Eval (%20) | Test tabanlı LLM değerlendirmesi VERIFIED; test paketi ve kapsam PARTIALLY_SUPPORTED; mutasyon NOT_EXECUTED; LLM-as-a-Judge NOT_IMPLEMENTED |
| SPACE ve canlı savunma (%15) | P/A/E PARTIALLY_SUPPORTED; S/C NOT_EXECUTED; savunma REQUIRES_USER_CONFIRMATION |

## 0.4 Belgeler

| Dosya | İçerik |
|---|---|
| `01_repository_audit.md` | Depo durumu, arşiv bütünlüğü, ortam, belge–kod tutarsızlıkları |
| `02_report_requirements_matrix.md` | Rapor bölümü ve değerlendirme kriteri eşlemesi |
| `03_verified_methodology.md` | Sistem, algoritma, istemler, DTO, deney tasarımı |
| `04_experimental_results.md` | Bütün sonuçlar (metrik kimlikli) |
| `05_statistical_interpretation.md` | İstatistiksel yorum ve izin verilen ifadeler |
| `06_security_and_owasp.md` | Güvenlik katmanları ve OWASP LLM Top 10 |
| `07_testing_and_coverage.md` | Test envanteri, kapsam, statik analiz, mutasyon, LLM-Eval |
| `08_space_framework.md` | SPACE boyutları |
| `09_ethics_and_ai_disclosure.md` | YZ kullanım beyanı taslağı |
| `10_limitations_and_validity.md` | Sınırlılıklar ve geçerlilik tehditleri |
| `11_figure_catalog.md` | Şekil seçimi, başlıklar, LaTeX kodları |
| `12_report_integration_guide.md` | Rapora yerleştirme ve yazım kuralları |
| `13_missing_evidence.md` | Eksik kanıtlar ve gereken onaylar |
| `14_final_validation.md` | Kalite kontrol sonuçları |
