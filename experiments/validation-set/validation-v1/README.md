# Seçim kaydı: `shpa-validation` 1.0.0 (FAZ 8A)

Bu dizin, `benchmark/validation-v1/` vakalarının nasıl seçildiğinin denetlenebilir kaydıdır.
Kural, sonuç ve dondurma bilgileri için: `docs/validation-set-protocol.md`.

| Dosya | İçerik |
|---|---|
| `eligibility.json` | 24 aday projenin yapısal bilgileri: lisans, yerleşim, bağımlılıklar, testler (E1–E4) |
| `scan.json` | İlk tur adaylar: C1–C4'ü geçen commit'lerden proje başına en erken 3 |
| `scan_a2.json` | A2 turu: uygun 4 projede kalan commit'ler |
| `scan_all.json` | C1–C4'ü geçen bütün commit'ler (211) |
| `validation_runs_final.json` | 75 adayın tek ve son yürütme doğrulaması (X1–X5): her aday hatalı ve düzeltilmiş sürümde ikişer kez, dondurulmuş Docker çalıştırıcısında, ağsız |
| `categories.json` | Hedef testlerin hata türleri ve kategori (`--tb=line` ile ek çalıştırma) |
| `decisions.json`, `decisions.csv` | Her adayın X sonucu, dışlanma nedeni, kategori, M1 kanıtı ve son durumu |
| `leakage.json` | L1–L4 sızıntı kontrolleri (geliştirme kümesiyle) |
| `classifier_check.json` | Dondurulmuş sınıflandırıcı v1'in etiketlerle uyumu (bilgi amaçlı) |
| `context_v2_validation.json` | Bağlam oluşturucu v2'nin her vakada seçtiği dosyalar ve token tahmini |
| `official_validation.txt` | `scripts/validate_benchmark.py --execute docker` çıktısı (17/17 geçerli) |
| `scripts/*.py.txt` | Kaydı üreten salt okunur betikler |

**Notlar:**

- **Çalıştırma:** betikler klonlanmış depolarda yalnızca git ve dosya okuma yapar; depo kodu
  yalnızca Docker konteynerinde çalışır.
- **Dosya yolları:** klon ve çalışma dizinleri kayda yazılmadı.
- **Satır sonları:** dosyalar LF'ye çevrildi.
- **Kronoloji:** `validation_runs_final.json`, A1b sonrasında bütün adaylar için tekrarlanan son
  çalıştırmadır. Önceki ara çalıştırmalar (A1 ve A1b öncesi) protokolde anlatılmıştır.
