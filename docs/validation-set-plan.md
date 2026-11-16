# Bağımsız Doğrulama Kümesi Planı (`shpa-validation` v1; plan, henüz vaka yok)

Bu belge, [experimental-protocol.md](experimental-protocol.md) §9'daki yöntemi somut bir plana
dönüştürür.

**Neden gerekli?** Mevcut 49 desteklenen vaka (`benchmark/v1`, `shpa-bench` 1.0.0) şu aşamalarda
kullanıldı:
- context builder v2'nin tasarımı: 4 vaka incelendi;
- oracle ölçümleri;
- smoke testi: 7 vaka;
- geri bildirim ablasyonu: 49 vaka.

Bu nedenle bu vakalar **geliştirme kümesidir**. Bunlarla elde edilen sonuçlar genelleme iddiası
taşıyamaz.

**Değiştirilmeyenler:** bu plan `benchmark/v1`'i değiştirmez. Yeni vakalar ayrı bir dizine
(`benchmark/validation-v1/`), ayrı manifest ve ayrı hash ile eklenecektir.

## 1. Hedef ve kapsam

- **Boyut:** desteklenen yedi kategorinin her birinden en az 7, toplam en az 49 vaka; ek olarak
  en az 5 kapsam dışı vaka (doğru reddi ölçmek için).
  - **Gerekçe:** bu boyut geliştirme kümesiyle aynıdır. Daha küçük bir küme, FAZ 7B'de görülen
    3 uyumsuz vaka gibi küçük farkları ayırt edemez.
- **Biçim:** mevcut vaka şeması kullanılır: `case.yaml`, `repo/`, `ci.log`, `fix/` (referans).
  Kaynak alanı `source.kind = open_source` olur ve depo URL'si, lisans, hatalı commit, düzeltme
  commit'i ve tarih kaydedilir.
- **Test ortamı:** Docker'da ağ kapalı, mevcut imaj (`self-healing-test-runner:py3.13`). İmajda
  bulunmayan bağımlılık gerektiren vakalar ya küçültülür ya da kümeye alınmaz (bkz. §4).

## 2. Kaynaklar (öncelik sırasıyla)

1. **Açık kaynak projelerde gerçek CI kırılmaları (tercih edilen)**
   - **Aday arama:** GitHub'da izin verici lisanslı (MIT, BSD-2/3, Apache-2.0) saf Python
     projelerinde, testleri kıran bir commit ile onu düzelten sonraki commit çiftleri aranır.
     Kaynaklar: Actions'ta başarısız → başarılı geçiş ya da "fix test" / "fix import" commit'leri.
   - **Lisans doğrulaması:** lisans, **ilgili commit'teki** `LICENSE` dosyasından okunur;
     dosyanın SHA-256 değeri ve SPDX kimliği vakaya yazılır. Lisansı belirsiz depolar alınmaz.
   - **Commit doğrulaması:**
     - hatalı commit'te hedef test başarısız, düzeltme commit'inde başarılı olmalıdır;
     - iki commit SHA'sı ve depo URL'si kaydedilir;
     - vaka oluşturma betiği her iki commit'i yeniden indirip sonucu tekrar üretir.
   - **Kontaminasyon:** commit tarihi kaydedilir. Kullanılan modelin (Qwen2.5) eğitim verisi kesim
     tarihinden **sonraki** commit'ler tercih edilir. Kesim tarihi model kartından doğrulanıp
     belgeye yazılmalıdır; burada varsayılmamıştır.
2. **Yayımlanmış hata veri kümeleri, örneğin BugsInPy (gerçek Python hataları, hata başına
   hatalı/düzeltilmiş commit kimlikleri)**
   - **Lisans:** projeye göre değişir; her vaka için ayrı ayrı doğrulanmalıdır.
   - **Kontaminasyon:** veri kümesi 2020'den beri kamuya açıktır, model eğitim verisinde
     bulunma olasılığı yüksektir. Bu vakalar ayrı bir alt küme olarak etiketlenir ve sonuçları
     ayrı raporlanır.
   - **Uygulanabilirlik:** büyük bağımlılıkları olan projeler (pandas, keras gibi) çevrimdışı
     test ortamına uygun olmayabilir.
3. **Bağımsız olarak yazılmış sentetik vakalar (yalnızca 1 ve 2 yetersiz kalırsa)**
   - **Bağımsızlık:** sistemi tasarlayan kişi dışında biri, sistem dondurulduktan sonra ve
     mevcut vakaları görmeden yazar.
   - **Etiketleme:** sentetik oldukları açıkça işaretlenir.

## 3. Seçim ve dondurma prosedürü

1. **Sistemi dondur:** değerlendirilecek sistem sürümü (git etiketi, yapılandırma hash'i,
   prompt hash'leri) vakalar toplanmadan **önce** sabitlenir.
2. **Önceden kayıtlı ölçütler:**
   - hata tek bir kategoriye düşer;
   - düzeltme, test dışı dosyalarda en fazla 3 dosya ve 50 satırdır;
   - hedef test deterministiktir: 3 tekrarda aynı sonucu verir;
   - çevrimdışı çalışır;
   - referans patch upstream düzeltmesinden alınır (test dosyası değişiklikleri hariç).
3. **Aday havuzu ve çekiliş:** ölçütleri karşılayan adaylar listelenir. Kategori başına vaka,
   seed'li rastgele çekilişle seçilir. Seçim sonuçlara bakılarak yapılmaz.
4. **Mühürleme:** küme oluşturulunca manifest ve hash commit'lenir (`benchmark/validation-v1/`,
   kendi `SHA256` değeriyle). Bu commit, deney çalıştırılmadan önce yapılır.
5. **Tek değerlendirme:** doğrulama kümesi her sistem sürümü için yalnızca bir kez çalıştırılır.
   Başarısız vakalar incelenebilir, ancak onlara dayanan değişiklikler yeni bir sistem sürümü ve
   yeni bir doğrulama kümesi gerektirir.

## 4. Vaka küçültme ve test ortamı

- **Küçültme:** depo, hatayı yeniden üreten en küçük dosya kümesine indirilir. Lisans ve telif
  başlıkları korunur, küçültme betiği kaydedilir.
- **Bağımlılıklar:** yalnızca standart kütüphane, pytest ve test imajındaki paketler kullanılır.
  Ek paket gerekiyorsa sürümü sabitlenmiş tekerlek dosyası ayrı ve hash'li bir imaj katmanına
  alınır; bu katman ayrı bir test ortamı sürümüdür.
- **Doğrulama:**
  - baseline Docker'da başarısız olmalıdır, referans patch ile başarılı olmalıdır;
  - oracle tavanı ölçülür;
  - sızıntı kontrolleri (§9.5) uygulanır.

## 5. Raporlama

- **Ayrı tablolar:** geliştirme kümesi (`benchmark/v1`) ve doğrulama kümesi sonuçları ayrı
  verilir. Genelleme iddiası yalnızca doğrulama kümesine dayanır.
- **Alt kümeler:** açık kaynak, yayımlanmış veri kümesi ve sentetik alt kümeler ayrı raporlanır.
  Kontaminasyon riski etiketi her vakada bulunur.
- **İstatistik:** aynı analiz planı kullanılır (§12.7).

## 6. İş adımları ve onay

1. Aday arama betiği: yalnızca okuma yapar ve GitHub API'sini kimlik bilgisi olmadan kullanır;
   gerekirse kimlik bilgisi `.env` üzerinden verilir.
2. Lisans ve commit doğrulaması ile vaka oluşturucu.
3. Mühürleme commit'i.
4. Oracle ölçümü.
5. Model deneyi.

Her adım ayrı onay gerektirir. Bu fazda hiçbir vaka toplanmamış ve hiçbir dış servise istek
gönderilmemiştir.
