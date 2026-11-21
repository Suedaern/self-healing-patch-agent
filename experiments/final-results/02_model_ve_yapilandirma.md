# 2. Model ve yapılandırma tablosu

## 2.1 Modeller

| Anahtar | Ollama modeli | Digest (SHA-256) | Nicemleme | Tokenizer (yerel GGUF) |
|---|---|---|---|---|
| 3B | `qwen2.5:3b-instruct-q4_K_M` | `357c53fb659c5076de1d65ccb0b397446227b71a42be9d1603d46168015c9e4b` | Q4_K_M | `qwen2-bpe:f6e16ab7b947` |
| 7B | `qwen2.5:7b-instruct-q4_K_M` | `845dbda0ea48ed749caafd9e6037047aa19acfcfd82e704d7ca97d631a0b697e` | Q4_K_M | `qwen2-bpe:3ab1be885e8d` |

**Ortak üretim ayarları:**

- temperature 0, seed 42;
- `num_ctx` 8192, en fazla 2048 çıktı token'ı;
- zaman aşımı 600 s;
- JSON yanıt biçimi.

Kurulu digest'ler, çalıştırmadan önce yapılandırılan digest'lerle eşleşti
(`freeze/freeze_manifest.json`). Hiçbir model indirilmedi ve güncellenmedi.

## 2.2 Kollar ve bileşen sürümleri

| Bileşen | A | B | C |
|---|---|---|---|
| Sınıflandırıcı | v1 | v1 | v1 |
| Bağlam oluşturucu | v2 | v4 (3500 token, ayar özeti `9e7ec9b4…`) | v4 (aynı) |
| Analiz istemi / doğrulaması | analysis-v1 / analysis-validation-v1 | analysis-v1 / analysis-validation-v1 | analysis-v2 / analysis-validation-v3 |
| Tam istem sınırı | yok | `prompt-budget-v1` (8192 − 2048 = 6144) | `prompt-budget-v1` (6144) |
| Yama istemi | patch-v2 | patch-v2 | patch-v2 |
| Yama uygulama | exact-v1 | exact-v1 | safe-v2 |
| İşaret kaçışı | `reversible-v2` | `reversible-v2` | `reversible-v2` |
| İstem teşhisi | `prompt-diag-v1` | `prompt-diag-v1` | `prompt-diag-v1` |
| Bellek koruması | `memory-guard-v2` | `memory-guard-v2` | `memory-guard-v2` |
| Doğrulama | `fail-closed-v1` | `fail-closed-v1` | `fail-closed-v1` |
| Yeniden deneme | `retry_no_feedback`, en fazla 3, `retry-neutral-v1` | aynı | aynı |

**Bellek koruması ayarları:**

- eşik 768 MiB;
- yeniden ölçüm 15 s aralıkla 4 kez;
- izleme her 2 s;
- test iptali 15 s süren baskıda.

## 2.3 Deney yapılandırmaları

| Deney | Yapılandırma | `config_sha256` | `schedule_sha256` | Deneme |
|---|---|---|---|---|
| Pilot A | `configs/shpa-v2-pilot-a-r3.yaml` | `0e6c02eb005c…` | `4a510cbd847a…` | 10 |
| Pilot B | `configs/shpa-v2-pilot-b-r3.yaml` | `1da36a7da491…` | `18b56d5dbd0c…` | 10 |
| Pilot C | `configs/shpa-v2-pilot-c-r3.yaml` | `13a440147c1d…` | `7d0ee96f0802…` | 10 |
| Değerlendirme A | `configs/shpa-v2-eval-a-r3.yaml` | `c9d042b050a7…` | `792dd670ef34…` | 8 |
| Değerlendirme B | `configs/shpa-v2-eval-b-r3.yaml` | `ac25c1c789fb…` | `503ef3e48c13…` | 8 |
| Değerlendirme C | `configs/shpa-v2-eval-c-r3.yaml` | `7e8706b4e5e4…` | `78520d2279ac…` | 8 |

- Tam karmalar ve dosya karmaları `freeze/freeze_manifest.json` içindedir; yapılandırmaların
  kopyaları `raw/` altındadır.
- Değerlendirme yapılandırmaları, pilot r3 yapılandırmalarıyla aynıdır. Yalnızca ad, benchmark
  ve vaka listesi farklıdır.
- Bileşenler, 936 denemelik r3 ablation planındaki kollarla aynıdır. O plan çalıştırılmadı.
