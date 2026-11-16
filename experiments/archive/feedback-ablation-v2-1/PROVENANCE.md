# Arşiv: `feedback-ablation-v2-1` (geri bildirim ablasyonu, Onay C)

`single` (en fazla 1 patch denemesi) ile `feedback` (en fazla 3 deneme, `patch-v2` geri
bildirimi) koşullarının 49 desteklenen vaka üzerinde eşleştirilmiş karşılaştırması. **Tek
tekrarlıdır**; sonuç RQ2 için pilot bulgudur ve geri bildirimin bağımsız nedensel etkisi olarak
yorumlanamaz, çünkü `feedback` koşulu ayrıca iki ek patch deneme hakkına sahiptir.

Ham dosyalar `data/benchmarks/feedback-ablation-v2-1/` çıktısından byte düzeyinde
kopyalanmıştır. `paired_cases.csv` ve `paired_analysis.json` deney bittikten sonra salt okunur
betiklerle üretilmiştir (`analysis_scripts/`, `.py.txt` olarak). Tüm dosyalar `SHA256SUMS` ile
korunur.

| Alan | Değer |
|---|---|
| `experiment_run_id` | `feedback-ablation-v2-1` |
| Yapılandırma | `config.yaml` (= `experiments/configs/feedback-ablation-v2.yaml`), `config_sha256` = `1bdc58b327455b0134837e6ae903f56f4f92060921a736df03120c0bee9b842e` |
| Benchmark | `shpa-bench` 1.0.0, `7b50d1f3cb044193403291d85b38fc0a6cc4657476576d3f864144552bbd2241`; 49 desteklenen vaka |
| Git commit | `aa46a746d0694dbbac66cf1fdcfce423f759c26f`, `git_dirty` = `False` |
| Sistem sürümü | context builder v2, classifier v1, `analysis-v1` (`0c99ba14…`), `patch-v2` (`785cf041…`) |
| Model | `qwen2.5:3b-instruct-q4_K_M`, digest `357c53fb659c5076de1d65ccb0b397446227b71a42be9d1603d46168015c9e4b` |
| Model ayarları | temperature 0.0, seed 42, num_ctx 8192, max_output_tokens 2048, timeout 600 s |
| Ollama | 0.40.15, `http://localhost:11434` |
| Docker | 29.9.2, `self-healing-test-runner:py3.13`, `sha256:6473efb1a24c0babb89a3adb79168716e858fddad2cc998a39567104de976b45`; ağ kapalı, 1 GB / 1 CPU |
| Donanım | Intel 8 çekirdek, 16 GB RAM, NVIDIA GeForce GTX 1650 4 GB |
| Zaman (UTC) | 2026-11-16 09:32:10 → 10:33:52 (3 701,9 s); ısınma 09:32:16 (6,2 s, yükleme 3,7 s) |
| Sıra | Bloklu: önce 49 `single` (09:32:22–09:56:28), sonra 49 `feedback` (09:56:28–10:33:52) |
| Kesinti / resume | Yok; 98/98 `COMPLETED` |
| PR / GitHub | PR yayınlama kapalı; `pull_request_operations` tablosu boş |

## Sonuç özeti

| | `single` | `feedback` |
|---|---|---|
| E2E RSR | 14/49 = 0,286 | 17/49 = 0,347 |
| Strict RSR | 14/47 = 0,298 | 17/45 = 0,378 |
| İlk denemede başarı (49 vaka üzerinden) | 14/49 | 15/49 |
| Patch Application Rate | 25/47 = 0,532 | 34/104 = 0,327 |
| Toplam süre | 1 445,7 s | 2 244,6 s |

- Eşleştirilmiş: ikisinde de başarılı 14, yalnız `single` 0, yalnız `feedback` 3 (`ast-06`,
  `att-01`, `att-07`), ikisinde de başarısız 32. Fark +6,12 yp, vaka bootstrap %95 GA
  [0,00; 14,29] yp, kesin McNemar p = 0,25.
- `ast-06`'nın `feedback` başarısı 1. denemede gelmiştir (ilk patch koşullar arasında farklı);
  ek deneme hakkıyla gelen başarılar yalnızca `att-01` ve `att-07`'dir (2. deneme).
- Aynı girdiye rağmen 5 vakada analiz çıktısı, 3 vakada ilk patch çıktısı koşullar arasında
  farklıdır (temperature 0 / seed 42 belirlenimciliği garanti etmez).

## Bilinen ölçüm boşlukları ve notlar

- Reddedilen patch'lerin ham önerisi ve geri bildirim metni saklanmıyor (yalnızca kod ve
  `feedback_chars`).
- Test konteynerinin CPU/RAM tepe değerleri tüm denemelerde `null`; LLM süreci CPU'su ölçülmüyor.
- İstemci LLM süresi Ollama `total_duration`'dan çağrı başına ≈ 2,04 s fazladır. Tanı
  (`analysis_scripts/latency_probe.py.txt`): `localhost` önce `::1`'e çözülüyor; yeni bağlantı
  `localhost` ile ≈ 2,02–2,08 s, `127.0.0.1` ile ≈ 10 ms. Fark sonuçları etkilemez.
- 49 vakanın dördü (`ast-04`, `ast-06`, `ast-07`, `dep-06`) context builder v2 tasarımında
  incelenmiştir (post-hoc); 7'si smoke testinde de koşulmuştur.
