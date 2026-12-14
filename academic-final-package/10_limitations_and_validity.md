# 10. Sınırlılıklar ve geçerlilik tehditleri

Bu belge bütün deneyleri (7C-2, 7D-2, 8B, final r3) birlikte ele alır. Final r3'e özgü ayrıntılar dondurulmuş `experiments/final-results/09_gecerlilik_tehditleri.md` belgesindedir. Buradaki maddeler onunla çelişmez, onu tamamlar.

## 10.1 İç geçerlilik

- **Belirlenimsizlik.** temperature 0 ve sabit seed kullanıldı. Yine de aynı yapılandırmanın iki ayrı koşusu farklı sonuç verdi: 7C-2 YD 55/147, 7D-2 3B 58/147. Kaynağı ayrıştırılmadı. Raporda iki değer ayrı verilmelidir.
- **Tekrarlar bağımsız değildir.** 7C-2/7D-2'de her vaka 3 kez çalıştı. Analiz vaka düzeyinde eşleşik yapıldı. Deneme düzeyi aralıklar karşılaştırma için kullanılmadı (`05` §5.1).
- **Sıra etkileri.** 7C-2 karışık sıra (seed 20261116), 7D-2 ABBA model blokları (seed 20261117) kullandı. Final r3'te kollar sabit sırayla ayrı oturumlarda çalıştı; süre karşılaştırmaları temkinli okunmalıdır.
- **Final r3 kolları birden fazla bileşende ayrılır.** Bir fark tek bileşene atfedilemez. Kol A'da tam istem sınırı yoktur; sessiz kırpılma olabilir.
- **Test tabanlı doğrulama.** Testleri geçen ama anlamca yanlış bir yama VERIFIED olabilir. Test dosyası değiştiren yamalar yasak olduğu için testleri zayıflatarak geçme yolu kapalıdır, ancak zayıf testler riski kalır. Bu risk ayrıca ölçülmedi.
- **Errata** (`experiments/errata/`; arşivler değiştirilmedi, düzeltmeler ayrı dosyalardadır):
  - 7C-2 E1: sessiz HTTP yeniden denemeleri. E2: Strict analiz post hoc'tur.
  - 8B E1: pozisyon 71'deki altyapı hatası, Docker Desktop'ın kullanıcı tarafından kapatılmasından kaynaklandı. Sonuç `infra_error` olarak kaldı (E2E'de başarısız, Strict paydası dışında), yeniden çalıştırılmadı.
  - 8B E2: bağlam kapsamı ifadesi düzeltildi (referans dosyalar bağlamdaydı, yalnızca bazı parçaları atlandı).
  - **8B E3: 66 analiz isteminin 18'i 8192 token bağlam penceresini aştı** (3 vaka, 3B ve 7B). Bu 18 istemin hiçbiri tek çağrıda başarılı olmadı. 8B'deki 0/72 sonucunun bir kısmı bu kırpılmayla ilişkili olabilir. Bu bulgu final r3'teki tam istem bütçesinin (prompt-budget-v1) gerekçesidir.
  - FAZ 8C-2B teknik pilotu (`shpa-v2-pilot-1`; final r3 değildir, bu pakette sonuç olarak kullanılmadı) E1 ve E3: model retlerinin gerekçesi ve bir kök neden yorumunun düzeltmesi.
- **Eksik süre verisi.** 7D-2'de 61 test koşusunda kurulum hatası nedeniyle süre yoktur. Süre medyanları süresi kayıtlı koşulardan hesaplandı (n = 245 / 270).
- **Sağlayıcı hataları.** 7D-2 3B'de 4 Ollama HTTP 500 hatası ("token repeat limit") vardır. Bu denemeler E2E paydasında başarısız sayıldı; Strict tanımı gereği (`docs/metrics-definition.md`) Strict paydasından çıkarıldı (3B Strict paydası 141).

## 10.2 Dış geçerlilik

- **Sentetik benchmark.** shpa-bench 1.0.0 49 desteklenen sentetik vakadan oluşur. Vakalar bu proje için tasarlandı. Sentetik başarı (en çok %60,5) gerçek dünyaya taşınmadı: 8B 0/72, final r3 0/42.
- **Gerçek dünya örneklemi küçüktür.** 8B 12, pilot 4, değerlendirme 3 desteklenen vaka. Wilson %95 üst sınırları 0,24–0,56 arasıdır. "%0 başarı oranı" genellemesi yapılamaz.
- **8B holdout değildir.** 8B vakaları sonraki geliştirmede (FAZ 8C) incelendi. Final pilot r3 de geliştirme vakalarıdır. Yalnızca final değerlendirme r3 (shpa-validation 2.1.0, 3 vaka) bağımsızdır.
- **Model ve donanım.** Yalnızca Qwen2.5 3B/7B (Q4_K_M), tek bir dizüstü bilgisayar (GTX 1650 4 GB). 7B'nin bir kısmı CPU'da çalıştı. Sonuçlar daha büyük modellere veya bulut API'lerine genellenemez.
- **Dil ve proje türü.** Yalnızca saf Python, küçük/orta projeler. Sınıflandırıcının desteklediği hata türleriyle sınırlı.
- **CI günlükleri yeniden üretildi.** Gerçek CI günlükleri değildir.

## 10.3 Yapı geçerliliği

- **E2E ve Strict farklı paydalar kullanır.** Strict post hoc'tur (7C-2 E2).
- **"Doğru dosya" ölçütü** kök neden doğruluğunu ölçmez; yalnızca hedef dosyayı ölçer.
- **Başarılı onarım başına maliyet** sıfır başarıda tanımsızdır (TANIMSIZ). Sıfır ya da sonsuz olarak verilmedi.
- **SPACE** boyutlarının yalnızca bir kısmı sistem çıktısı düzeyinde ölçüldü. İnsan verimliliği ölçülmedi (`08`).

## 10.4 Sistem sınırlılıkları

- **Sınıflandırıcı yanlış reddi.** Final değerlendirmede desteklenen bir vaka (`xmltodict-validate-xml-comments`) 6/6 denemede desteklenmeyen sayıldı. 18 desteklenen denemenin 6'sı LLM'e hiç ulaşmadı.
- **İstem bütçesi.** Bütçeyi aşan girdiler (pyasn1, kol C: 6291 > 6144 token) çağrı yapılmadan reddedilir. Büyük depolarda kapsamı daraltır.
- **AST kontrolü** yalnızca safe-v2'de (kol C) vardır. Ana deneylerde etkin değildi.
- **Canlı GitHub ve PR akışı** çalıştırılmadı. Deneylerde PR aşaması kapalıydı.
- **Güvenlik:** OPA yok; sızma testi yok; Docker paylaşılan çekirdek kullanır; tekrar koruması zaman penceresiz (`06` §6.5).
- **Yama formatı karşılaştırması** (BLOCK_REPLACEMENT / UNIFIED_DIFF) yapılmadı. Bütün deneyler `block_replacement` kullandı.

## 10.5 Kanıt paketi sınırlılıkları (FAZ 9)

- Coverage eskidir (2026-11-15). Son tam test koşusu arşivlenmedi. Mutasyon testi yapılmadı (`07`).
- LaTeX tabloları ve şekil kodları derlenmedi; ortamda LaTeX yoktur (`14`).
- fig08 aralıkları bu paket için post hoc hesaplandı (bootstrap seed 20261214).
- Etik beyandaki insan denetimi maddeleri teyit bekliyor (`09`).
