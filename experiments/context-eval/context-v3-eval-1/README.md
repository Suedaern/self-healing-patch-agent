# context-v3-eval-1: context builder v2/v3 LLM'siz karşılaştırması (FAZ 8C-1B)

- **Belge:** `docs/context-builder-v3.md` (yöntem, sonuçlar, sınırlar).
- **Üreten betik:** `scripts/context_eval.py` (modül: `app/benchmark/context_eval.py`).
- **LLM çağrısı, test çalıştırması veya onarım denemesi yoktur.** Arşivler salt okunur açıldı
  (`mode=ro&immutable=1`); hiçbir arşiv dosyası değişmedi.

## İçerik

| Dosya | Açıklama |
|---|---|
| `meta.json` | Sürümler, bütçe, tekrar sayısı, tokenizer adı ve sözlük karması, benchmark karmaları |
| `cases_validation-v1.json`, `cases_v1.json` | Vaka ve sürüm bazında bütün ölçütler, seçilen parçalar, dışarıda kalan aralıklar |
| `summary_validation-v1.json`, `summary_v1.json` | Sürüm bazında toplamlar |
| `cases.csv` | Vaka × sürüm satırları (ana ölçütler) |
| `tokenizer_check.json` | Tokenizer'ın FAZ 8B arşivindeki Ollama `prompt_eval_count` değerleriyle karşılaştırması |
| `v2_reproduction.json` | Yeniden hesaplanan v2 bağlamlarının FAZ 8B'de arşivlenen bağlamlarla karşılaştırması |
| `budget-3500/` | Aynı değerlendirme, bağlam bütçesi 3500 token (duyarlılık analizi) |
| `SHA256SUMS` | Bu dizindeki bütün dosyaların SHA-256 değerleri |

## Yeniden üretim

```text
python scripts/context_eval.py --out <dizin> \
    --benchmark benchmark/validation-v1 --benchmark benchmark/v1 \
    --tokenizer-gguf <yerel Qwen2.5 GGUF dosyası> --repeats 5 [--budget-tokens 3500]
```

- Tokenizer, yerelde zaten bulunan Ollama model dosyasından (`qwen2.5:3b-instruct-q4_K_M`
  blob'u) salt okunur olarak okundu. Hiçbir şey indirilmedi; model yüklenmedi veya
  çalıştırılmadı. Dosya yolu kaydedilmez; yalnızca blob adı ve sözlük karması kaydedilir.
- Gecikme dışındaki bütün ölçütler deterministiktir. Gecikme (`latency_ms`), yalnızca
  `ContextBuilder.build` çağrısının 5 tekrarlı medyanıdır ve makineye bağlıdır.

## Uyarı: veri sızıntısı

FAZ 8B doğrulama vakaları (`benchmark/validation-v1`) FAZ 8C-0'da ayrıntılı incelendi ve v3
bu inceleme sonrasında geliştirildi. Bu nedenle bu dizindeki doğrulama kümesi sonuçları
**bağımsız doğrulama değil, geliştirme ölçümüdür**. Kurallar genel AST, traceback, import ve
sembol çözümleme mekanizmalarıdır; vaka adına özel koşul ve referans satırı içermez (bkz.
belge, bölüm 4).
