# GitHub kurulumu, Pull Request yaşam döngüsü ve run yönetimi

Bu belge sistemi gerçek bir GitHub deposuna bağlamak için gereken adımları anlatır. Varsayılan
yapılandırma GitHub'a **hiçbir şey yazmaz** (`PR_ENABLED=false`). Sistem hiçbir koşulda merge
yapmaz, PR kapatmaz, dal silmez veya force-push yapmaz; bu yetenekler kod tabanında yoktur.

## 1. Kimlik doğrulama

### Seçenek A — GitHub App (önerilen)

Kısa ömürlü (1 saat), tek depoya ve en düşük izinlere daraltılmış kurulum token'ları kullanılır.

1. **Settings → Developer settings → GitHub Apps → New GitHub App**
   - *Webhook*: kapalı bırakılabilir (depo webhook'u ayrıca tanımlanır, bkz. §2) veya App
     webhook'u kullanılacaksa URL ve secret §2'deki gibi girilir.
   - *Repository permissions*:

     | İzin | Seviye | Neden |
     |---|---|---|
     | Metadata | Read | Zorunlu |
     | Actions | Read | Workflow run, job ve log okuma |
     | Contents | Read and write | Kaynak okuma, `self-healing/*` dalına push |
     | Pull requests | Read and write | Draft PR açma ve mevcut PR'ı sorgulama |

     Başka izin vermeyin (Administration, Workflows, Secrets, Checks **gerekmez**).
   - *Where can this GitHub App be installed?* → **Only on this account**.
2. App'i **yalnızca hedef depoya** kurun (*Only select repositories*). Kurulum URL'sindeki
   sayı `GITHUB_APP_INSTALLATION_ID` değeridir.
3. *Generate a private key* ile `.pem` dosyasını indirin; dosyayı depo dışında, yalnızca servis
   kullanıcısının okuyabileceği bir yerde (veya secret store'da) tutun.
4. Ortam değişkenleri:

   ```bash
   GITHUB_AUTH_MODE=app
   GITHUB_APP_ID=123456
   GITHUB_APP_INSTALLATION_ID=7890123
   GITHUB_APP_PRIVATE_KEY_PATH=/run/secrets/self-healing-app.pem
   GITHUB_REPOSITORY=owner/name
   ```

   Servis her token isteğinde `repositories=[name]` ve yukarıdaki izinleri açıkça ister; App'e
   fazladan izin verilmiş olsa bile token bunlarla sınırlı kalır. Kurulum için `pip install
   -e ".[github-app]"` (PyJWT + cryptography) gerekir.

### Seçenek B — Fine-grained personal access token

*Settings → Developer settings → Personal access tokens → Fine-grained tokens*: **Only select
repositories → hedef depo**, izinler yukarıdaki tabloyla aynı, mümkün olan en kısa süre.
`GITHUB_AUTH_MODE=token`, `GITHUB_TOKEN=<token>`.

### Token güvenliği

- Token'lar yalnızca ortam/secret mekanizmasından okunur, `SecretStr` ile tutulur ve log
  maskeleyicisine kaydedilir (App token'ları alındığı anda).
- Git işlemlerinde token URL'ye, argümanlara, `.git/config`'e veya commit metadata'sına
  yazılmaz; yalnızca GitHub host'una giden isteklerde `http.<host>.extraHeader` olarak ortam
  değişkeniyle iletilir. Commit yazarı `GIT_AUTHOR_NAME/EMAIL` (token içermez).
- Docker test konteynerlerine hiçbir kimlik bilgisi aktarılmaz (açık ortam listesi, FAZ 5).

## 2. Webhook

**Settings → Webhooks → Add webhook**: Payload URL `https://<sunucu>/webhooks/github`,
Content type `application/json`, güçlü bir *Secret* (= `GITHUB_WEBHOOK_SECRET`), yalnızca
**Workflow runs** olayı. `GITHUB_REPOSITORY` ve isteğe bağlı `GITHUB_ALLOWED_WORKFLOWS`
allowlist'tir; diğer depolar/workflow'lar yok sayılır. `self-healing/*` dallarındaki
başarısızlıklar döngü koruması nedeniyle işlenmez.

## 3. Hedef depoda önerilen korumalar

- Varsayılan dal için **branch protection / ruleset**: PR zorunlu, en az bir onay, CI zorunlu,
  force-push ve silme yasak. Sistem zaten varsayılan dala yazmaz; bu ikinci bir savunma hattıdır.
- İsteğe bağlı: `self-healing/*` dalları için "yalnızca oluşturma" kuralı.

## 4. Pull Request yaşam döngüsü

```text
VERIFIED ──(PR_ENABLED)──► PR aşaması (idempotent, lease korumalı)
  1. önkoşullar: VERIFIED, doğrulanmış commit = testleri geçen commit, dal = self-healing/<run-id>,
     depo = GITHUB_REPOSITORY, başarısız commit varsayılan dalda (compare: behind/identical)
  2. uzak dal yoksa: git push <tam-sha>:refs/heads/self-healing/<run-id>  (force yok)
     varsa: aynı commit → benimsenir; farklı commit → FAILED (remote_branch_conflict), dokunulmaz
  3. mevcut PR aranır → yoksa draft PR açılır (PR_DRAFT); yanıt kaybolursa önce yine aranır
  4. VERIFIED → PR_CREATED
```

| Operasyon durumu | Anlamı | Run durumu |
|---|---|---|
| `PENDING` | GitHub'da henüz onaylanmış bir şey yok | `VERIFIED` |
| `BRANCH_PUSHED` | uzak dal doğrulanmış commit'te | `VERIFIED` |
| `NEEDS_RECONCILIATION` | geçici hata / sonuç bilinmiyor (zaman aşımı, 5xx, 429) | `VERIFIED` |
| `PR_CREATED` | PR oluşturuldu veya mevcut PR benimsendi | `PR_CREATED` |
| `FAILED` | kalıcı hata (401/403/404, çakışma, politika reddi) | `FAILED (pr_failed: …)` |
| `CANCELLED` | PR onaylanmadan run iptal edildi | `CANCELLED` |

- `NEEDS_RECONCILIATION` durumundaki run'lar uygulama açılışında otomatik olarak yeniden
  kuyruğa alınır; elle tetiklemek için `POST /runs/{id}/pull-request`.
- PR başarısızlığı **onarım başarısını değiştirmez**: `repair_outcomes` `VERIFIED` kalır.
- PR açıklaması otomatik ve yapılandırılmıştır (CI hatası, kategori, kök neden, dosyalar, commit
  SHA'ları, test ve baseline sonuçları, deneme sayısı, model/prompt sürümleri, sınırlamalar,
  insan incelemesi uyarısı). Model ve log kaynaklı her metin güvenilmez kabul edilir ve kod
  bloğu içinde aynen gösterilir (mention, link, HTML, görsel çalışmaz); secret'lar maskelenir.
- Draft desteklenmiyorsa `PR_DRAFT_FALLBACK=ready` normal PR açar, `fail` açmaz.

## 5. Run yönetimi API'si (`X-API-Key: $ADMIN_API_KEY`)

```bash
# durum, retry zinciri ve PR operasyonu
curl -H "X-API-Key: $KEY" https://<sunucu>/runs/<run-id>

# yeniden dene: yeni run (retry_of/retry_root/retry_number), eski kayıtlar değişmez
curl -X POST -H "X-API-Key: $KEY" https://<sunucu>/runs/<run-id>/retry      # 201 yeni / 200 zaten var

# iptal (idempotent): çalışan Docker konteyneri durdurulur, aşamalar sonraki kontrol noktasında durur
curl -X POST -H "X-API-Key: $KEY" https://<sunucu>/runs/<run-id>/cancel

# VERIFIED bir run için PR aşamasını (yeniden) kuyruğa al
curl -X POST -H "X-API-Key: $KEY" https://<sunucu>/runs/<run-id>/pull-request
```

- **Retry ≠ onarım denemesi.** Bir run içinde en fazla `MAX_REPAIR_ATTEMPTS` (3) LLM denemesi
  yapılır; API retry'ı yeni bir run başlatır ve kendi deneme bütçesine sahiptir.
- Yalnızca `FAILED` ve `UNSUPPORTED` run'lar yeniden denenebilir; her run bir kez (zincir
  doğrusaldır, devam etmek için zincirin son run'ı yeniden denenir); zincir başına en fazla
  `MAX_RUN_RETRIES`. Aynı isteğin tekrarı veya eşzamanlı gönderimi aynı yeni run'ı döndürür.
- Yeni run'ın depo/workflow/commit'i kaydedilir ve `VALIDATING` aşamasında GitHub'dan yeniden
  doğrulanır (hâlâ başarısız, aynı commit, yeniden çalıştırılmamış).
- İptal edilebilir durumlar: tüm terminal olmayan durumlar (`VERIFIED` dahil). `PR_CREATED`,
  `FAILED`, `UNSUPPORTED` iptal edilemez (409). İptal GitHub'daki dalı/PR'ı **asla** kapatmaz
  veya silmez; PR oluşturulurken iptal gelirse PR açık kalır ve `run_cancelled=true` kaydedilir.

## 6. İlk gerçek bağlantı için kontrol listesi

1. Test amaçlı, önemsiz bir depo kullanın; varsayılan dalda branch protection açın.
2. App'i (veya PAT'i) yalnızca bu depoya, yukarıdaki dört izinle oluşturun.
3. `.env`: `GITHUB_REPOSITORY`, kimlik bilgileri, `GITHUB_WEBHOOK_SECRET`, `ADMIN_API_KEY`,
   `PR_ENABLED=false` ile başlayın; `docker build -f docker/test-runner.Dockerfile -t
   self-healing-test-runner:py3.13 .`
4. Webhook'u ekleyin, kasıtlı olarak bozulmuş bir commit push edin, run'ın `VERIFIED`'a
   ulaştığını `GET /runs/{id}` ile görün (GitHub'a yazma yok).
5. Ancak bundan sonra `PR_ENABLED=true` yapıp `POST /runs/{id}/pull-request` ile tek bir draft PR
   açın; PR'ı inceleyin ve elle kapatın/merge edin.
