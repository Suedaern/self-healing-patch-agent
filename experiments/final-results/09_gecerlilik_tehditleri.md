# 9. Geçerlilik tehditleri ve sınırlılıklar

## 9.1 İç geçerlilik

- **Geliştirme vakası yanlılığı (pilot).** Pilotun 5 vakası (shpa-validation 1.0.0) sistem
  geliştirilirken defalarca incelendi; bileşenler kısmen bu vakalardaki hatalara bakılarak
  tasarlandı. Pilot sonuçları sistemin başarımını iyimser gösterebilir ve bağımsız bir ölçüm
  sayılmamalıdır. Bu nedenle pilot ve değerlendirme hiçbir tabloda birleştirilmedi.
- **Oturum sırası.** Kollar sabit sırayla (A, B, C) ayrı oturumlarda çalıştı. Isınma, disk
  önbelleği, ısıl durum ya da arka plan süreçleri kollar arasında sistematik fark yaratmış
  olabilir. Süre ve kaynak karşılaştırmaları bu yüzden temkinli okunmalıdır. Her denemeden önce
  model bellekten boşaltıldı; bu, etkiyi azaltır ama ortadan kaldırmaz.
- **Belirlenimsizlik.** temperature 0 ve seed 42 kullanıldı. Yine de GPU/CPU katman paylaşımı,
  bellek durumu ve Ollama sürümüne bağlı küçük sayısal farklar çıktıyı değiştirebilir. Her
  kombinasyon bir kez çalıştırıldı; tekrarlar arası değişkenlik ölçülmedi.
- **Kol A'daki kırpılma.** Kol A'da tam istem sınırı yoktur; `num_ctx` 8192'yi aşan istemler
  sağlayıcı tarafından sessizce kırpılabilir. Bu davranış önceden kaydedildiği gibi değiştirilmedi,
  yalnızca `prompt-diag-v1` ile teşhis edildi. A ile B/C arasındaki farkların bir kısmı bu
  kırpılmadan kaynaklanıyor olabilir; kolların bileşen etkisi tek başına yalıtılamaz.
- **Kollar birden fazla bileşende ayrılıyor.** B, A'dan bağlam oluşturucu ve istem sınırında;
  C, B'den analiz istemi, analiz doğrulaması ve yama uygulama yönteminde ayrılır. Gözlenen bir
  fark tek bir bileşene atfedilemez.
- **Ölçüm tanımları.** "Analiz doğru dosya" ölçütü, analizin `affected_files` listesinin
  referans düzeltmenin dosyalarından birini içermesidir. Bu, kök neden açıklamasının doğruluğunu
  ölçmez; doğru dosyayı farklı nedenle seçen bir analiz de doğru sayılır. Referans düzeltmeden
  farklı ama geçerli bir onarım, yalnızca testler geçerse başarı sayılır; dosya hedefleme
  ölçütünde ise kaçırılabilir.
- **Testlere dayalı doğrulama.** `fail-closed-v1` yalnızca vaka testleri ve seçilen regresyon
  testleriyle karar verir. Testleri geçen ama anlamca yanlış bir yama başarı sayılabilir
  (aşırı uyum riski). Testleri değiştiren yamalar güvenlik politikasıyla yasaklandığı için
  testleri zayıflatarak geçme yolu kapalıdır.

## 9.2 Dış geçerlilik

- **Örneklem büyüklüğü.** Değerlendirmede 4 vaka (3 desteklenen, 1 desteklenmeyen), pilotta 5
  vaka vardır. Kol × model hücresi başına desteklenen deneme sayısı pilotta 4, değerlendirmede
  3'tür. Wilson aralıkları bu yüzden çok geniştir; oranlar genellenemez ve kol ya da model
  farkları için anlamlılık iddiası yapılmaz.
- **Vaka havuzu.** shpa-validation 2.1.0 havuzu 18 küçük/orta ölçekli saf Python projesinden
  oluşur. Kategori, sınıflandırıcının desteklediği hata türleriyle sınırlıdır. Derlenen
  uzantılar, çok dilli depolar, büyük monorepo'lar ve gerçek CI ortamları temsil edilmez.
- **Seçim kuralı.** Vakalar tuzlu SHA-256 sıralamasıyla, sonuçtan bağımsız seçildi ve
  çalıştırmadan önce commit edildi (`8dd8499`). Bu, seçim yanlılığını önler ama seçilen 4
  vakanın havuzu temsil ettiğini garanti etmez.
- **Modeller ve donanım.** Yalnızca Qwen2.5 3B ve 7B (Q4_K_M) ile tek bir dizüstü bilgisayar
  (GTX 1650 4 GiB, 16 GB RAM) kullanıldı. 7B model VRAM'e tam sığmadığı için katmanların bir
  kısmı CPU'da çalıştı; süre ve kaynak sonuçları bu donanıma özgüdür. Daha büyük modellere veya
  bulut API'lerine genelleme yapılamaz.
- **Tek tekrar.** Her (vaka, kol, model) birimi bir kez çalıştırıldı.

## 9.3 Yapı geçerliliği

- **CI günlüğü.** Vakaların CI günlükleri, ebeveyn commit üzerinde testlerin çalıştırılmasıyla
  yeniden üretildi (BugsInPy tarzı). Gerçek CI günlükleri daha gürültülü, daha uzun ve farklı
  biçimde olabilir.
- **Token sayıları.** Tam istem token sayısı yerel GGUF tokenizer ile hesaplandı; sağlayıcının
  bildirdiği sayılarla farklar teşhis kaydında tutulur. Kırpılma "şüphesi" bir göstergedir,
  kesin kanıt değildir.
- **Kaynak ölçümleri.** Makine kaynakları 1 s aralıkla örneklendi. Bu aralıktan kısa
  sıçramalar kaçırılabilir. LLM belleği ve VRAM, Ollama `/api/ps` raporuna dayanır.

## 9.4 Kapsam sınırlılıkları

- **Çalıştırılmayan planlar.** 102 ve 936 denemelik r3 ablation planları, bütçe sınırı
  (en fazla 54 gerçek LLM denemesi) nedeniyle çalıştırılmadı. Bu raporda o planların
  sonuçlarına dair hiçbir iddia yoktur.
- **Değerlendirmenin kapsamı.** 4 vaka × 3 kol × 2 model = 24 kombinasyonun tamamı önceden
  tanımlandı. Eksik bir kombinasyon olursa tablolarda eksik olarak gösterilir, tamamlanmış gibi
  sunulmaz.
- **Bilinen çözülmemiş sorunlar.** `parse-microsecond-precision` vakası için ek bağlam
  algoritması geliştirilmedi; kullanıcı yönergesi gereği bu sorun açık bırakıldı.
- **Değişiklik yapılmadı.** Sistem kodu, istemler, yama politikası ve model yapılandırması
  deney sonuçlarına göre değiştirilmedi. Hiçbir deneme sonucuna göre seçilerek yeniden
  çalıştırılmadı ve hiçbir deneme yeniden sınıflandırılmadı.
