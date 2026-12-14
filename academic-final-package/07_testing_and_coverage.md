# 07. Test otomasyonu, kapsam ve LLM değerlendirmesi

**Bu fazda ne yapıldı, ne yapılmadı:**

- Yapıldı: test toplama (`pytest --collect-only -m ""`, testler çalıştırılmadı) ve statik analiz (ruff, mypy). Kod değiştirilmedi (`--fix` kullanılmadı).
- Yapılmadı: yeni test koşusu, yeni coverage ölçümü, mutasyon testi. Brief gereği bu eksikler ayrı bildirildi ve kullanıcı onayı bekliyor (`13_missing_evidence.md`).

Özet tablo: Tablo 9 (`tables/csv/tab09_testing_and_quality.csv`). Dosya bazında sayılar: `data/test_collection_by_file.csv`.

## 7.1 Test envanteri (toplama)

| Kategori | Sayı | Kaynak | Durum |
|---|---|---|---|
| Toplam (bütün işaretler) | 1947 | `--collect-only -m ""` (2026-12-14) | VERIFIED (toplama) |
| Birim (`tests/unit`) | 1045 | dosya bazında toplama | VERIFIED (toplama) |
| Entegrasyon (`tests/integration`) | 902 | dosya bazında toplama | VERIFIED (toplama) |
| Güvenlik odaklı (12 dosya) | 333 | dosya adına göre sınıflama (`SECURITY_FILES`, `scripts/build_tables.py`) | VERIFIED (toplama) |
| API (3 dosya) | 91 | `test_webhook_api`, `test_runs_api`, `test_api_health` | VERIFIED (toplama) |
| Docker (`-m docker`) | 11 | pytest işareti | Varsayılan seçimde dışarıda |
| Canlı GitHub/LLM (`-m live`) | 1 | pytest işareti | Hiç çalıştırılmadı (NOT_EXECUTED) |
| Benchmark (`-m benchmark`) | 2 | pytest işareti | Varsayılan seçimde dışarıda |
| Regresyon | ayrı sayı yok | Ayrı işaret ya da klasör yok | NOT_APPLICABLE (ayrı kategori olarak tanımlanmamış) |

**Notlar:**

- Varsayılan seçim `pyproject.toml` içinde `-m 'not live and not docker and not benchmark'` olarak tanımlıdır: 1935 test seçilir, 12 test dışarıda kalır.
- Kategoriler örtüşebilir (ör. `test_webhook_api` hem API hem güvenlik kümesindedir).
- Toplama sayısı çalıştırma sonucu değildir. Test sayısı tek başına kalite göstergesi değildir.
- Hata düzeltmelerine eklenen regresyon testleri ilgili birim ve entegrasyon dosyalarının içindedir (ör. `tests/integration/test_repair_loop.py`). Ayrı bir sayı verilmedi.

## 7.2 Son tam test koşusu

| Öğe | Değer | Durum |
|---|---|---|
| Sonuç | 1930 geçti, 5 atlandı, 12 seçilmedi | REQUIRES_USER_CONFIRMATION |
| Tarih | 2026-11-21 | |
| Kaynak | Geliştirme oturumu çıktısı | Depoda arşivlenmiş bir rapor (JUnit XML vb.) yok |

Bu sonuç raporda kullanılacaksa ya kullanıcı tarafından teyit edilmeli ya da yeni bir koşuyla arşivlenmelidir. Yeni koşu bu fazda yapılmadı.

## 7.3 Kapsam

| Ölçüt | Değer | Durum |
|---|---|---|
| Satır kapsamı | %98,17 (5089 satır) | PARTIALLY_SUPPORTED |
| Dal kapsamı | %93,18 | PARTIALLY_SUPPORTED |
| Kaynak | `coverage.xml`, zaman damgası 2026-11-15 | Eski: sonraki fazlardaki kod değişikliklerini kapsamaz |

Raporda bu değerler kullanılacaksa tarihiyle birlikte verilmeli ve "son kod durumunu yansıtmaz" notu eklenmelidir.

## 7.4 Statik analiz (2026-12-14)

| Araç | Sonuç |
|---|---|
| ruff 0.17.5 `check` (app, tests, scripts) | All checks passed |
| ruff `format --check` | 257 dosya biçimli |
| mypy 2.4.1 (`pyproject.toml` ayarları) | 259 kaynak dosyada sorun yok |

Ham çıktı: `data/static_checks.txt`. Durum: VERIFIED.

## 7.5 Mutasyon testi

- mutmut, cosmic-ray veya başka bir mutasyon aracı bağımlılıklarda ve depoda yoktur.
- Mutasyon testi hiç çalıştırılmadı. **Mutasyon skoru yoktur ve raporlanmamalıdır.**
- Durum: NOT_EXECUTED.

## 7.6 LLM değerlendirmesi

**Kullanılan yöntem: deterministik, test tabanlı değerlendirme.**

- Bir yama yalnızca şu koşullarda VERIFIED sayılır:
  - yamasız commit'te başarısız olan testler (baseline) yamadan sonra Docker içinde geçer;
  - fail-closed-v1 kanıt kontrolü bütün koşulları sağlar.
- Bu yöntem 4 deneyde kullanıldı: 7C-2, 7D-2, 8B, final r3. Durum: VERIFIED.
- Ara ölçütler de deterministiktir: şema geçerliliği, doğru hedef dosya, yamanın uygulanması.

**LLM-as-a-Judge kullanılmadı.**

- Hiçbir aşamada bir LLM başka bir LLM çıktısını puanlamadı.
- Durum: NOT_IMPLEMENTED.
- Raporda deterministik test tabanlı değerlendirme ile LLM-as-a-Judge birbirine karıştırılmamalıdır.

## 7.7 Doğrulama yönteminin sınırı

Test tabanlı doğrulama, testlerin hatayı yakalama gücüne bağlıdır. Testleri geçen ama hatalı olan bir yama VERIFIED olabilir. fail-closed-v1 yalnızca test kanıtının eksik ya da tutarsız olduğu durumları engeller; zayıf testleri telafi etmez. Bu risk için ayrı bir ölçüm (gizli test kümesi veya elle yama incelemesi) yapılmadı (bkz. `10_limitations_and_validity.md`).
