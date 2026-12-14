# EK-A.1 İstemler (birebir kopya)

Bu klasördeki dosyalar `app/agents/prompts/` ve `app/agents/retry_notices/` altındaki
dosyaların bayt düzeyinde kopyasıdır (SHA-256 aşağıda). Şablonlar `string.Template`
(`$ad`) yer tutucuları kullanır; değerler düz metin olarak yerleştirilir.

Kullanılmayan teknikler: few-shot örnek, chain-of-thought / tree-of-thought talimatı ve
GBNF grameri **yoktur**. Yapılandırılmış çıktı, Ollama `format` alanına verilen JSON şeması
ve Pydantic doğrulaması ile sağlanır (`app/llm/ollama_provider.py`, `app/agents/structured.py`).

Üretim ayarları: temperature 0, seed 42 (7C-2/7D-2/8B'de tekrar başına türetilen seed),
`num_ctx` 8192, en fazla 2048 çıktı token'ı.

| Sürüm | Dosya | Rol | Bayt | SHA-256 |
|---|---|---|---|---|
| analysis-v1 | `repair.md` | JSON onarım turu (geçersiz çıktıdan sonra) | 206 | `5c0718b8f1f2fefe…` |
| analysis-v1 | `system.md` | Sistem mesajı (JSON şeması ile birlikte gönderilir) | 3008 | `b7f4aa901c2ae647…` |
| analysis-v1 | `user.md` | Kullanıcı mesajı şablonu ($ yer tutucuları) | 537 | `6a95de47a7ad6430…` |
| analysis-v2 | `repair.md` | JSON onarım turu (geçersiz çıktıdan sonra) | 206 | `5c0718b8f1f2fefe…` |
| analysis-v2 | `system.md` | Sistem mesajı (JSON şeması ile birlikte gönderilir) | 4094 | `26b9170600c4ae58…` |
| analysis-v2 | `user.md` | Kullanıcı mesajı şablonu ($ yer tutucuları) | 537 | `6a95de47a7ad6430…` |
| patch-v1 | `format_block_replacement.md` | Blok değiştirme biçimi talimatı (deneylerde kullanılan biçim) | 547 | `e125c12e919fbf2e…` |
| patch-v1 | `format_unified_diff.md` | Unified diff biçimi talimatı (deneylerde kullanılmadı) | 750 | `a50d30d4f6abf370…` |
| patch-v1 | `repair.md` | JSON onarım turu (geçersiz çıktıdan sonra) | 206 | `5c0718b8f1f2fefe…` |
| patch-v1 | `system.md` | Sistem mesajı (JSON şeması ile birlikte gönderilir) | 1980 | `d16e2ac71da50086…` |
| patch-v1 | `user.md` | Kullanıcı mesajı şablonu ($ yer tutucuları) | 469 | `a170b27da7402c8a…` |
| patch-v2 | `feedback.md` | Önceki denemelerin yapılandırılmış geri bildirimi (YD+GB) | 832 | `3c58221475559fe3…` |
| patch-v2 | `format_block_replacement.md` | Blok değiştirme biçimi talimatı (deneylerde kullanılan biçim) | 547 | `e125c12e919fbf2e…` |
| patch-v2 | `format_unified_diff.md` | Unified diff biçimi talimatı (deneylerde kullanılmadı) | 750 | `a50d30d4f6abf370…` |
| patch-v2 | `repair.md` | JSON onarım turu (geçersiz çıktıdan sonra) | 206 | `5c0718b8f1f2fefe…` |
| patch-v2 | `system.md` | Sistem mesajı (JSON şeması ile birlikte gönderilir) | 1980 | `d16e2ac71da50086…` |
| patch-v2 | `user.md` | Kullanıcı mesajı şablonu ($ yer tutucuları) | 486 | `29dba85b674209dc…` |
| retry_notices | `retry-neutral-v1.md` | Nötr yeniden deneme bildirimi (YD); önceki denemenin içeriğini vermez | 635 | `a767fe3c857e872f…` |

## Sürümlerin kullanımı

- `analysis-v1`: Analiz ajanı istemi (7C-2, 7D-2, 8B; final r3 kol A ve B).
- `analysis-v2`: Analiz ajanı istemi v2 (final r3 kol C).
- `patch-v1`: Yama ajanı istemi v1 (erken fazlar; 7C-2/7D-2 öncesi).
- `patch-v2`: Yama ajanı istemi v2 (7C-2, 7D-2, 8B, final r3); feedback.md yalnızca YD+GB'de.
- `retry-neutral-v1`: YD stratejisinde 2. ve 3. denemeye eklenen sabit bildirim.

Tam SHA-256 değerleri `prompts_index.json` dosyasındadır.
