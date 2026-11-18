# FAZ 8A: Bağımsız doğrulama kümesi protokolü (`shpa-validation-v1`)

Bu belge iki aşamada yazıldı:

- **Bölüm A (seçim kuralı):** commit taraması ve vaka incelemesinden **önce** yazıldı ve ayrı
  bir commit ile sabitlendi.
- **Bölüm B (sonuçlar):** seçim tamamlandıktan sonra eklendi.

Seçim sırasında hiçbir model çalıştırılmaz; 3B ve 7B'nin önceki sonuçları seçimde kullanılmaz.

## A. Önceden kayıtlı seçim kuralı

### A.1 Amaç ve vaka tanımı

- **Amaç:** geliştirme kümesinden (49 sentetik vaka) bağımsız, gerçek açık kaynak Python
  projelerinden alınmış test başarısızlıklarıyla dondurulmuş sistemi değerlendirmek.
- **Vaka:** gerçek bir düzeltme commit'i ve onun ebeveyni.
  - **Hatalı sürüm:** ebeveyn commit'in kodu ile düzeltme commit'inin test dosyaları.
  - **Referans düzeltme:** düzeltme commit'inin test olmayan Python değişiklikleri.
  - Bu, BugsInPy ve Defects4J'nin yöntemidir.
- **CI logu:** yukarıdaki hatalı sürüm, dondurulmuş Docker çalıştırıcısında çalıştırılarak
  üretilir.
  - Upstream CI'da tam olarak bu durum çoğu zaman hiç çalışmamıştır.
  - Gerçek CI logları da genellikle süresi dolduğu için indirilemez.
  - Bu sınırlama her vakada `source_kind` alanıyla açıkça kaydedilir.

### A.2 Proje uygunluğu (yalnızca yapı; hatalara bakılmadan)

| # | Kural |
|---|---|
| E1 | Herkese açık GitHub deposu; izin verici OSI lisansı (MIT, BSD-2/3, Apache-2.0, ISC, PSF) |
| E2 | Python 3.13'te çalışma zamanı bağımlılığı yok (yalnızca standart kütüphane) |
| E3 | Paket depo kökünden içe aktarılabilir (düz yerleşim; `src/` yerleşimi uygun değil) |
| E4 | Testler pytest ile çalışır; test dosyaları `test_*.py` veya `*_test.py` |
| E5 | Geliştirme kümesinde veya prompt geliştirmede kullanılmamış |

**Aday proje listesi** (tarama öncesinde sabit, alfabetik): backoff, boltons,
charset_normalizer, construct, docstring_parser, dpath, emoji, fastjsonschema, funcy, h11,
mpmath, parse, pycodestyle, python-multipart, schema, sqlparse, tabulate, tomlkit, toolz,
uncertainties, voluptuous, vulture, w3lib, wcwidth.

Uygunluk her proje için `pyproject.toml`/`setup.*` ve dizin yapısından kontrol edilir ve
kaydedilir. Uygun olmayan proje gerekçesiyle dışlanır.

### A.3 Mekanik commit taraması (betik)

| # | Kural |
|---|---|
| C1 | Varsayılan dalın first-parent geçmişinde; committer tarihi 2024-10-01 veya sonrası |
| C2 | Commit mesajı hata düzeltme kalıbına uyar (`fix`, `bug`, `regression`, `crash`, `incorrect`, `wrong`, `error`) |
| C3 | Paket içinde en az bir test olmayan `.py` dosyasını değiştirir ve en az bir üst düzey `def test_…` fonksiyonunu ekler veya değiştirir |
| C4 | Test olmayan Python değişikliği en fazla 2 dosya ve en fazla 40 değişen satır |

- **Neden 2024-10-01:** Qwen2.5 2024-09-19'da yayımlandı. Bu sınır, modellerin düzeltmeyi
  eğitim verisinde görmüş olma olasılığını azaltır ama ortadan kaldırmaz.
- **Aday sınırı:** C1–C4'ü geçen commit'lerden proje başına **en erken 3 tanesi** (kronolojik)
  aday olur.

### A.4 Yürütme doğrulaması (dondurulmuş Docker çalıştırıcısı, ağ yok)

| # | Kural |
|---|---|
| X1 | **Snapshot:** ebeveyn commit'te paket dizini, test dizini ve test yapılandırması (`pyproject.toml`, `setup.cfg`, `pytest.ini`, `tox.ini`, `conftest.py`). Dokümantasyon, CI ve ajan talimat dosyaları alınmaz. Düzeltme commit'inin değiştirdiği test dosyaları ebeveyndekilerin yerine konur. |
| X2 | Hatalı sürüm `FAILED` olur; düzeltmenin eklediği veya değiştirdiği testlerden en az biri başarısızdır; başarısız testlerin hepsi bu hedef testlerdir |
| X3 | Referans düzeltme uygulanınca bütün testler geçer (`PASSED`) ve hiçbir test kaybolmaz |
| X4 | Dosya kuralları: en fazla 200 KB, UTF-8, LF |
| X5 | Hatalı ve düzeltilmiş sürümler ikinci kez çalıştırıldığında aynı sonuç alınır |

Pytest yapılandırması eksik bir eklenti gerektiriyorsa (örneğin `--cov`), yalnızca o seçenek
kaldırılır ve kaydedilir.

### A.5 Elle inceleme

| # | Kural |
|---|---|
| M1 | Değişiklik bir hata düzeltmesidir, yeni özellik değildir. Kanıt: bağlı issue, commit mesajı veya belgelenmiş davranış. |
| M2 | Test ağ, gizli anahtar veya harici servis gerektirmez |
| M3 | Düzeltme yalnızca var olan, test olmayan `.py` dosyalarını değiştirir |
| M4 | Lisans dosyası snapshot'ta bulunur ve E1'e uyar |

- **Sistem dışı vakalar:** M3'ü karşılamayan vakalar (yeni dosya veya Python dışı değişiklik
  gerektirenler) `supported: false` olarak ayrı sınıflandırılır. Birincil kümeye karışmazlar.
- **Dışlama gerekçesi:** her dışlama gerekçesiyle kaydedilir.

### A.6 Son seçim

- **Kabul:** X ve M kurallarını geçen bütün desteklenen adaylar kabul edilir.
- **Fazlası:** 15'ten fazla kabul varsa proje başına en fazla 2 vaka sınırıyla, seed `20261118`
  kullanılarak rastgele 15 vaka seçilir.
- **Azı:** hedefi tutturmak için kural gevşetilmez; daha az vaka kabul edilir.

### A.7 Veri sızıntısı kontrolleri

| # | Kontrol |
|---|---|
| L1 | Geliştirme vakalarının hiçbiri bu projelerden türetilmemiş (`source` alanları) |
| L2 | Kaynak metin benzerliği: her aday ile 49 geliştirme vakası arasında `near_duplicates` (eşik 0,85) ve en yüksek oran |
| L3 | Yama benzerliği: referans diff'leri arasındaki en yüksek difflib oranı |
| L4 | Hata yapısı: kategori ve kök neden ailesi örtüşmesi raporlanır |
| L5 | Hiçbir LLM çıktısı vaka üretiminde veya seçiminde kullanılmaz; seçim sırasında model çalıştırılmaz |

### A.8 Dondurma

- **Konum:** kabul edilen vakalar `benchmark/validation-v1/` altına mevcut şemayla yazılır
  (`source.type: open_source`, url, commit, lisans).
- **Manifest:** mevcut araçla üretilir; manifest SHA-256 değeri kaydedilir.
- **Benchmark v1:** `benchmark/v1/` değiştirilmez.
- **Değişiklik yasağı:** dondurmadan sonra vaka eklemek, çıkarmak veya değiştirmek için yeni
  bir sürüm (`validation-v2`) ve gerekçe gerekir.

### A.9 Sonradan yapılan protokol değişiklikleri (seçim sırasında, model çalıştırılmadan)

İki değişiklik de ilk 36 adayın yürütme doğrulamasından **sonra**, aşağıdaki yeni commit'ler
incelenmeden **önce** yazıldı. Hiçbir model sonucu kullanılmadı.

**A1: lisans dosyasının yeri (açıklama).**

- **Sorun:** A.4/X1, `LICENSE` dosyasını snapshot içeriği olarak saymıyordu; A.5/M4 ise lisans
  dosyasının snapshot'ta bulunmasını istiyordu. İlk uygulamada lisans `repo/` içine konunca
  boltons ve fastjsonschema adayları yalnızca lisans dosyasının CRLF satır sonları yüzünden X4'e
  takıldı.
- **Karar:** lisans dosyası bütün vakalarda bayt düzeyinde değiştirilmeden vaka dizinine
  (`UPSTREAM_LICENSE…`) konur, `repo/` içine konmaz. Ajanın gördüğü depo yalnızca kod, test ve
  test yapılandırmasıdır. X4 yalnızca `repo/` ve `reference/` dosyalarına uygulanır.
- **Etki:** fastjsonschema adayları yine X4'e takılır (200 KB üstü test verisi). boltons'un iki
  adayı X ve M kurallarını geçer.

**A1b: A1'in düzeltilmesi (A2 doğrulamasından sonra, son doğrulamadan önce).**

- **Sorun:** schema projesinin testleri depo kökündeki `LICENSE-MIT` dosyasını okuyor
  (`open("LICENSE-MIT")`). A1 lisansı `repo/` dışına aldığı için `test_complex` ve
  `test_validate_file` hatalı ve düzeltilmiş sürümde başarısız oldu. Bu yüzden A2 turundaki
  iki schema adayı (`27e268d`, `310a123`) yanlışlıkla elendi.
- **Karar:** lisans dosyası her vakada bayt düzeyinde vaka dizinine konur. X4'e uyuyorsa
  (UTF-8, LF, 200 KB altı) ayrıca `repo/` içine de konur; bu, upstream depoya daha sadıktır.
  CRLF lisans (boltons) yalnızca vaka dizininde kalır.
- **Etki:** schema'nın dört adayı yeniden doğrulanır; diğer projelerin X sonucu değişmez.

**Uygulama düzeltmesi:** pytest-cov seçeneklerinin kaldırılması (A.4) yalnızca `addopts`
satırlarına uygulanır. İlk uygulama schema'nın `tox.ini` dosyasındaki tox `commands` satırını
da değiştirmişti; pytest o satırı okumadığı için X sonucu etkilenmedi.

**A2: proje başına aday sınırı (kullanıcı kararı).**

- **Sorun:** önceden kayıtlı kuralla 8 desteklenen vaka çıktı; hedef 12–15'ti. Kalan projeler
  proje çapındaki nedenlerle elendi.
- **Karar:** en az bir vakası kabul edilen projelerde (boltons, docstring_parser, parse, schema)
  C1–C4'ü geçen kalan commit'ler kronolojik sırayla değerlendirilir. Proje 4 kabul edilen
  vakaya ulaşınca ya da commit'ler bitince durulur.
- **Değişmeyenler:** X ve M kuralları aynı kalır.
- **A.6'daki değişiklik:** proje başına sınır 2 yerine 4 olur. Toplam 15'i aşarsa seed
  `20261118` ile rastgele 15 vaka seçilir.
- **Bedeli:** küme 4 projeden oluşur; proje içi bağımlılık artar. FAZ 8B analizinde proje
  düzeyinde gösterim ve yorum bu yüzden gereklidir.
