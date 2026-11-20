# FAZ 8C-2C: SHPA-v2 pilotunun kök neden analizi ve bellek koruması denetimi

- **Kapsam:** FAZ 8C-2B pilotunun 30 denemesi (`experiments/archive/shpa-v2-pilot-1`), salt okunur.
- **Yapılmayanlar:** LLM çağrısı, test çalıştırması, SHPA bileşeni değişikliği, pilot arşivi
  değişikliği.
- **Kanıt ve betikler:** `experiments/audits/shpa-v2-pilot-1-rca/` (deterministik; iki
  çalıştırmada bayt düzeyinde aynı çıktı).
- **Düzeltilen ifadeler:** `experiments/errata/shpa-v2-pilot-1/` (E1 "hassas bilgi" retleri,
  E2 yama adımı sayısı).
- **Yorum sınırı:** 4 desteklenen vaka × 2 model × 3 kol, 1 tekrar. Bu bir darboğaz analizidir;
  kol üstünlüğü veya istatistiksel genelleme iddiası içermez.

## 1. Özet

24 desteklenen denemenin hiçbiri onarılmadı. Tek bir neden yoktur; her denemede genellikle
birden fazla sorun vardır. Başlıca bulgular:

1. **Sistem kaynaklı eşleşme hatası (U+200B).** Yama istemi, dosya içeriğindeki `>>>` ve `<<<`
   dizilerini sıfır genişlikli boşlukla etkisizleştiriyor (`neutralize_markers`), ama modelden
   `old_block`'u "karakteri karakterine" kopyalamasını istiyor. Doctest içeren kodda model bu
   karakteri kopyalıyor ve blok dosyada hiç bulunamıyor. C/7B boltons'un 3 reddinin tek nedeni
   budur; karakter çıkarılınca yama uygulanır ve derlenir. Bir yamada karakter kaynak koda
   yazılmıştır (A/7B docstring).
2. **A kolunda bağlam penceresi taşması.** boltons analiz istemi kesin olarak 8918 token
   (`num_ctx` 8192). Sağlayıcı yalnızca 4098 token değerlendirmiştir, yani istem sessizce
   kırpılmıştır. A'nın boltons'taki iki "reddi" kırpılmış istem üzerinde verilmiştir. schema
   istemi 8012 token ile çıktıya yalnızca 180 token bırakır.
3. **Analiz doğruluğu düşük.** 24 analizin 4'ü doğru (D), 8'i kısmi (K), 6'sı testi suçluyor (T),
   3'ü yanlış (Y), 2'si ret (R), 1'i geçersiz şema (G). B'nin "8/8 geçerli" analizinin 3'ü testi
   suçlar; `analysis-validation-v1` bunları kabul eder.
4. **C'deki retler doğrulama kaynaklı.** `analysis-validation-v2` test dosyasını adlandıran
   analizi reddedip onarım mesajında "ya da `is_supported=false` yaz" seçeneğini sunuyor. 3B,
   4 desteklenen vakanın 3'ünde onarım turunda bu çıkışı kullanıyor.
5. **Context Builder v3 iki vakada düzeltmeyi içeren bağımlılığı düşürüyor.** parse'ta
   `date_convert` (satır 222) bütçe dolduğu için, boltons'ta `remap` gövdesi (satır 1198) tanım
   başına 1050 token sınırı nedeniyle atılıyor. schema'da v3, v2'den iyidir (kapsam 0 → 1).
6. **safe-v2 haklı retler veriyor, exact-v1 iki uygulanabilir yamayı kaçırıyor.** C'de uygulanan
   6 yamanın 5'i yalnızca safe-v2'nin boşluk/girinti toleransıyla uygulanabildi. safe-v2'nin
   3 sözdizimi reddi bağımsız denetimle doğrulandı. B'nin exact-v1'i 2 bloğu yalnızca girinti
   farkı nedeniyle reddetti.
7. **Uygulanan 11 yamanın hiçbiri hedef testi düzeltmedi.** Yalnızca 2'si referans satırlarına
   yakındı.
8. **Bellek koruması yalnızca deneme başında ve model geçişinden önce ölçüyor.** Eşik altı 4
   olayın hepsi korumanın görmediği anlarda oldu: 1'i 7B yüklenirken, 3'ü 7B çağrıları sırasında.

## 2. Vaka bazında kök neden matrisi (24 desteklenen deneme)

Analiz kodları: D doğru, K kısmi, T testi suçluyor, Y yanlış, R ret, G geçersiz şema. Tam matris
(30 deneme, gerekçeler, bağlam kapsamı, test kanıtı): `rca_matrix.json` / `rca_matrix.csv`.

| Vaka | Kol | Model | Analiz / kod | İlk başarısızlık | Patch denemeleri | Token (girdi/çıktı) |
|---|---|---|---|---|---|---|
| boltons | A | 3B | ret / R | analiz (istem kırpıldı) | — | 5613/579 |
| boltons | A | 7B | ret / R | analiz (istem kırpıldı) | — | 5628/609 |
| boltons | B | 3B | geçerli / T | patch eşleşme | blok yok, test dosyası ×2 | 22889/937 |
| boltons | B | 7B | geçerli / K | patch eşleşme | blok yok ×3 (2'si safe-v2 ile uygulanırdı) | 22876/1181 |
| boltons | C | 3B | ret / Y | analiz (doğrulama onarımı) | — | 11272/1242 |
| boltons | C | 7B | geçerli / K | patch eşleşme | blok yok ×3 (U+200B) | 23095/4906 |
| docstring | A | 3B | geçerli / T | patch güvenlik | test dosyası ×3 | 19169/872 |
| docstring | A | 7B | geçerli / Y | uygulandı, düzelmedi | uygulandı ×2 (biri toplama hatası), yinelenen | 19025/761 |
| docstring | B | 3B | geçerli / T | patch eşleşme | blok yok ×3 | 21049/1481 |
| docstring | B | 7B | geçerli / K | uygulandı, düzelmedi | uygulandı, yinelenen ×2 | 20227/870 |
| docstring | C | 3B | ret / K | analiz (doğrulama onarımı) | — | 11726/816 |
| docstring | C | 7B | geçerli / D | patch geçersiz | sözdizimi hatası ×3 (haklı) | 26333/943 |
| parse | A | 3B | geçerli / T | patch güvenlik | test dosyası ×3 | 13740/1292 |
| parse | A | 7B | geçerli / D | çıktı kesildi | çıktı 2048 token sınırında | 3410/308 |
| parse | B | 3B | geçerli / T | patch güvenlik | test dosyası ×3 | 23162/1184 |
| parse | B | 7B | geçerli / K | uygulandı, düzelmedi | uygulandı ×2, blok yok | 23434/862 |
| parse | C | 3B | geçerli / K | uygulandı, düzelmedi | uygulandı, blok yok ×2 | 29982/1980 |
| parse | C | 7B | geçerli / K | uygulandı, düzelmedi | uygulandı ×3 | 23550/1212 |
| schema | A | 3B | geçersiz / G | analiz şeması | — | 9770/1059 |
| schema | A | 7B | geçerli / T | patch üretimi | no-op ×2, blok yok | 29280/1241 |
| schema | B | 3B | geçerli / D | patch eşleşme | blok yok ×3 | 19881/884 |
| schema | B | 7B | geçerli / D | patch eşleşme | blok yok, belirsiz blok ×2 | 19620/785 |
| schema | C | 3B | ret / K | analiz (doğrulama onarımı) | — | 10658/1300 |
| schema | C | 7B | geçerli / Y | uygulandı, düzelmedi | uygulandı ×2, blok yok | 19436/1244 |

**Desteklenmeyen 6 deneme:** 3 kol × 2 model × schema-tuple-key-message. Hepsi classifier
tarafından LLM'e gitmeden doğru biçimde reddedildi.

**Baseline kanıtı:**
- Analizi geçen 18 desteklenen denemenin hepsinde baseline `FAILED` ve hedef testler başarısız;
  altyapı hatası yok.
- Analizde duran 6 denemede akış gereği baseline çalıştırılmadı (A boltons ×2, A/3B schema,
  C/3B ×3).
- Uygulanan 11 yamanın test kayıtlarında hedef testlerin hiçbiri düzelmedi
  (`fixed_targets` = 0); 1'inde toplama hatası (`IndentationError`) var.

## 3. Başarısızlık sınıfları

Bir denemede birden fazla sınıf olabilir; sayılar "bu sınıfı taşıyan desteklenen deneme"
sayısıdır (24 üzerinden).

| Sınıf | A | B | C | Toplam | Not |
|---|---|---|---|---|---|
| Yanlış kök neden analizi (T veya Y) | 4 | 3 | 2 | 9 | 6'sı testi suçlar |
| Kısmi kök neden analizi (K) | 0 | 3 | 5 | 8 | |
| Yanlış hedef dosya veya sembol | 4 | 4 | 1 | 9 | test dosyası, yanlış yol |
| Geçersiz analiz şeması | 1 | 0 | 0 | 1 | yüzde olarak `confidence` |
| Model reddi (istem kırpılması) | 2 | 0 | 0 | 2 | §4.2 |
| Doğrulama onarım turu sonrası ret | 0 | 0 | 3 | 3 | §4.3 |
| Gereksiz güvenlik reddi | 0 | 0 | 0 | 0 | |
| Güvenlik önleminin yan etkisi (U+200B) | 0 | 0 | 1 | 1 | 3 patch denemesi; §4.1 |
| Güvenlik açısından haklı ret | 2 | 2 | 0 | 4 | 11 test dosyası değiştirme girişimi |
| Patch eşleşme hatası | 1 | 6 | 2 | 9 | |
| Geçersiz veya uygulanamayan patch | 2 | 1 | 1 | 4 | sözdizimi, no-op, yinelenen |
| Uygulanmış fakat düzeltmeyen patch | 1 | 2 | 3 | 6 | 11 patch |
| Eksik kaynak bağlamı | 6 | 4 | 4 | 14 | §4.5 |
| Çıktı kesilmesi | 1 | 0 | 0 | 1 | |
| Altyapı veya test doğrulama sorunu | 0 | 0 | 0 | 0 | |

**İlk başarısızlık aşaması:**

| Aşama | A | B | C |
|---|---|---|---|
| Analiz (ret, şema) | 3 | 0 | 3 |
| Çıktı kesilmesi | 1 | 0 | 0 |
| Patch güvenlik (test dosyası) | 2 | 1 | 0 |
| Patch üretimi (no-op, yinelenen) | 1 | 0 | 0 |
| Patch eşleşme | 0 | 5 | 1 |
| Patch geçersiz (sözdizimi) | 0 | 0 | 1 |
| Uygulandı, davranış düzelmedi | 1 | 2 | 3 |

## 4. Bulgular

### 4.1 U+200B: güvenlik önlemi kesin kopyalama sözleşmesini bozuyor

- **Mekanizma:**
  - `app/agents/analysis_agent.py`'deki `neutralize_markers`, `>>>` dizisini `>>​>`,
    `<<<` dizisini `<​<<` yapıyor.
  - `patch_agent.py` bu işlevi yama istemindeki dosya gövdelerine uyguluyor.
  - `patch-v2/format_block_replacement.md` ise "old_block: text copied EXACTLY ... same
    characters" diyor.
  - Model gördüğünü kopyaladığında blok dosyada bulunamıyor.
- **Etki (52 patch denemesi):**
  - 5 öneride `old_block`, 9 öneride `new_block` U+200B içeriyor.
  - **C/7B boltons, 3 deneme:** dosyayla benzerlik 0,996, farkın tamamı U+200B. Karakter
    çıkarılınca blok tek yerde eşleşiyor, yama uygulanıyor ve dosya derleniyor.
  - **A/7B docstring, 1. deneme:** yama uygulandı ve U+200B bir string sabitine, yani kaynak
    koda yazıldı.
  - **C/7B docstring:** üç sözdizimi hatası U+200B'den değil, kaçışsız tırnaktan kaynaklanıyor.
    Karakter çıkarılınca da derlenmiyor; bu retler haklı.
- **Kapsam:** boltons/iterutils.py 115, parse.py 4 adet `>>>` içeriyor. Doctest içeren her kod
  bölgesi bu sorundan etkilenir.

### 4.2 A kolu: sessiz istem kırpılması

- Kesin token sayıları yerel tokenizer ile, sohbet şablonu dahil ölçüldü
  (`prompt_token_counts.json`).
- **boltons:** istem 8918 token, sağlayıcının ilk çağrıda değerlendirdiği 4098 token. Ollama,
  `num_ctx`'i aşan istemi kırpıyor ve hata vermiyor.
  - 3B "hassas bilgi", 7B "hata yok" diyerek reddediyor.
  - Bu, FAZ 8B'deki M8 bulgusunun ve Errata E3'ün pilotta tekrarıdır.
- **schema:** istem 8012 token. Çıktı için yaklaşık 180 token kalıyor; 3B analizinde iki kez
  şema hatası (`confidence` yüzde olarak yazılmış).
- **B ve C:** 68 bütçeli istemin hepsinde sağlayıcı sayısı kesin sayıyla birebir aynı; kırpılma
  yok.
- **Karşılaştırmaya etkisi:** B − A farkının bir kısmı bütçenin kendisini (taşmayı önlemeyi)
  ölçer. A, dondurulmuş "önceki sistem" tanımıdır; bu özellik tasarımın bir parçasıdır, ama
  raporlanmalıdır.

### 4.3 C: doğrulama onarım turu ve 3B retleri

- **İlk çıktı:** C/3B'nin boltons, docstring ve schema'daki ilk analizi yalnızca test dosyasını
  adlandırıyor. `analysis-validation-v2` bu analizi reddediyor.
- **Onarım mesajı:** "name the production file(s) ... or set is_supported=false and explain in
  'limitations' why the source code cannot be fixed".
- **İkinci çıktı:** üç analizde de model kaynak dosyaya geçiyor ama `is_supported=false` ve
  `requires_human_review=true` döndürüyor. Kayıt `model_declined_analysis`. İçerik bakımından
  ikisi kısmen doğru (K), biri yanlış (Y).
- **7B:** C/7B'de bu durum yaşanmıyor; 4 analizin 4'ü kabul edildi (1 D, 2 K, 1 Y).
- **Yorum:**
  - Kural (testler spesifikasyondur) haklıdır ve A/B'deki 11 test dosyası düzenleme girişimini
    analiz aşamasında yakalar.
  - Ancak onarım mesajındaki çıkış seçeneği, küçük modelin bu çıkışı tercih etmesine yol açıyor.
  - Sonuç güvenli tarafta kalıyor: hatalı onarım yerine ret.

### 4.4 B'deki 8/8 geçerli analiz

- **Analiz doğruluğu:**
  - 2 doğru (schema, iki model).
  - 3 kısmi (7B: boltons, docstring, parse).
  - 3 testi suçluyor (3B: boltons, docstring, parse).
- **Neden "geçerli":** `analysis-validation-v1` yalnızca şema ve dosya kontrolü yapar; testi
  suçlayan analizi reddetmez.
- **Patch aşamasındaki sonuçları:**
  - 3B'nin test dosyasını hedefleyen önerileri güvenlik kuralıyla reddedildi (5 deneme).
  - Doğru analizlerin (schema) patch'leri eşleşme hatasına takıldı:
    - 3B: dosyada olmayan blok, 3 kez;
    - 7B: 1 boşluk farkı, ardından aynı satırın iki kez geçmesi nedeniyle 2 belirsiz blok.
  - Referans düzeltme de iki özdeş satırı değiştirir. Belirsizliği reddetmek onaylı tasarım
    kararıdır.

### 4.5 Context Builder v3 ve eksik bağlam

| Vaka | Referans satırları | v2 (A) analiz kapsamı | v3 (B/C) analiz kapsamı | Patch aşaması (tüm kollar) |
|---|---|---|---|---|
| boltons | 1058-1059, 1132-1133, 1198, 1391 | 0,83 | 0,50 | 0,83 |
| docstring | 129-133, 155-156 | 1,00 | 1,00 | 1,00 |
| parse | 222 | 0,00 | 0,00 | 0,00 |
| schema | 704, 739 | 0,00 | 1,00 | A 0,00; B/C 1,00 |

- **parse:**
  - v3, `date_convert`'i (satır 177–273) çağrı zincirinin 4. derinliğinde buluyor
    (`[V3-DEP4]`), ama "token budget exhausted" gerekçesiyle düşürüyor.
  - Toplam 12 parça düşürülüyor.
  - Düzeltilecek satır hiçbir kolda, hiçbir aşamada modele gösterilmiyor.
- **boltons:**
  - `remap` tanımının 1130–1251 aralığı, tanım başına 1050 token sınırını aştığı için atılıyor.
  - Önbellek kontrolü (satır 1198) bu aralıkta kalıyor.
  - Yama aşamasının görünümü 0,83 kapsıyor, ama analiz modeli 1198'i görmüyor.
- **Sonuç:**
  - v3 kritik konumları (CI günlüğündeki hata yerleri) koruyor.
  - Ancak çağrı zincirindeki uzak bağımlılığı, bütçe veya tanım sınırı nedeniyle tamamen
    düşürüyor; daraltılmış bir görünüm göstermiyor.
  - Analiz istemleri 4703–5421 token ile 6144 sınırının altında. Yani 700–1400 token
    kullanılmayan pay var.

### 4.6 Patch darboğazları (52 deneme)

| Sonuç | A | B | C |
|---|---|---|---|
| Uygulandı | 2 | 3 | 6 |
| Test dosyası (haklı güvenlik reddi) | 6 | 5 | 0 |
| Blok bulunamadı | 1 | 12 | 6 |
| Belirsiz blok | 0 | 2 | 0 |
| Sözdizimi hatası (safe-v2) | 0 | 0 | 3 |
| No-op / yinelenen | 3 | 2 | 0 |
| Çıktı kesildi | 1 | 0 | 0 |

**Eşleşmeyen blokların türü** (`block_location`):

| Kol | Dosyada yok | Kısmi | Yakın kopya | Yalnızca boşluk | Birebir ama çok yerde |
|---|---|---|---|---|---|
| A | 1 | 0 | 0 | 0 | 0 |
| B | 6 | 1 | 2 | 3 | 2 |
| C | 1 | 1 | 4 | 0 | 0 |

C'nin 4 yakın kopyasının 3'ü U+200B'dir.

**safe-v2 karşı-olgusu** (`apply_counterfactual.json`; test çalıştırılmadı):
- B'nin exact-v1 retlerinden 2'sini safe-v2 uygulardı (B/7B boltons, girinti kayması).
- C'nin uygulanan 6 yamasından 5'i exact-v1 ile uygulanamazdı.
- safe-v2'nin exact-v1'in uygulayacağı yamalara verdiği 3 ret (C/7B docstring) gerçek sözdizimi
  hatasıdır.
- **Sonuç:** safe-v2 gerçek uygulanabilir yamaları yanlışlıkla reddetmiyor; tek gerçek engel
  U+200B'dir (§4.1). Bu, uygulama politikasının değil, istem oluşturmanın sorunudur.

**Uygulanan 11 yama:**
- 2'si referans satırlarına yakın (A/7B docstring).
- Hiçbiri bir hedef testi düzeltmedi. Toplam 12 yeni test başarısızlığı (6'sı tek bir yamadan)
  ve 1 toplama hatası oluştu.
- Diğerleri referans satırlarından uzak bölgeleri değiştirdi:
  - parse: 92–101. satırlar, `int_convert` (referans: 222, `date_convert`);
  - schema: 362–374. satırlar, `Schema.__init__` (referans: 704 ve 739);
  - docstring B/7B: 69–74. satırlar (referans: 129–133).

## 5. A/B/C karşılaştırması (betimsel)

| | A | B | C |
|---|---|---|---|
| Analiz kabul (destekl.) | 5/8 | 8/8 | 5/8 |
| Doğru veya kısmi analiz (D+K) | 1 | 5 | 6 |
| Testi suçlayan analiz (T) | 3 | 3 | 0 |
| İstem kırpılması | 2 | 0 | 0 |
| Uygulanan patch | 2 | 3 | 6 |
| Toplam token (girdi/çıktı) | 105 635 / 6 721 | 173 138 / 8 184 | 156 052 / 13 643 |
| Süre | 0,57 sa | 0,60 sa | 0,96 sa |

- **A → B:** bütçe istem kırpılmasını kaldırıyor, v3 schema bağlamını düzeltiyor. Ama 3B'nin
  testi suçlaması aynı kalıyor ve exact-v1 eşleşme hataları artıyor (12 blok yok).
- **B → C:** testi suçlayan analizler sıfırlanıyor; safe-v2 uygulanan patch sayısını artırıyor.
  Ama 3B onarım turunda reddediyor ve U+200B 7B'nin boltons yamasını engelliyor. C'nin 7B
  denemeleri en uzun süreli (ortalama 771 s, en uzun 1669 s).
- **Karıştırıcı:** B ve C hem analiz istemi hem uygulama politikası bakımından farklıdır. C − B
  farkı, bu iki bileşen ayrılmadan atfedilemez.
- **Küçük örnek:** bu farklar 4 vaka ve tek tekrardan gelir; üstünlük iddiası yapılamaz.

## 6. Bellek koruması denetimi

**Kural ve uygulanışı** (`app/benchmark/executor.py`, `model_isolation.check_memory`):
- Koruma her denemeden önce bir kez, `GlobalMemoryStatusEx` ile anlık ölçüm yapar. Değer
  768 MiB'ın altındaysa 15 s arayla en fazla 4 kez yeniden ölçer; toparlanmazsa durdurur.
- **Sıralama:** koruma ölçümü → model geçişi (gerekirse; boşaltma, yükleme, ısınma) →
  `unload_before_trial` sıfırlaması → deneme. Yükleme anı ve deneme süresi korumanın dışındadır.
- `switch_model`, yüklemeden sonra belleği ölçüp kaydeder, ama uygulamaz.
- Çalışan bir deneme kural gereği hiçbir zaman kesilmez.
- **Ölçüm gecikmesi:** karar anlık. Ancak korumasız pencere bir deneme boyudur; pilotta en uzun
  1669 s (C, 7B).

**Kaynak ölçümü:** örnekleyici 7719 ölçüm aldı; aralık medyanı 1,003 s, en fazla 7,0 s; 3 s'yi
aşan 10 boşluk var.

**768 MiB altı olaylar (47 ölçüm):**

| Zaman (UTC) | Süre | En düşük | Deneme | Aşama | En yüksek sayfa okuma/s |
|---|---|---|---|---|---|
| 15:46:03–15:46:04 | ~1 s | 713 MiB | denemeler arası (A, 3B→7B geçişi) | 7B yükleme | 219 545 |
| 16:12:23–16:12:24 | ~1 s | 573 MiB | A8, 7B, schema | LLM çağrısı 3 | 1 229 |
| 16:35:50–16:36:15 | 25 s | 749 MiB | B6, 7B, docstring | LLM çağrısı 2 | 2 293 |
| 16:37:39–16:37:55 | 16 s | 659 MiB | B6, 7B, docstring | Docker testi + LLM çağrısı 3 | 37 746 |

- **Koruma okumaları:** 30 denemenin tamamında geçti (en düşük 1634 MiB, B7). Hiçbir olay
  korumanın ölçtüğü anda gerçekleşmedi.
- **7B CPU offload:** 7B'nin 5158 MiB'ının yalnızca %41,7'si (2153 MiB) GPU'da. Yaklaşık
  3 GB ana bellekte duruyor; Ollama çalışma kümesi 3,0–3,7 GB. Olayların hepsi 7B sırasında
  oldu; 3B'de eşik altı ölçüm yok.
- **Commit belleği:** en yüksek, commit sınırının %90'ı. Disk takas dosyası büyüdükçe sınır da
  yükseldi.
- **Durdurma ve resume:** mevcut testler (`test_model_comparison_executor.py`) ve yeni
  deterministik testler (`tests/integration/test_memory_guard_audit.py`) sahte bellek
  ölçümleriyle doğruluyor:
  - koruma deneme başına tam bir kez ölçer;
  - deneme içindeki düşük değer çalışmayı durdurmaz;
  - model geçişindeki ölçümler kaydedilir ama uygulanmaz;
  - durdurmada deneme `PENDING` kalır ve `--resume` her denemeyi tam bir kez yürütür.
- **Değerlendirme:** pilotta veri kaybı veya hata olmadı. Ama 67 saatlik tam ablation'da,
  korumanın görmediği pencerede bellek baskısı daha uzun sürebilir ve diğer uygulamalar bunu
  ağırlaştırabilir.

## 7. Güvenlik ve bütünlük doğrulaması

- Pilot arşivi: 75 dosyanın SHA-256'sı doğrulandı; değişiklik yok.
- Önceki arşivler, benchmark'lar ve errata kayıtları: sağlama toplamları doğrulandı; değişiklik
  yok.
- SHPA bileşenleri: `git diff 7113650 -- app ':!app/benchmark'` boş.
- Bu aşamada LLM çağrısı yok. Yerel tokenizer GGUF blob'undan salt okunur yüklendi; model
  yüklenmedi.
- Bağımsız benchmark (`shpa-validation` 2.1.0) üzerinde hiçbir çalıştırma yok.
- GitHub push, PR veya merge yok.

## 8. İyileştirme önerileri (UYGULANMADI; onay bekliyor)

Bileşen değiştiren her öneri yeni bir sürüm, yeni yapılandırma karmaları ve yeniden dondurulmuş
bir ablation planı (r3) gerektirir.

**P0: tam ablation'dan önce gerekli**

1. **U+200B ile kesin kopyalama çelişkisini gider** (patch istemi/uygulama).
   - **(a)** Yalnızca gerçek sınır işaretlerini etkisizleştir (`<<<BEGIN_UNTRUSTED_FILE`,
     `<<<END_UNTRUSTED_FILE`); sınırlar zaten rastgele kimlik taşıyor.
   - **(b)** Ya da eşleştirmeden önce yalnızca etkisizleştirilmiş dizileri (`>>​>`,
     `<​<<`) geri çevir. Temel dosya bu dizileri zaten içeriyorsa reddet.
   - **Önerim:** (b). Deterministik, geri alınabilir ve istem güvenliğini değiştirmez.
     Kayıtlı önerilerle çevrimdışı doğrulanabilir.
2. **Sağlayıcının istemi kırptığını kaydet** (yalnızca ölçüm). Sağlayıcının bildirdiği istem
   token sayısı, kesin sayımdan küçükse denemeyi `provider_prompt_truncated` olarak işaretle ve
   raporda ortak değişken olarak ver.
   - A'nın davranışı değişmez (A, kırpılmaya açık "önceki sistem" olarak kalır).
   - Ama B − A farkının ne kadarının taşmadan geldiği görünür olur.
   - **Alternatif:** tüm kollarda `num_ctx`'i aşan istemi fail-closed reddetmek. Bu, A'nın
     tanımını değiştirir.

**P1: güçlü öneri**

3. **Bellek korumasının kör noktası.**
   - Model geçişinden ve sıfırlamadan sonra, ilk çağrıdan önce ikinci bir koruma ölçümü.
   - Deneme içi en düşük kullanılabilir bellek ve sayfalamanın deneme başına kaydedilmesi:
     yalnızca ölçüm, deneme kesilmez.
   - Tam ablation için işletim prosedürü: diğer uygulamaların ve Docker konteynerlerinin
     kapatılması.
4. **`analysis-validation-v2` onarım mesajı.** Test dosyası reddinde "ya da
   `is_supported=false`" seçeneğini kaldır. Reddi yalnızca test dışı somut gerekçeyle kabul et
   (`analysis-validation-v3`). C bileşeni değişir.
5. **Context Builder v3 bağımlılık düşürme.**
   - Bütçe veya tanım sınırını aşan bir bağımlılığı tamamen düşürmek yerine daraltılmış görünüm
     göster: imza ve hatalı test akışındaki tanımlayıcıların çevresi.
   - Hatalı assert'in çağrı zincirindeki tanımlara öncelik ver.
   - 700–1400 token'lık kullanılmayan payı kullan.
   - Context builder v4 gerektirir.

**P2: tasarım ve yorum**

6. **3B'nin rolü.** 3B, 6 testi suçlayan analizin 5'ini, 11 test dosyası düzenleme girişiminin
   tamamını ve doğrulama sonrası retlerin hepsini üretti. Tam ablation'da 3B'nin ikincil analiz
   olarak raporlanması düşünülebilir. Model kümesi kararı sizindir.
7. **Patch halüsinasyonu.** Dosyada hiç bulunmayan 8 blok var. Görünümde satır numaraları veya en
   yakın konumu bildiren geri bildirimli yeniden deneme, ayrı bir tasarım değişikliğidir;
   ertelenebilir.
8. **C − B karıştırıcısı.** Analiz istemi ve uygulama politikası birlikte değiştiği için C − B
   farkı bileşenlere atfedilemez. Analiz planında sınırlılık olarak yazılmalıdır.
9. **Pilot kapsamı.** Sonraki pilot, 12 desteklenen geliştirme vakasının tamamını kullanmalı.
   Yine çıkarımsal değil, ama 4 vakadan daha az anekdotsal olur.

## 9. Sonraki deney için tahmini maliyet

Ölçülen pilot süreleri (desteklenen denemeler): 3B ortalama 94 s, 7B ortalama 539 s (C'de
771 s); kol başına A 0,57 sa, B 0,60 sa, C 0,96 sa.

| Seçenek | Deneme | Tahmini süre | Not |
|---|---|---|---|
| P0/P1 düzeltmelerinin çevrimdışı doğrulanması | 0 LLM | < 1 sa hesaplama | kayıtlı önerilerin yeniden oynatılması, bağlam değerlendirmesi, testler |
| Aynı 30 denemelik pilotun tekrarı | 30 | ~2,1 sa (2–3 sa) | doğrudan karşılaştırılabilir |
| 12 desteklenen + 5 desteklenmeyen geliştirme vakası, 3 kol, 2 model, 1 tekrar | 102 (72 destekl.) | ~6,5 sa (5–9 sa) | 36 × 94 s + 36 × 539 s ≈ 6,3 sa, artı geçişler |
| Yalnızca 7B, 12 desteklenen vaka, 3 kol | 36 | ~5,4 sa (4–8 sa) | 3B'siz teknik kontrol |
| Tam ablation (r2 planı, değişiklik yoksa) | 936 | ~63–67 sa | ölçülen ortalamalar 63 sa, ön tahmin merkezi 67 sa |

- **Yeniden dondurma:** bileşen değiştiren öneriler (P0-1, P1-4, P1-5) uygulanırsa yapılandırma
  karmaları değişir. Tam ablation için r3 planı dondurulmalıdır.
- **Bellek:** 7B süreleri bellek baskısında uzayabilir. Üst sınırlar bu nedenle geniş tutuldu.
