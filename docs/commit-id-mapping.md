# Commit kimliği eşleme tablosu

Depo herkese açık yayımlanmadan önce (2026-12-26) commit geçmişi yalnızca commit mesajları düzenlenerek yeniden yazıldı. Dosya içerikleri, yazar bilgileri ve tarihler değişmedi; her commit çiftinin dosya ağacı (tree) aynıdır. Bu nedenle commit kimlikleri değişti.

Raporlarda, manifestlerde ve kanıt paketinde geçen eski kimlikler (ör. `316000b`, `8dd8499`, `a806ac3`) bu tabloya göre yeni kimliklere karşılık gelir.

| Eski kimlik | Yeni kimlik | Commit konusu |
|---|---|---|
| `84d2bbf` | `361908b` | docs: add architecture, data flow and risk analysis |
| `9ab900a` | `451e346` | feat: add backend foundation with run lifecycle and health probes |
| `44b0301` | `740a5fe` | feat(github): add webhook receiver, REST client and safe log ingestion |
| `6c96b5e` | `853984a` | feat(analysis): add error classification, repository context and LLM analysis |
| `e4ab800` | `e5167c3` | feat(patch): add safe patch generation, validation and isolated git application |
| `9b3a2ed` | `1f44225` | feat(testing): add Docker test runner and iterative repair loop |
| `2405dc2` | `f73901b` | feat(github): add pull request stage, retry/cancel API and end-to-end workflow |
| `33e03eb` | `08076f4` | feat(benchmark): add reproducible benchmark dataset and evaluation infrastructure |
| `be79fa8` | `bca2a98` | feat(context): add selectable context builder v2 and FAZ 7B measurement infrastructure |
| `19b9876` | `0f0bcbd` | docs(benchmark): record oracle v1/v2 results, statistics plan and validation-set method |
| `aa46a74` | `5bf5b2e` | docs(benchmark): archive real-LLM smoke test smoke-llm-1 (infrastructure check) |
| `fa009e0` | `970bf1f` | docs(benchmark): archive feedback ablation feedback-ablation-v2-1 (single vs feedback) |
| `f93fc65` | `740aca9` | fix(archive): track checksummed experiment databases of smoke and ablation archives |
| `200ef8c` | `f570e75` | feat(benchmark): add three-strategy repeated experiment infrastructure (FAZ 7C-0) |
| `a376f0e` | `55b5bff` | docs(benchmark): document three-strategy design, connection probe and validation plan |
| `b2db97d` | `56d6ee3` | docs(benchmark): archive strategy pilot strategy-pilot-v1-1 (3 strategies x 14 cases) |
| `e5a55f2` | `782af89` | chore(diagnostics): pre-register prompt-cache diagnostic plan (21 calls) |
| `6e78af2` | `6182a86` | chore(diagnostics): pre-register post-hoc pilot-replay follow-up (3 calls) |
| `c2e0d6a` | `1e20097` | feat(benchmark): interleaved order, call-sequence covariates and resume fix (FAZ 7C-1.5) |
| `75f28d9` | `da5dba8` | docs(benchmark): freeze strategy-ablation-v1 plan before the main experiment |
| `8f1e98a` | `05bd847` | feat(experiments): archive strategy-ablation-v1-1 main experiment (FAZ 7C-2) |
| `7d1aae6` | `0ad0650` | docs(experiments): FAZ 7C-2 errata and frozen 7B feasibility pilot plan |
| `b63b360` | `397089a` | feat(experiments): 7B feasibility pilot and model comparison protocol (FAZ 7D-0) |
| `855a25f` | `9657f19` | feat(benchmark): model-blocks-v1 order, model isolation, HTTP request log, memory guard (FAZ 7D-1) |
| `b0b8c4b` | `29d04fd` | docs(experiments): freeze model-comparison-v1 plan, archive validation and precheck (FAZ 7D-1) |
| `802502f` | `dae4a31` | feat(experiments): archive 3B vs 7B model comparison (FAZ 7D-2) |
| `2429a2a` | `798355e` | fix(experiments): track checksummed run logs in frozen archives |
| `6b98416` | `d374469` | docs(validation): pre-register independent validation set selection rule (FAZ 8A) |
| `babcbc3` | `515ab45` | docs(validation): record protocol amendments A1 and A2 before further scanning |
| `2731ebf` | `37fa6b2` | docs(validation): amendment A1b (license file also in repo/ when it meets X4) |
| `f12fdfa` | `fd49f55` | fix(benchmark): scale near-duplicate check and match parametrized targets |
| `8f7c7a9` | `823d5b4` | feat(validation): freeze independent validation set and FAZ 8B plan (FAZ 8A) |
| `0403ea1` | `23f0a0a` | feat(validation): archive FAZ 8B validation-v1-1 run (72/72) |
| `60337ba` | `4476f84` | docs(validation): errata E1 for validation-v1-1 (Docker shut down by user) |
| `057a52b` | `62d934b` | docs(rca): FAZ 8C-0 root-cause analysis of validation-v1-1 and improvement design |
| `8453ded` | `637bf09` | fix(security): fail-closed verification policy fail-closed-v1 (FAZ 8C-1A) |
| `63fb733` | `bf3083c` | feat(context): context builder v3 with LLM-free v2/v3 evaluation (FAZ 8C-1B) |
| `7113650` | `1f9df75` | feat(reliability): prompt budget, analysis-v2 validation, safe-v2 apply, errata E3 (FAZ 8C-1C) |
| `604748e` | `b30961e` | docs(validation): pre-register selection protocol for shpa-validation-v2 (FAZ 8C-2A) |
| `f3045ad` | `0ad9a1f` | feat(benchmark): FAZ 8C-2A independent benchmark v2 and frozen A/B/C ablation plan |
| `f14aa06` | `16b2a18` | docs(validation): pre-register shpa-validation 2.1.0 extension rules (FAZ 8C-2B) |
| `85e628e` | `34dc09f` | docs(validation): record F1/F3 outcome and pre-register new candidate projects (FAZ 8C-2B) |
| `21b7dce` | `4775b77` | feat(benchmark): FAZ 8C-2B shpa-validation 2.1.0, r2 ablation plan and pilot pre-check |
| `96d43b3` | `0fae224` | feat(experiments): FAZ 8C-2B SHPA-v2 A/B/C technical pilot (30 trials, development cases) |
| `458b314` | `a956d5c` | docs(audit): FAZ 8C-2C pilot root-cause analysis and memory-guard audit |
| `316000b` | `27f4d84` | feat(reliability): FAZ 8C-2D-1 system fixes as versioned components, offline validation |
| `8dd8499` | `18ea58d` | docs(experiments): pre-register final pilot r3 and independent evaluation subset |
| `f677511` | `88fdf64` | docs(experiments): freeze manifest of the final experiments (source 8dd8499, LLM-free pre-check passed) |
| `3f6e760` | `714c6b4` | docs(experiments): stop-condition check for the final experiments |
| `a806ac3` | `c6e5b27` | docs(experiments): final r3 pilot and independent evaluation results |
| `4927b70` | `deb434d` | docs(academic): FAZ 9 final academic evidence package |
| `907b16c` | `d5506c2` | docs(academic): track FAZ 9 package data ignored by the root data/ rule |
| `7cfe1c1` | `51c36bd` | docs(academic): normalise FAZ 9 static check log to LF and refresh manifests |
| `7cd3c1d` | `1d2b37c` | docs(figures): add final IEEE report figure set with catalog |
