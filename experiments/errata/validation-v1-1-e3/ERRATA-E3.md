# Errata E3: `validation-v1-1` (FAZ 8B): analiz istemleri model bağlam penceresini aşmış

- **Kayıt tarihi:** 2026-11-19 (FAZ 8C-1C).
- **Arşiv:** `experiments/archive/validation-v1-1/` bayt düzeyinde dondurulmuştur ve
  değiştirilmedi.
- **Önceki errata:** `experiments/errata/validation-v1-1/` (E1, E2) değiştirilmedi. E3 ayrı bir
  dizinde tutulur; kendi `SHA256SUMS` dosyası vardır.
- **İlk raporlama:** FAZ 8C-1B (`docs/context-builder-v3.md` §9.1, "M8").

## Bulgu

- **Yöntem:** FAZ 8B'de modele gönderilen analiz istemleri, Qwen2.5 tokenizer'ıyla yeniden
  sayıldı. Sayıma Ollama sohbet şablonu ve özel tokenlar dahildir.
  - Tokenizer, yerelde kurulu `qwen2.5:3b-instruct-q4_K_M` GGUF dosyasından salt okunur
    okundu. 7B aynı birleştirme listesini kullanır.
  - Tek çağrılı kayıtlarda bu sayım Ollama'nın kaydettiği `prompt_eval_count` ile birebir
    aynıdır: analiz 44/44, patch 130/130
    (`experiments/context-eval/context-v3-eval-1/tokenizer_check.json`).
- **Model ayarı:** `num_ctx = 8192`, `num_predict` (en fazla çıktı) = 2048.

| Ölçüt | Değer |
|---|---|
| Analiz istemi (bağlamı olan bütün denemeler) | 66 |
| 8192 tokenı aşan istem | **18** |
| 6144 tokenı (8192 − 2048 çıktı payı) aşan istem | 24 |
| En uzun istem | 9533 token |

**8192'yi aşan 18 istemin vakaları (her vakada 6 deneme; 9'u 3B, 9'u 7B):**
- `boltons-research-shared-subtrees`
- `schema-json-subschema-title`
- `schema-wrong-key-custom-error`

**6144'ü aşan 24 istem:** yukarıdaki üç vakaya `schema-json-null-type` (6 deneme) eklenir.

> **Düzeltme notu:** FAZ 8C-1B raporunda ve `docs/context-builder-v3.md` §9.1'de 8192'yi aşan
> 18 istemin "dört vakada" toplandığı yazılmıştı. Bu yanlıştır.
> - 18 istem **üç** vakadadır.
> - Dört vaka, 6144 sınırını aşan 24 istem için geçerlidir.
>
> `docs/context-builder-v3.md` bu aşamada düzeltildi.

## Sonuçlarla ilişki (gözlemsel)

"Sorunlu" şu sonuçlardan biri demektir: JSON onarım turu gerekmesi (2 çağrı), çıktının kesilip
çağrının tamamlanamaması veya modelin reddi.

| İstem grubu | Sonuç | Sayı |
|---|---|---|
| > 8192 (18 istem) | JSON onarımı gerekti → sonunda başarılı | 4 |
| | JSON onarımı gerekti → model reddi (`UNSUPPORTED_BY_MODEL`) | 7 |
| | JSON onarımı gerekti → geçersiz çıktı | 3 |
| | Tamamlanan çağrı yok (çıktı kesildi) | 4 |
| | **Tek çağrıda başarılı** | **0** |
| ≤ 8192 (48 istem) | Tek çağrıda başarılı | **44** |
| | JSON onarımı gerekti → başarılı | 1 |
| | JSON onarımı gerekti → geçersiz çıktı | 3 |

**Yorum:**
- Pencereyi aşan 18 istemin 18'i de sorunlu sonuçlanmıştır. Pencereye sığan 48 istemin 44'ü tek
  çağrıda başarılıdır.
- **Bu ilişki gözlemseldir; nedensellik iddiası yoktur.** Pencereyi aşan istemler, aynı
  zamanda en büyük bağlama sahip ve FAZ 8C-0'da başka nedenlerle de zor bulunan üç vakaya
  aittir. Bu yüzden vaka zorluğu ile istem uzunluğu birbirinden ayrılamaz.
- Ollama'nın pencereyi aşan istemleri nasıl kısalttığı bu kayıtlardan doğrulanamaz.

## Etkisi

- **Arşivlenmiş sonuçlar değişmez:** başarı sayıları, E2E (0/36) ve Strict sonuçları aynı kalır.
  Yeniden hesaplama yapılmadı.
- **Sonraki deneyler:** FAZ 8C-1C'de tam istem bütçesi (`prompt-budget-v1`) eklendi.
  SHPA-v2-B ve v2-C yapılandırmalarında her istek, gönderilmeden önce gerçek token sayısıyla
  6144 sınırına göre denetlenir. Sığmayan istem modele gönderilmez.

## Dosyalar

| Dosya | İçerik |
|---|---|
| `e3_prompt_window.json` | İstem bazında token sayısı, sonuç, çağrı sayısı ve özet |
| `SHA256SUMS` | Bu dizindeki dosyaların SHA-256 değerleri |

- **Üreten betik:** `scripts/errata_e3_prompt_window.py`. Arşivi `mode=ro&immutable=1` ile
  açar; LLM çağrısı yapmaz.
- **Kullanılan girdiler:** arşiv veritabanı ve FAZ 8C-0 denetiminde SHA-256 ile listelenen
  çalışma artefaktları (`analysis_prompt.json`).
