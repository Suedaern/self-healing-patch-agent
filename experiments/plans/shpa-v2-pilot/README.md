# Dondurulmuş pilot planı: SHPA-v2 A/B/C (FAZ 8C-2B)

- **Amaç:** teknik kontrol. Kolların, istem bütçesinin ve yama güvenliğinin gerçek model
  çıktısıyla, bellek ve süre ölçümüyla denenmesi.
- **Ne değildir:** bağımsız doğrulama ya da istatistiksel genelleme değildir. Sonuçlar ablation
  ile birleştirilmez.
- **Vakalar:** yalnızca `benchmark/validation-v1` geliştirme vakaları (daha önce incelendi).
  Bağımsız benchmark (`shpa-validation` 2.1.0) vakası içermez.
  - boltons-research-shared-subtrees, docstring-rest-trailing-block, parse-microsecond-precision,
    schema-json-null-type (desteklenen; proje başına bir, seed `20261123`);
  - schema-tuple-key-message (desteklenmeyen).
- **Boyut:** 3 kol × 5 vaka × 2 model (Qwen2.5 3B ve 7B) × 1 tekrar = 30 deneme. Üst sınır 30.

| Dosya | İçerik |
|---|---|
| `a/`, `b/`, `c/` `plan.json` | `run_benchmark.py --dry-run --write-plan` çıktısı: yapılandırma ve sıra karması, sistem sürümü, plan denetimi |
| `a/`, `b/`, `c/` `schedule.json` | Kol başına 10 denemelik dondurulmuş sıra (önce 3B, sonra 7B) |
| `precheck.json` | `scripts/pilot_precheck.py` çıktısı (LLM çağrısı yok) |

**Kimlikler:**

| Kol | Yapılandırma | `config_sha256` | `schedule_sha256` | Deney kimliği |
|---|---|---|---|---|
| A | `shpa-v2-pilot-a.yaml` | `5b1df892…` | `c7c44d29…` | `shpa-v2-pilot-a-1` |
| B | `shpa-v2-pilot-b.yaml` | `5fde744d…` | `3d6fcdd1…` | `shpa-v2-pilot-b-1` |
| C | `shpa-v2-pilot-c.yaml` | `d95081e5…` | `338aac80…` | `shpa-v2-pilot-c-1` |

**Ön kontrol (`precheck.json`, geçti, sorun yok):**
- kollar yalnızca bileşen alanlarında ayrılır; bileşenler dondurulmuş r2 kollarıyla aynıdır;
- yeniden genişletilen sıralar dondurulmuş sıralarla aynıdır; her kolda aynı denemeler; toplam 30;
- kurulu model özetleri yapılandırmadakilerle aynıdır; ön kontrol anında yüklü model yoktu;
- B ve C'de tam istem sınırı 6144 token; yerel GGUF'tan Qwen2 tokenizer'ı okundu;
- doğrulama `fail-closed-v1`, model yalıtımı açık;
- bellek koruması gerçek ölçümde geçti, olanaksız eşikli öz sınamada durdurdu.

**Çalıştırma (A → B → C):**

    python scripts/run_benchmark.py --config experiments/configs/shpa-v2-pilot-<kol>.yaml \
        --experiment-run-id shpa-v2-pilot-<kol>-1 --expect-schedule-sha256 <karma>

Durdurma koşulları: kritik güvenlik ihlali, yanlış `VERIFIED`, doğrulanmamış PR, kontrolsüz bellek
baskısı veya veri bütünlüğü sorunu.
