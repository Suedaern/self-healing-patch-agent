# Arşiv: `oracle-validation-441-r2` (441 denemelik interleaved planın sahte LLM doğrulaması)

Bu arşiv, ana deney planının (`strategy-ablation-v1.yaml`) gerçek model kullanmadan yapılan
uçtan uca harness doğrulamasıdır. Bir araştırma sonucu **değildir**: oracle modeli referans
düzeltmeyi oynatır, bu yüzden tüm denemeler başarılıdır.

| Alan | Değer |
|---|---|
| Yapılandırma | `config.yaml` (= `experiments/configs/strategy-ablation-v1-oracle-validation.yaml`): ana yapılandırmanın birebir kopyası; yalnızca model `oracle`, çalıştırıcı `local`, ısınma ve bağlantı ölçümü kapalı |
| Sıra | `interleaved-v1`, `order_seed` 20261116, `min_case_gap` 3 |
| Plan kontrolü | 441 planlandı / 441 beklendi / 441 tekil kombinasyon; konumlar kesintisiz; en küçük vaka aralığı 3; art arda aynı vaka 0 |
| Yürütme | Oturum 1'de 150 deneme (`--max-trials 150` ile kesildi), oturum 2'de (`--resume`) 291 deneme |
| Sonuç | 441/441 `COMPLETED`; her deneme tam bir kez yürütüldü (`executions` = 1); gerçek sıra planlanan sırayla birebir aynı |
| Süre | 2 593 s (yerel oracle çalıştırıcı) |

## Önceki deneme (`oracle-validation-441`, arşivlenmedi)

Aynı doğrulamanın ilk denemesinde, yeniden başlatmadan sonra 2 denemede harness hatası çıktı
(`mnf-01` ve `dep-01`, `GitCommandError: git commit failed`).

- **Neden:** `run_scenario` anlık görüntü depolarını süreç içi bir sayaçla adlandırıyordu. Bu
  sayaç her süreçte 1'den başlıyor; aynı vaka aynı numaraya düşünce önceki oturumun deposu
  yeniden kullanılıyordu.
- **Düzeltme:** var olan dizinler artık atlanıyor. Düzeltme regresyon testiyle doğrulandı:
  test düzeltmeden önce başarısız, sonra başarılı.
- **Doğrulama:** bu arşiv, düzeltmeden sonra sıfırdan yapılan tekrardır.

Ham veritabanı, boyutu ve araştırma değeri olmaması nedeniyle arşive dahil edilmedi.
Tüm dosyalar `SHA256SUMS` ile korunur.
