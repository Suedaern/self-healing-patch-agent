# 08. SPACE çerçevesi değerlendirmesi

SPACE (Forsgren vd., 2021) geliştirici verimliliğini beş boyutta ele alır. Bu projede **insan geliştiricilerle çalışma yapılmadı**. Bu yüzden boyutlar üç gruba ayrıldı:

- **Doğrudan ölçülen:** sistemin kendi çıktısı (onarım başarısı, ajan aktivitesi).
- **Dolaylı gösterge:** makine maliyeti (süre, token, bellek). Bunlar geliştirici verimliliği değildir.
- **Ölçülmeyen:** memnuniyet, iletişim ve iş birliği.

**Kurallar:**

- Ölçülmeyen boyutlara puan verilmedi.
- Toplam bir "verimlilik skoru" üretilmedi.
- İnsanlara göre zaman tasarrufu iddia edilmez; karşılaştırmalı çalışma yoktur.

Özet: Tablo 10 (`tables/csv/tab10_space_framework.csv`). Bütün sayılar `data/verified_metrics.csv` içindedir.

## 8.1 S: Memnuniyet ve iyi oluş

- **Durum:** ölçülmedi (NOT_EXECUTED).
- Kullanıcı ya da geliştirici anketi, görüşme veya kullanılabilirlik çalışması yapılmadı.

## 8.2 P: Performans (doğrudan ölçüldü, sistem çıktısı)

| Ölçüt | Değer | Kaynak |
|---|---|---|
| E2E onarım başarısı, sentetik (7D-2) | 3B 58/147 (0,395); 7B 89/147 (0,605) | M019, M032 |
| İlk denemede başarı, sentetik (7D-2) | 3B 43/147; 7B 83/147 | M020, M033 |
| Strateji etkisi (7C-2, 3B) | Tek 44/147; YD 55/147; YD+GB 48/147 | M001, M004, M007 |
| Gerçek dünya (8B) | 3B 0/36; 7B 0/36 | M059, M060 |
| Final r3 | pilot 0/24; değerlendirme 0/18 | M061, M070 |
| Doğru hedef dosya (final r3, analiz) | pilot 12/24; değerlendirme 4/18 | M064, M073 |
| Şema geçerli yama adımı (final r3) | pilot 57/58; değerlendirme 33/33 | M067, M076 |
| Uygulanan yama adımı (final r3) | pilot 13/58; değerlendirme 2/33 | M068, M077 |

Bu bir **sistem performansı** ölçümüdür. Geliştiricinin performansı ölçülmedi.

## 8.3 A: Aktivite (doğrudan ölçüldü, ajan aktivitesi)

| Ölçüt | 3B | 7B | Kaynak |
|---|---|---|---|
| LLM mantıksal çağrısı (7D-2) | 475 (6 başarısız) | 416 (0 başarısız) | M030, M031, M043, M044 |
| Süresi kayıtlı Docker test koşusu (7D-2) | 245 | 270 | M055, M056 |
| Yama adımı (final r3) | pilot 58, değerlendirme 33 (iki model birlikte) | | M067, M076 |

Yeniden deneme sayısının dağılımı fig11 ve `data/figure_data/fig11_stages.csv` içindedir. Geliştirici aktivitesi (commit, inceleme) ölçülmedi.

## 8.4 C: İletişim ve iş birliği

- **Durum:** ölçülmedi. Yalnızca mekanizma vardır.
- **Uygulanan mekanizmalar:**
  - taslak PR açma, yalnızca `self-healing/*` dalına push, merge yok (`app/services/pull_requests/`, `app/infrastructure/git/publisher.py`);
  - yapılandırılmış ajan kayıtları (`appendix/agent_logs/`).
- **Ölçülmeyenler:** insan incelemesi, PR etkileşimi, geliştiricinin yamayı kabul ya da ret oranı.
- Canlı GitHub ortamında çalıştırılmadı. Deneylerde benchmark yürütücüsü PR aşamasına geçmez.

## 8.5 E: Verimlilik ve akış (dolaylı gösterge, makine maliyeti)

| Ölçüt | 3B | 7B | Kaynak |
|---|---|---|---|
| Deneme süresi medyanı (7D-2) | 31,0 s | 104,8 s | M022, M035 |
| Çıktı hızı medyanı | 51,5 token/s | 5,7 token/s | M023, M036 |
| Ollama süreç belleği / VRAM kısmı | 2211 / 2211 MiB | 5159 / 2153 MiB | M025–M026, M038–M039 |
| Başarılı onarım başına süre | 81,8 s | 194,3 s | M028, M041 |
| Başarılı onarım başına token | 16 203 | 8764 | M029, M042 |
| Başarılı onarım başına maliyet, final r3 | **TANIMSIZ** (0 başarı) | **TANIMSIZ** | M069, M078 |

Bu değerler yerel donanımdaki makine maliyetidir (Tablo 7). Geliştiricinin akış durumu veya kesinti süresi ölçülmedi. Bu değerlerden insan zamanı tasarrufu çıkarılmamalıdır.

## 8.6 Raporda kullanılabilecek ifade

> "SPACE çerçevesinin yalnızca Performans ve Aktivite boyutları sistem çıktısı düzeyinde doğrudan ölçülmüş; Verimlilik boyutu makine maliyeti üzerinden dolaylı olarak gösterilmiştir. Memnuniyet ile İletişim ve İş Birliği boyutları için kullanıcı çalışması yapılmadığından bu boyutlar değerlendirilmemiştir."
