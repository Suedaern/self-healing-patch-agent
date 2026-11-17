# Arşiv: `model-comparison-v1-precheck-1` (gerçek modellerle teknik ön kontrol, FAZ 7D-1)

- **Kapsam:** `scripts/model_precheck.py --config experiments/configs/model-comparison-v1.yaml`.
  Toplam **2 LLM çağrısı** yapıldı, model başına bir. Bu çağrı, izolasyon prosedüründeki ısınma
  isteğidir (sabit JSON prompt'u).
- **Kapsam dışı:** benchmark vakası çalıştırılmadı; başarı değerlendirmesi yoktur.
- **Amaç:**
  - doğru modelin, doğru digest ile yüklendiğini;
  - HTTP isteklerinin eksiksiz kaydedildiğini;
  - kaynak örnekleyicisinin doğru süreci izlediğini;
  - bellek korumasının çalıştığını

  doğrulamak.
- **Zaman (UTC):** 2026-11-17 06:43:03 → 06:43:18. Örnekleyici, 06:42:53 → 06:43:23 arası
  31 örnek aldı.

## Dosyalar

| Dosya | İçerik |
|---|---|
| `precheck.json` | Betiğin çıktısı: izolasyon olayları, ısınma kayıtları ve her HTTP isteği, bellek koruması okuması ve öz testi, son boşaltma |
| `host_samples.jsonl` | `scripts/sample_host_resources.ps1` örnekleri (1 s) |
| `host_check.json` | Model pencerelerine göre örnekleyici özeti (`host_check.py.txt`) |

## Kod durumu ve sınırlar

- **Kod:** ön kontrol, commit `855a25f`'teki uygulamanın commit edilmeden hemen önceki haliyle
  çalıştı.
- **Sonradan yapılan değişiklikler:**
  - testlerdeki stil düzeltmeleri;
  - `scripts/summarize_host_samples.py` içindeki CPU hesabı düzeltmesi. Bu düzeltme, pencere
    içinde sonlanan süreçlerin CPU süresini sayar ve bu ön kontrolün verisinde bulunmuştur.
- **Yeniden hesaplama:** `host_check.json` düzeltilmiş özetleyiciyle yeniden hesaplanmıştır. Ham
  dosyalar (`precheck.json`, `host_samples.jsonl`) değiştirilmedi.
- **Yeniden çalıştırılmadı:** onaylanan bütçe model başına en fazla bir LLM çağrısıdır.
- **`Pages Input/sec`:** model dosyasının belleğe eşlenerek okunmasını da sayar. Takas için asıl
  sinyal sayfa dosyası kullanımıdır: 7B yüklenirken 1 808 → 2 025 MiB.

## Sonuç özeti

- **3B:** önceden yüklü model yoktu.
  - Digest doğrulandı (`357c53fb…`).
  - Yükleme 3,59 s, ısınma 4,06 s.
  - 2 211 MiB, tamamı GPU'da.
  - 1 HTTP isteği (200).
- **7B:**
  - 3B boşaltıldı (103 ms) ve `/api/ps`'in boş olduğu doğrulandı.
  - Digest doğrulandı (`845dbda0…`).
  - Yükleme 8,04 s, ısınma 9,91 s.
  - 5 158 MiB, 2 153 MiB'ı GPU'da.
  - Kullanılabilir bellek 5 110 → 2 086 MiB.
  - 1 HTTP isteği (200).
- **Son boşaltma:** `/api/ps` boş, `llama-server` süreci kalmadı, GPU belleği 0 MiB.
- **Bellek koruması:** gerçek okuma 5 078 MiB (eşik 768, geçti). İmkânsız eşikle yapılan öz test
  durdu.
