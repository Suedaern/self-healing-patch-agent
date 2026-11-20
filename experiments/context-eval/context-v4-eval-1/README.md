# context-v4-eval-1: context builder v3 / v4 LLM'siz karşılaştırması (FAZ 8C-2D-1)

- **Belge:** `docs/faz8c2d1-system-fixes.md` §5.
- **Üreten betikler:** `scripts/context_eval.py` (modül `app/benchmark/context_eval.py`) ve
  `prompt_fit.py.txt`.
- **LLM çağrısı, test çalıştırması veya onarım denemesi yoktur.** Tokenizer yerel Ollama GGUF
  blob'undan salt okunur okundu; model yüklenmedi, hiçbir şey indirilmedi.
- **Referans düzeltmeler** yalnızca değerlendirmede (kapsam ölçümü) okundu; bağlam oluşturucunun
  girdisi değildir.

| Dosya | İçerik |
|---|---|
| `meta.json` | Sürümler (v3, v4), bütçe 3500, tekrar 3, tokenizer adı ve sözlük karması, benchmark karmaları |
| `cases_validation-v1.json`, `cases_v1.json` | Vaka × sürüm bütün ölçütler, parçalar, dışarıda kalan aralıklar |
| `summary_validation-v1.json`, `summary_v1.json` | Sürüm bazında toplamlar |
| `cases.csv` | Vaka × sürüm ana ölçütler |
| `tokenizer_check.json`, `v2_reproduction.json` | `context_eval.py`'nin standart denetimleri |
| `prompt_fit.json`, `prompt_fit.py.txt` | prompt-budget-v1 sığdırmasından sonra tam analiz istemi (B: analysis-v1, C: analysis-v2), sınır 6144 |

**Sonuç (FAZ 8B geliştirme vakaları, `benchmark/validation-v1`, bütçe 3500):**

| Ölçüt | v3 | v4 |
|---|---|---|
| Referans satır kapsamı (analiz, ortalama) | 0,773 | 0,788 |
| Kapsanan referans satırı | 30/36 | 31/36 |
| Tüm referans satırları kapsanan vaka (yama görünümü) | 8 | 9 |
| Yama görünümü satır kapsamı | 0,803 | 0,818 |
| Bağlam token (kesin, en yüksek) | 2638 | 2667 |
| Sığdırma sonrası tam istem, en yüksek (B / C) | 6068 / 5915 | 6068 / 5915 |
| 6144'ü aşan istem | 0 | 0 |

- **Değişen tek vaka:** `boltons-research-shared-subtrees`. v4, `remap` gövdesini kısaltılmış
  görünümle gösteriyor; önbellek kontrolü (satır 1198) artık modelde.
- **parse-microsecond-precision değişmedi:** `date_convert` (satır 222) v3'te bütçe dolduğu için
  düşürülüyor; v4'ün kısaltılmış görünümü de kalan bütçeye sığmıyor.
- **`benchmark/v1`:** 49 vakada fark yok.

## Yeniden üretim

```text
python scripts/context_eval.py --out <dizin> --benchmark benchmark/validation-v1 \
    --benchmark benchmark/v1 --versions v3 v4 --tokenizer-gguf <yerel Qwen2.5 GGUF> \
    --repeats 3 --budget-tokens 3500
python prompt_fit.py <dizin>/prompt_fit.json     # prompt_fit.py.txt'den kopyalanır
```

Gecikme (`latency_ms`) dışındaki bütün değerler deterministiktir.
