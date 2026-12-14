# 12. Rapor entegrasyon kılavuzu

Bu kılavuz paketteki şekil, tablo ve belgelerin IEEE final raporuna nasıl yerleştirileceğini gösterir. Rapor metni bu fazda yazılmadı.

## 12.1 LaTeX kurulumu

**Uyarı:** Ortamda LaTeX yoktur. Aşağıdaki kod ve tablolar **derlenmedi** (`14_final_validation.md`).

Önerilen önsöz (IEEEtran `conference` veya `journal`):

```latex
\documentclass[conference]{IEEEtran}
\usepackage[T1]{fontenc}
\usepackage[utf8]{inputenc}   % 2018 sonrası LaTeX'te varsayılan
\usepackage{graphicx}
\graphicspath{{figures/selected/}}
```

- **Türkçe:** tablolar Türkçe karakter, `—`, `†` ve `§` içerir. Bunlar T1 + utf8 ile pdflatex'te desteklenir. XeLaTeX/LuaLaTeX de kullanılabilir.
- **babel:** `\usepackage[turkish]{babel}` kullanılırsa `=` kısaltması etkinleşir ve `width=` gibi anahtarlarla çakışabilir. Gerekirse `shorthands=:!` seçeneği kullanılmalıdır. Bu derlenerek doğrulanmadı.
- **Şekiller:** `figures/selected/*.pdf` (vektör, gömülü Arial alt kümesi). PDF kabul edilmeyen bir ortamda aynı adlı 300 DPI PNG'ler kullanılabilir.
- **Tablolar:** `\input{tables/latex/tabNN_*.tex}`. Yalnızca çekirdek komutlar kullanılır (`booktabs` gerekmez). Etiketler `tab:<ad>` biçimindedir.
- **Şekil kodları:** her şekil için hazır `figure` / `figure*` bloğu `11_figure_catalog.md` içindedir. Etiketler `fig:<ad>` biçimindedir.

## 12.2 Bölüm bazında yerleşim

| Rapor bölümü | Şekiller | Tablolar | Kaynak belge |
|---|---|---|---|
| I. Giriş | — | — | `03` §3.1; `docs/research-questions.md` |
| II. İlgili çalışmalar | — | — | Kullanıcı yazacak |
| III. Mimari ve yöntem: genel mimari | fig01 (Şekil 1) | Tablo 1 | `03` §3.2 |
| III. Onarım algoritması | fig02 (Şekil 2) | Tablo 5 | `03` §3.3 |
| III. İstem mühendisliği, bağlam | fig04 (Şekil 3) | — | `03` §3.4; `appendix/prompts/` |
| III. Pydantic DTO | — | — | `03` §3.5; `appendix/dto/` |
| III. Güvenlik, guardrail, AST | fig05 (Şekil 4) | Tablo 8 | `06`; `appendix/security_code/` |
| III. Test ortamı, deney tasarımı | — | Tablo 2, 3, 4 | `03` §3.7–3.8 |
| IV. Yeniden deneme stratejileri | fig06 (Şekil 5) | Tablo 6 | `04` §4.1; `05` |
| IV. Model karşılaştırması | fig07 (Şekil 6) | Tablo 6 | `04` §4.2 |
| IV. Sentetik ve gerçek dünya | fig08 (Şekil 7) | — | `04` §4.3–4.4 |
| IV. Performans ve kaynaklar | fig09 (Şekil 8) | Tablo 7 | `04` §4.2 |
| IV. Final r3 aşama analizi | fig11 (Şekil 9) | — | `04` §4.4 |
| IV. Test kapsamı, mutasyon, kod kalitesi | — | Tablo 9 | `07` |
| IV. SPACE | — | Tablo 10 | `08` |
| V. Tartışma: başarısızlık analizi | fig12 (Şekil 10) | — | `04` §4.5; `10` |
| V. Sınırlılıklar, geçerlilik | — | — | `10` |
| V. Etik beyan | — | — | `09` (teyit gerekir) |
| VI. Sonuç | — | — | `00` §0.2 |
| Değerlendirme uyumu (isteğe bağlı ek) | — | Tablo 11 | `02` |
| EK-A | — | — | `appendix/prompts/`, `appendix/agent_logs/` |

Şekil numaraları (Şekil 1–10) paketteki sırayı izler. Rapordaki sıra farklıysa yalnızca `\ref` etiketleri kullanılmalıdır.

## 12.3 Yazım kuralları (doğrulanmış sonuçlar için)

1. **Sayılar** `data/verified_metrics.csv` dosyasından alınmalıdır. Pay ve payda birlikte verilmelidir (ör. "58/147, %39,5").
2. **İzin verilen ifadeler** `05` §5.2'dedir. Özellikle:
   - YD − Tek farkı Holm düzeltmesinden sonra 0,05 düzeyinde anlamlı **değildir** (Holm p = 0,055).
   - Geri bildirim için fayda gösterilmedi; "zararlıdır" denmemelidir.
   - Gerçek dünya için "%0 başarı oranı" genellemesi yapılmamalıdır; Wilson üst sınırları verilmelidir.
3. **Sıfır başarıda** başarılı onarım başına maliyet "tanımsız" yazılmalıdır.
4. **Adlandırma:** Tek / YD / YD+GB stratejileri ile final r3 kolları A/B/C ayrı kavramlardır.
5. **7C-2 YD ve 7D-2 3B** aynı yapılandırmanın iki ayrı koşusudur (55/147 ve 58/147). İkisi ayrı verilmeli, birleştirilmemelidir.
6. **Post hoc** analizler (7C-2 Strict, fig08 aralıkları) açıkça işaretlenmelidir.
7. **RQ numaralandırması:** `docs/research-questions.md` ile model karşılaştırma protokolü arasında fark vardır (`01` §1.6). Raporda tek bir numaralandırma seçilmeli ve şekil/tablo atıfları buna göre güncellenmelidir. Pakette model karşılaştırması "RQ3" olarak geçer (protokol adı).
8. **Kullanılmayan teknolojiler** (OPA, GBNF, few-shot, CoT, LLM-as-a-Judge, mutasyon testi) kullanılmış gibi yazılmamalıdır. Gerekirse "gelecek çalışma" olarak anılabilir.
9. **DTO alan adı** `is_supported` olarak yazılmalıdır (`docs/architecture.md`'deki `is_fixable` eskidir).

## 12.4 EK-A: istem ve ajan günlüğü beyanı

- **İstemler:** `appendix/prompts/` (18 dosya, kaynakla bayt düzeyinde aynı; SHA256'lar `prompts_index.json` içinde). Hangi deneyin hangi istem sürümünü kullandığı `appendix/prompts/README.md` içindedir.
- **Ajan günlükleri:** `appendix/agent_logs/A1–A5` (gerçek arşiv kayıtları, anonimleştirme denetimli). Seçim gerekçeleri `appendix/agent_logs/README.md` içindedir.
- **Gizli akıl yürütme** üretilmedi. Günlüklerde yalnızca kaydedilmiş yapılandırılmış çıktılar ve gözlemlenebilir kararlar vardır.
- **Önerilen EK-A yapısı:**
  1. istem sürümleri tablosu;
  2. A1 (başarılı) ve A3 (güvenlik reddi) tam;
  3. A2, A4, A5 özet.
