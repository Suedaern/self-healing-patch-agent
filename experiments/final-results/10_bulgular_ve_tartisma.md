# 10. Bulgular ve Tartışma (makale metni taslağı)

> Bu metin yalnızca bu aşamada ölçülen sonuçlara dayanır. Sayılar `results/results.json` ve
> `results/tables.md` dosyalarından alınmıştır. Hipotez testi yapılmamıştır.

## Bulgular

**Uçtan uca onarım.** Dondurulmuş SHPA-v2 r3 sistemi, iki küçük yerel modelle (Qwen2.5 3B ve 7B,
Q4_K_M) yürütülen 54 denemenin hiçbirinde doğrulanmış onarım üretmedi.

- Geliştirme pilotunda desteklenen 24 denemede doğrulanmış onarım oranı 0/24'tür
  (Wilson %95 GA: 0,00–0,14).
- Bağımsız değerlendirmede desteklenen 18 denemede bu oran 0/18'dir (GA: 0,00–0,18).
- İlk denemede başarı da iki bölümde sıfırdır.

**Analiz aşaması.** Analiz çağrılarının büyük bölümü şemaya uygun çıktı üretti: pilotta
20/24, değerlendirmede LLM'e ulaşan 12 denemenin 11'i. Ancak analizin hatalı dosyayı doğru
göstermesi daha seyrektir:

- pilotta 12/24 deneme;
- değerlendirmede 4/18 deneme.

**Yama aşaması.** Yama adımları neredeyse her zaman şemaya uygundu (pilot 57/58,
değerlendirme 33/33). Buna karşın uygulanabilirlik düşüktü: pilotta adımların 13/58'i,
değerlendirmede 2/33'ü uygulanabildi.

- **En sık ret nedeni:** modelin değiştirmek istediği kod bloğunun dosyada birebir
  bulunamaması (`block_not_found`, 36 adım).
- **Hedef testlere ulaşan yamalar:** iki pilot denemesinde (C kolu, 7B) yama uygulanıp hedef
  testler çalıştırıldı, testler geçmedi. Değerlendirmede hiçbir deneme bu aşamaya ulaşmadı.

**Güvenlik.** 23 yama adımı güvenlik politikasınca reddedildi; hepsi test dosyasını değiştirme
girişimiydi (`test_file_forbidden`). Bu retler büyük çoğunlukla 3B modelden geldi (20/23).

- Güvenlik doğrulamasından geçmeden uygulanan yama, kanıtsız doğrulama ve PR işlemi
  gözlenmedi.
- Bellek koruması dört denemede baskıyı yakaladı ve deneyi durdurmadan toparlandı.

**Sınıflandırıcı.** Değerlendirmede sınıflandırıcı 4 vakanın 2'sinde benchmark etiketiyle
uyuşmadı:

- desteklenen bir vakayı (`pytest.raises` ile beklenen istisnanın oluşmadığı bir hata)
  LLM'den önce reddetti;
- desteklenmeyen olarak etiketlenmiş ama günlüğünde `AssertionError` bulunan bir vakayı
  kabul etti.

Bu nedenle değerlendirmede desteklenen denemelerin üçte biri (6/18) modele hiç ulaşmadı.

**Kollar.** Uçtan uca ölçüt kolları ayırt etmedi. Ara ölçütlerde iki bölümde aynı yönde bir
sıralama gözlendi: analizin referans dosyayı göstermesi kol A < B < C.

- Pilotta 1/8, 4/8 ve 7/8; değerlendirmede 0/6, 1/6 ve 3/6.
- Eşleşik birimlerde C'nin doğru, A'nın yanlış olduğu çiftler pilotta 6, değerlendirmede 3.
  Ters yönde çift gözlenmedi.
- Yama uygulamada C kolu pilotta önde (5/8 deneme), değerlendirmede ise hiç yama uygulanamadı
  (0/6).
- Güvenlik reddi yalnızca A ve B kollarında görüldü.
- Kol A'da istem sınırı yoktur. Pilotta 4 denemede istem bağlam penceresini aştı (en fazla
  9271 token), değerlendirmede aşmadı.

**Model boyutu.** 7B model pilotta ara aşamalarda 3B'den daha iyi sonuç verdi:

- doğru dosya: 8/12 ve 4/12;
- yama uygulanan deneme: 7/12 ve 1/12.

Değerlendirmede bu fark gözlenmedi (2/9 ve 2/9; 2/9 ve 0/9). 7B'nin bedeli belirgindi:

- Çıkış hızı yaklaşık 4 token/s, 3B'de yaklaşık 47 token/s.
- Pilot deneme süresi medyanları 3,7–5,6 kat daha uzundu.
- Ollama, 7B modelin 5158 MiB'lık belleğinin yalnızca 2153 MiB'ını 4 GiB'lık GPU'ya
  yerleştirdi.

## Tartışma

**Ana bulgu: sıfır onarım.** Ana bulgu olumsuzdur. Bu donanım sınıfında ve bu model
boyutlarında, sistemin güvenlik ve doğrulama katmanları tasarlandığı gibi çalıştı, fakat
modeller doğrulanabilir onarım üretemedi. Başarısızlık ağırlıklı olarak tek bir noktada
yoğunlaştı: modelin önerdiği düzenlemenin kaynak dosyaya birebir uygulanması.

- Şema geçerliliğinin neredeyse tam olması, sorunun biçim değil içerik ve kopyalama doğruluğu
  olduğunu düşündürür.
- Model, değiştireceği kodu dosyadaki haliyle aktaramamaktadır.

Bu, küçük modellerle blok değiştirme biçiminin kırılgan olduğuna işaret eder. Ancak bu
çalışmada alternatif yama biçimleri karşılaştırılmadığı için bu bir çıkarım değil, gözlemdir.

**Güvenlik politikası.** Güvenlik politikası, özellikle 3B modelin test dosyalarını
değiştirerek testleri geçirme eğilimini engelledi. Test dosyası yasağı olmasaydı bu
denemelerden bazılarının "başarılı" görünebileceği, yani testlere dayalı doğrulamanın
aşırı uyuma açık olacağı göz önünde tutulmalıdır. Bu bulgu, fail-closed doğrulamanın ve test
dosyası yasağının küçük modellerle birlikte gerekli olduğunu destekler; ancak bunun nicel
etkisi ölçülmedi.

**C kolundaki analiz farkı.** Pilot ve değerlendirmede aynı yönde gözlendi. Kollar birden
fazla bileşende ayrıldığı için fark tek bir bileşene atfedilemez. C'nin doğru dosyayı daha
sık göstermesi, değerlendirmede uygulanabilir yamaya dönüşmedi. Bu, analiz doğruluğunun
gerekli ama yeterli olmadığını gösterir.

**Pilot ile değerlendirme arasındaki fark.** Pilotta ara aşamalar daha iyi sonuç verdi
(örneğin doğru dosya 12/24'e karşı 4/18). Bu, geliştirme vakalarının iyimser yanlılığıyla
tutarlıdır, ama vaka zorluğu farkından da kaynaklanabilir.

**Sınıflandırıcı.** Sınıflandırıcı hataları, desteklenen kategori tanımının CI günlüğündeki
tek bir istisna satırına bağlı olmasının kırılganlığını gösterir.

**Sınırlılıklar.** Bütün sonuçlar şu koşullarla sınırlıdır (ayrıntı: bölüm 9):

- çok küçük örneklem (değerlendirmede 3 desteklenen vaka);
- tek tekrar;
- sabit oturum sırası;
- tek donanım ve tek model ailesi.

Sıfır başarı, bu koşullarda bile sistemin onarım üretemeyeceğini kanıtlamaz. Değerlendirme
için GA üst sınırı 0,18'dir ve daha büyük modellerle ya da farklı yama biçimleriyle sonuçlar
farklı olabilir. Bu çalışma bunu test etmedi.

---

## Results and Discussion (English summary)

Across 54 trials, the frozen SHPA-v2 r3 system did not produce a single verified repair with
Qwen2.5 3B or 7B (Q4_K_M) on a laptop GPU:

- development pilot: 0/24 supported trials (Wilson 95% CI 0.00–0.14);
- independent evaluation: 0/18 (CI 0.00–0.18).

**Analysis stage.** The analysis output was usually schema-valid (pilot 20/24; evaluation 11
of the 12 trials that reached the model). It pointed to the reference fix file less often
(12/24 and 4/18).

**Patch stage.** Patch steps were almost always schema-valid (57/58, 33/33), but rarely
applicable (13/58, 2/33). The dominant failure was `block_not_found`: the model's "old block"
did not match the file verbatim.

**Safety.** The security policy rejected 23 steps, all of them attempts to modify test files,
mostly by the 3B model. No unsafe patch was applied, no verification lacked evidence and no
pull request was opened.

**Classifier.** In the evaluation the classifier disagreed with the benchmark label on 2 of 4
cases, so 6 of 18 supported trials never reached the model.

**Arms.** Arm C pointed to the right file more often (A < B < C in both phases), but this did
not translate into applicable patches in the evaluation.

**Model size.** The 7B model was better on intermediate stages in the pilot only. It was
about ten times slower in output speed, because only about 42% of it fit into the 4 GiB GPU.

All differences are descriptive. Small samples, a single repetition, a fixed session order and
a single hardware and model family preclude significance or generalisation claims.
