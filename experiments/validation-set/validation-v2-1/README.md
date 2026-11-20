# Seçim kaydı: `shpa-validation` 2.1.0 (FAZ 8C-2B)

Bu dizin, `benchmark/validation-v2-1/` vakalarının nasıl seçildiğinin denetlenebilir kaydıdır.
Kurallar, sonuçlar ve dondurma bilgileri `docs/validation-set-protocol-v2-1.md` içindedir
(bölüm 1–5 ve 4a önceden kayıt; bölüm B sonuçlar).

- **Önceden kayıt:** ortam düzeltme kuralları commit `f14aa06` ile, hiçbir aday yeniden
  doğrulanmadan önce; yeni proje listesi commit `85e628e` ile, hiçbir depo klonlanmadan önce
  kaydedildi.
- **2.0.0 kaydı korunur:** `experiments/validation-set/validation-v2/` değişmedi.

| Dosya | İçerik |
|---|---|
| `validation_f1_f3.json`, `validate_f1_f3.log` | F1 (`pythonpath = src`) ve F3 (`addopts` temizliği) ile 2.0.0 projelerinin yeniden doğrulanması |
| `new_candidate_projects.txt` | Önceden kayıtlı 52 yeni aday proje |
| `scan_new_projects.json` | Yeni projelerde E1–E5 uygunluğu ve C1–C4'ü geçen commit'ler |
| `validation_new_projects.json`, `validate_new_projects.log` | Yeni proje adaylarının X1–X6 yürütme doğrulaması (son durum) |
| `validation_new_projects_before_longpaths.json` | Uzun yol düzeltmesinden önceki yürütme (beartype, tomli; protokol B.3) |
| `m_review.json` | 31 adayın M1–M4 elle inceleme kayıtları |
| `selection_run1_without_category_rule.json` | Kategori kuralı (U7) atlanmış ilk seçim çalıştırması; yalnızca kayıt için |
| `selection.json` | Geçerli seçim (U7 uygulanmış, seed `20261119`) |
| `decisions.json`, `decisions.csv` | 267 adayın her biri için tur, X sorunları, kategori, M incelemesi ve son durum |
| `build_benchmark.log` | Vaka dizinlerinin oluşturulması |
| `official_validation.txt` | `scripts/validate_benchmark.py --root benchmark/validation-v2-1 --execute docker` çıktısı (52/52 geçerli) |
| `leakage.json` | L1–L6 sızıntı kontrolleri |
| `leakage_exact.json`, `leakage_exact.log` | Üst sınırı 0,84 veya üzeri olan 748 L2/L3 çiftinin kesin oranları |
| `scripts/*.py.txt` | Kaydı üreten betikler (salt okunur kopya) |

**Son durumların dağılımı (`decisions.json`):**

| Durum | Aday |
|---|---|
| `selected_supported` | 16 |
| `supported_not_drawn` | 3 |
| `selected_unsupported` | 1 |
| `unsupported_not_drawn` | 22 |
| `rejected_x` | 219 |
| `rejected_m` | 6 |

2.0.0'dan aynen alınan 35 vaka (24 desteklenen, 11 desteklenmeyen) bu tabloda yer almaz; seçimleri
`experiments/validation-set/validation-v2/` içinde kayıtlıdır.

**Notlar:**

- **Model kullanımı yok:** tarama, doğrulama, inceleme ve kurma adımlarında hiçbir LLM
  çağrılmadı ve hiçbir model çıktısı kullanılmadı (L5).
- **Çalıştırma:** betikler klonlanmış depolarda yalnızca git komutları ve dosya okuma kullanır.
  Depo kodu yalnızca ağsız Docker konteynerinde çalıştı.
- **Dosya yolları:** klon ve çalışma dizinleri kayda yazılmadı. Satır sonları LF'ye çevrildi.
- **Sızıntı hesabı:** L2/L3 ön elemesi karar eşiğine (0,85) çekildi; gerekçe protokol B.6'da.
- **Ayrım (L7):** bu kayıt seçimi belgeler. Deney planı ve yapılandırmaları
  `experiments/plans/shpa-v2-ablation-r2/` ve `experiments/configs/shpa-v2-*-r2.yaml` altındadır.
