# Seçim kaydı: `shpa-validation` 2.0.0 (FAZ 8C-2A)

Bu dizin, `benchmark/validation-v2/` vakalarının nasıl seçildiğinin denetlenebilir kaydıdır.
Kurallar, sonuçlar ve dondurma bilgileri `docs/validation-set-protocol-v2.md` içindedir.
Kurallar commit `604748e` ile, hiçbir depo klonlanmadan ve taranmadan önce kaydedildi.

| Dosya | İçerik |
|---|---|
| `candidate_projects.txt` | Önceden kayıtlı 56 aday proje (alfabetik, GitHub adresleriyle) |
| `scan.json` | E1–E5 proje uygunluğu ve C1–C4'ü geçen commit'ler (mekanik tarama) |
| `validation.json` | X1–X6 yürütme doğrulaması: hatalı ve düzeltilmiş sürümde ikişer çalıştırma, dondurulmuş Docker çalıştırıcısı, ağ yok. U1 sonrası yeniden doğrulanan 71 aday dahil son durum |
| `m_review.json` | 45 adayın M1–M4 elle inceleme kayıtları (gerekçe ve kanıt) |
| `x3_overrides.json` | U5: resmî kontrolde hedef testi atlanan 3 pathspec adayı |
| `decisions.json`, `decisions.csv` | 368 adayın her biri için tur, X sorunları, kategori, M incelemesi ve son durum |
| `leakage.json` | L1–L6 sızıntı kontrolleri (geliştirme kümesi ve `validation-v1` ile) |
| `official_validation.txt` | `scripts/validate_benchmark.py --root benchmark/validation-v2 --execute docker` çıktısı (35/35 geçerli) |
| `scripts/*.py.txt` | Kaydı üreten betikler (salt okunur kopya) |

**Son durumların dağılımı (`decisions.json`):**

| Durum | Aday |
|---|---|
| `selected_supported` | 24 |
| `selected_unsupported` | 11 |
| `rejected_x` | 326 |
| `rejected_m` | 6 |
| `unsupported_over_project_cap` | 1 |

**Notlar:**

- **Model kullanımı yok:** tarama, doğrulama, inceleme ve kurma adımlarında hiçbir LLM
  çağrılmadı ve hiçbir model çıktısı kullanılmadı (L5).
- **Çalıştırma:** betikler klonlanmış depolarda yalnızca git komutları ve dosya okuma kullanır.
  Depo kodu yalnızca ağsız Docker konteynerinde çalıştı.
- **Dosya yolları:** klon ve çalışma dizinleri kayda yazılmadı. Satır sonları LF'ye çevrildi.
- **Ara çalıştırmalar:** U1 öncesi ilk yürütme turu ve U4 ile eklenen turlar protokolün A.11
  bölümünde anlatılır. `validation.json` son durumu içerir.
- **Geçici altyapı hatası:** kurma sırasında desteklenmeyen bir mistune vakasının günlük üretimi
  bir kez `INFRA_ERROR` verdi. Yeniden çalıştırma başarılı oldu. Resmî kontrol (35/35) bu
  vakayı da kapsar.
- **Ayrım (L7):** bu kayıt seçimi belgeler. Deney planı ve yapılandırmaları
  `experiments/plans/shpa-v2-ablation/` ve `experiments/configs/shpa-v2-*.yaml` altındadır.
