# Arşiv: `prompt-cache-v1-1` (prompt önbelleği ve çağrı sırası tanısı, FAZ 7C-1.5)

Bu arşiv, pilotta (`strategy-pilot-v1-1`) görülen "ABB" çıktı deseninin nedenini incelemek için
yapılan tanı deneyinin kaydıdır.

- **Kapsam:** gerçek modelle **24 üretim çağrısı** (bütçe 24). Patch uygulanmadı, Docker testi
  çalıştırılmadı.
- **Prompt'lar:** analiz prompt'ları, pilotun artefaktlarından kopyalandı.
  - Girdi hash'leri pilotta kaydedilenlerle birebir aynıdır.
  - Referans çözüm metni içermezler (`fix/` dizinine özgü satırların hiçbiri prompt'ta yoktur).

| Alan | Değer |
|---|---|
| Model | `qwen2.5:3b-instruct-q4_K_M`, digest `357c53fb659c5076de1d65ccb0b397446227b71a42be9d1603d46168015c9e4b` |
| Üretim parametreleri | temperature 0, seed 42, num_ctx 8192, max_output_tokens 2048, JSON şeması (analysis) |
| Ollama | 0.40.15, `http://127.0.0.1:11434`, `llm_connection` istek başına yeni bağlantı |
| Soğuk sıfırlama | `POST /api/generate {"model": ..., "keep_alive": 0}` ve `/api/ps` boşalana kadar bekleme (önbellek temizleme API'si yok) |
| Çalıştırma 1 | `plan.json` (21 çağrı, önceden kayıtlı; commit `e5a55f2`), 2026-11-16 ≈ 14:08–14:12 UTC |
| Çalıştırma 2 | `plan-followup.json` (3 çağrı, **post-hoc**: çalıştırma 1'den sonra tasarlandı; commit `6e78af2`) |
| Kod | `scripts/diagnose_prompt_cache.py` (24 çağrı tavanı), `scripts/summarize_prompt_cache.py` |

## Bulgular (korelasyon; mekanizma kanıtlanmadı)

1. **Durum aynıysa çıktı aynı.** Aynı girdi ve aynı çağrı geçmişi her seferinde aynı çıktıyı
   verdi:
   - soğuk P 3/3;
   - önbellekli veya kısmi önbellekli P 6/6;
   - Q 5/5;
   - F 3/3 ve 2/2.

   24 çağrıda rastgele dalgalanma gözlenmedi.
2. **Çağrı geçmişi değişince çıktı değişiyor.** Aynı girdinin çıktısı modelin durumuna ve
   çağrı geçmişine göre farklılaştı. Aynı girdili 85 çiftin 53'ünde (%62) çıktı farklıdır.
   P için dört farklı çıktı gözlendi:

   | P çıktısı | Durum | `prompt_eval` |
   |---|---|---|
   | `8cd25b` | yükleme sonrası ilk çağrı | 9,4 s |
   | `7cff9c` | küçük bir ısınma çağrısından sonra, önbelleksiz | 9,5 s |
   | `a1d5c1` | ortak sistem prompt'u başka bir analiz çağrısından önbellekte | ≈ 3,4 s |
   | `a1d5c1` | tam önek, `8cd25b`/`a1d5c1` hesaplamasından önbellekte | 20 ms |
   | `f92aca` | tam önek, `7cff9c` hesaplamasından önbellekte | 20 ms |

3. **Pilotun açılış dizisi bayt düzeyinde yeniden üretildi.** Çalıştırma 2, pilotun açılışını
   (boşalt, ısınma, P, P) tekrarladı ve pilottaki iki çıktıyı (`7cff9c`, `f92aca`) birebir
   üretti. Bu, pilottaki ABB deseninin çağrı geçmişinin belirlenimci bir sonucu olduğu
   hipoteziyle tutarlıdır.
4. **Mekanizma ayrıştırılamadı.** Farklı önek önbelleği yolları ve yükleme sonrası ilk çağrı,
   farklı sayısal hesaplama yollarına (toplu işlem şekli, GPU çekirdek seçimi) karşılık geliyor
   olabilir. Bu tanıyla mekanizma kesin olarak ayrıştırılamaz:
   - Ollama'nın önbellek yuvası seçimi gözlemlenemiyor;
   - önbellek temizleme API'si yok;
   - `OLLAMA_NUM_PARALLEL` değeri bilinmiyor.
5. **Önbellek durumu çıkarımı.** Durum yalnızca Ollama'nın `prompt_eval` süresinden çıkarıldı:
   < 100 ms ise tam önbellek; ≈ 3,4 s ise kısmi önbellek; ≈ 9,4 s ise önbellek yok.

## Dosyalar

- `run1/`, `run2-followup/`: çağrı başına kayıtlar (`calls.jsonl`) ve çalıştırma bilgisi
  (`run.json`).
- `plan.json`, `plan-followup.json`, `prompts/`: önceden kayıtlı planlar ve prompt'lar.
- `summary.json`: `scripts/summarize_prompt_cache.py` çıktısı.
- Tüm dosyalar `SHA256SUMS` ile korunur.
