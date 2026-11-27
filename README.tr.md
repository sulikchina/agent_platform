[English](README.md) | [Türkçe](README.tr.md) | [Русский](README.ru.md)

# agent-platform-local 0.2.0rc6 (beta)

## Hızlı başlangıç

1. `agent-platform-local-0.2.0rc6.zip` dosyasını istediğiniz yere çıkarın (İndirilenler olur).
2. Çıkan klasörde **`Install.cmd`** dosyasına çift tıklayın ve dilinizi seçin. Windows dosyayı çalıştırıp
   çalıştırmayacağınızı sorabilir: *Çalıştır*'ı seçin. Bir kez **Python 3.14** ve internet gerekir; Python yoksa nasıl
   kuracağınızı söyler.
3. Herhangi bir klasörde: Gezgin → sağ tık → **Terminalde aç**, sonra şunları yazın:

   ```text
   PowerShell> ap chat
   you> /models
   ```

   Bir sağlayıcı seçin → **Giriş yap** (sağlayıcının kendi girişi) → bir model → **Sohbet**. `you>` satırına
   yazdığınız ilk soru ilk gerçek model isteğidir; ondan önce hiçbir şey gönderilmez.

Bu rehberde `PowerShell>` terminale, `you>` sohbete, `grok>`, `antigravity>`, `qoder>` … ise bir sağlayıcının kendi
doğrudan sohbetine yazdıklarınızı gösterir. Komutlar, dosya adları ve model kimlikleri gösterildiği gibi aynen yazılır.

## Bu nedir?

`ap`, terminalinizde çalışan bir sohbettir; **kendi** yapay zekâ hesaplarınızla, her sağlayıcının resmî komut satırı
programı (CLI) üzerinden çalışır: Claude Code, Codex, OpenCode, Antigravity, Grok Build, Kimi Code, Qoder, Qwen Code,
Cursor ve MiniMax Code. Bulunduğunuz klasör hakkında soru sorabilir ya da bir **görev** başlatabilirsiniz: bir yazıcı
model projenizin bir kopyasını değiştirir, testler Docker sandbox'ında çalışır, bir inceleyici model değişikliği
denetler ve sonucu projenize siz alırsınız. Kendiliğinden hiçbir ücretli yol kullanmaz ve proje klasörünüze hiçbir şey
yazmaz. Bu bir beta: yazarı bir Windows 11 bilgisayarında denedi; ilk deneyenlerdensiniz.

## Nasıl kurarım?

| Gereken | Ne için | Nasıl |
|---|---|---|
| Windows 10 ya da 11 | her şey | yalnız Windows 11'de denendi |
| Python 3.14 | kurulum ve `ap`'nin çalışması (kurulu kalmalı) | `winget install Python.Python.3.14` ya da python.org (64-bit; "Add python.exe to PATH" işaretli) |
| İnternet, bir kez | kurulum (pip sabitlenmiş paketleri PyPI'dan indirir) | — |
| Denemek istediğiniz her sağlayıcının CLI'ı | o sağlayıcıyla konuşmak | `/models` → sağlayıcı → *Kurulum yardımı* resmî kurulum komutunu gösterir |
| Git | yalnız görevler (`/task`) | `winget install Git.Git` |
| Docker Desktop, çalışır hâlde | yalnız görevler (`/task`): testler onun sandbox'ında çalışır | docker.com, sonra başlatın |

**Yalnız sohbet:** `Install.cmd`'yi çalıştırın, bir sağlayıcının CLI'ını kurun, bitti. **Görevler de:** ayrıca Git ve
Docker Desktop, en az bir commit'i olan bir git deposu olan proje klasörü, yazıcı ve inceleyici olarak Claude Code ya
da OpenCode (diğer sağlayıcılar yalnız sohbet eder).

`Install.cmd` sürümü `%LOCALAPPDATA%\agent-platform-local\app\0.2.0rc6` klasörüne kopyalar, orada kendi Python
ortamını kurar, sabitlenmiş paketleri ve zipteki local-ai-accounts 0.4.10'u yükler, kurulumun kendi denetimini
çalıştırır ve `ap` komutunu yazar (`%LOCALAPPDATA%\agent-platform-local\bin` içinde bir başlatıcı; bu klasör kullanıcı
PATH'inize eklenir). Yönetici yetkisi, sağlayıcı hesabı ya da model çağrısı yok. Sonrasında zipten çıkan klasöre
gerek kalmaz. Adım adım kurulum, güncelleme ve kaldırma: [INSTALL.tr.md](INSTALL.tr.md).

## İlk yanıtı nasıl alırım?

Boş bir klasörden, örnek olarak Claude Code ile (aşağıdaki tablodaki her sağlayıcı aynı yoldan gider):

```text
PowerShell> mkdir "$HOME\ap-deneme"; cd "$HOME\ap-deneme"
PowerShell> ap chat
you> /models
```

1. **Claude Code**'u seçin. Henüz kurulu değil mi? Satırı bunu söyler: Enter'a basın → *Kurulum yardımı* →
   *Kurulum komutunu kopyala*; ikinci bir terminalde çalıştırın (`PowerShell> irm https://claude.ai/install.ps1 | iex`),
   sonra *Yeniden denetle*.
2. **Giriş yap**'ı seçin: Claude Code'un kendi girişi başlar ve tarayıcınızı açar (adres kopyalamak için ekranda da
   kalır). Claude hesabınızla giriş yapın; sohbet yeniden denetler ve o hesabın modellerini gösterir.
3. Claude Code ve OpenCode Zen için hesap başına bir kez ücretli kullanım beyanı: `you> /statement` iki komutu
   gösterir; sağlayıcının sitesinde belirttiği ayarı denetleyin (Claude: Settings → Usage, ek kullanım kapalı), sonra
   ikinci komutu PowerShell'de çalıştırın. Beyan olmadan o hesapta hiçbir şey sorulmaz.
4. Bir model seçin (örneğin `opus`), sonra **Sohbet**, sonra model düzey listeliyorsa bir effort (*Varsayılan* her
   zaman olur).
5. Sorun:

   ```text
   you> Bu klasörde ne var?
   ```

   **İlk gerçek model isteği bu satırla gönderilir.** Yanıtın altında: yanıtlayan model, tokenlar ve süre.

Doğrudan sohbet sağlayıcıları (Antigravity, Grok Build, Kimi, Qoder, Qwen, Cursor, MiniMax) aynı yoldan seçilir.
Antigravity dışındakilerin hepsinde sohbet, oturum başına bir kez ve ilk mesajdan önce, o hesapta ek kredi
harcanabilip harcanamayacağını sorar (yalnız *evet* devam ettirir; önce sağlayıcının kendi kullanım sayfasına bakın).
Sonra istem sağlayıcının kendisininkine döner (`grok>` …).

## Sohbet, yazıcı ve inceleyici ne yapar?

Tek örnek; commit'i olan bir git deposu olan bir projede (Git ve Docker Desktop kurulu ve çalışır hâlde):

```text
PowerShell> cd C:\work\calc-example
PowerShell> ap chat
you> /models            → Claude Code → sonnet → Yazıcı;  sonra /models → OpenCode → ücretsiz bir model → İnceleyici
you> add() ne yapıyor?
   (bir yanıt; hiçbir şey değişmez)
you> /task add() toplamı döndürsün; testler geçmeli.
  · görev t20261127-1530-ab12: son commit'inizin bir kopyası hazırlanıyor
  · değişiklik yazılıyor (claude:sonnet)…
  · testler çalıştırılıyor…
  · testler geçti
  · inceleniyor (opencode:opencode/…)…
  · inceleme: onaylandı
→ tamamlandı. "result" değişikliği ve onu nasıl alacağınızı, "usage" neler harcandığını gösterir.
you> /result
```

- **Sohbet** soruları yanıtlar, hiçbir şeyi değiştirmez.
- **Yazıcı** değişikliği son commit'inizin bir kopyasında yapar (klasörünüzde asla), platformun kendi araçlarıyla;
  onayınızı gerektiren bir adım görevi durdurur: `you> /approve` (isterseniz `/approve yalnız calc.py`) ya da
  `you> /reject neden`.
- **Testler** Docker sandbox'ında çalışır; **İnceleyici** değişikliği ve test sonucunu değerlendirir. Görev, son
  testler geçtiğinde ve son inceleme onayladığında, aynı durum üzerinde, *tamamlanmış* olur.
- **`/result`** değişen dosyaları listeler ve değişikliği klasörünüze alacak git komutlarını yazar; onları siz
  çalıştırırsınız.
- **`/review codex [talimat]`** test edilmiş değişiklik için Codex'in görüşünü elle ister; Codex bir görevi asla
  yazmaz ya da incelemez.

Bir **doğrudan sohbette** (Antigravity, Grok Build, Kimi, Qoder, Qwen, Cursor, MiniMax) işi sağlayıcının kendi CLI'ı
yapar: ona yalnız sizin yazdıklarınız gider, yanıtları ve izin soruları sohbette görünür, her izne siz karar verirsiniz.
Orada görev, yazıcı ya da inceleyici yoktur. Orada yazılan `/models` yerel menüyü açar (hiçbir şey gönderilmez);
`/end` sizi `you>` satırına döndürür.

## Hangi sağlayıcı neyi destekler?

`/models` öğeleri, menüdeki sırasıyla. *Gerçek* = yazarın denemelerinde gerçek bir yanıt alındı (2026-11); *yalnız
sahte CLI* = yalnız yerine geçen bir programla denendi; *plan/kota engeli* = denenen hesapta gerçek istek reddedildi ya
da yalnız bir plan uyarısıyla yanıtlandı (başka bir hesap ya da plan farklı olabilir).

| `/models` öğesi | CLI | Giriş | Roller | Denetim |
|---|---|---|---|---|
| Codex | `codex` | `codex login` (tarayıcı) | sohbet (her soru için izninizi ister); `/review codex` | gerçek (sohbet) |
| Claude Code | `claude` | `claude auth login --claudeai` (tarayıcı) | sohbet, yazıcı, inceleyici | gerçek (üçü de) |
| OpenCode | `opencode` | ücretsiz modelleri için yok; `opencode providers login` (kendi ekranı) | sohbet, yazıcı, inceleyici | gerçek (sohbet); inceleyiciyken ücretsiz modellerin sınırı çağrıları durdurdu (kota engeli) |
| Antigravity sohbeti | `agy` | `agy acp --login` (Google; kendi ekranı) | doğrudan sohbet | gerçek |
| Grok Build | `grok` | ilk çalıştırmada grok.com girişi (kendi ekranı) | doğrudan sohbet | gerçek |
| Kimi Code | `kimi` | `kimi` içinde `/login` | doğrudan sohbet | yalnız sahte CLI |
| Qoder Global | `qoder` | `qoder login` (tarayıcı) | doğrudan sohbet | plan/kota engeli (fiyat sayfasıyla HTTP 403) |
| Qoder CN | `qodercn` | `qodercn login` (tarayıcı) | doğrudan sohbet | yalnız sahte CLI |
| Qwen Code | `qwen` | `qwen` içinde `/auth` | doğrudan sohbet | yalnız sahte CLI |
| Cursor | `cursor-agent` | `cursor-agent login` | doğrudan sohbet | plan engeli ("Upgrade your plan to continue") |
| MiniMax Code | `mcode` | `mcode login` | doğrudan sohbet | yalnız sahte CLI |

**Qoder Global ve Qoder CN** kendi programları (`qoder`, `qodercn`), hesapları ve oturumları olan iki ayrı hizmettir;
aralarında hiçbir şey paylaşılmaz. Qoder'ın listesi burada boş gelirse sohbet tam olarak neyi okuyabildiğini ve
modellerin, planın ve kredinin Qoder'ın kendi model ekranında göründüğünü söyler: yeni bir terminalde
`PowerShell> qoder`, Qoder'ın ekranında `/model`, çıkmak için `/exit` (orada görünen yalnız o hesap içindir).
**Codex** yalnız sohbet sorularını, her biri için izninizden sonra yanıtlar ve `/review codex` ile görüş verir; bir
görevi asla yazmaz ya da incelemez. Son öğe *Bir sağlayıcıya giriş yap…* (`/connect` de aynısı) herhangi bir
sağlayıcının kendi girişini çalıştırır.

## Kullanımı nasıl okurum?

`/usage` kısa bir özettir; `/usage details` her mesajı bir kez gösterir. Kayıtlardan, model çağrısı olmadan:

```text
you> /usage details
  #12  2026-11-27 15:30  sohbet · claude:sonnet → claude-sonnet-5
    token: girdi 8.151 · çıktı 24 · önbellek okuma 6.275 · önbellek yazma 1.200 · model isteği 1 · çağrı 1
    süre 12,5 sn · uçtan uca çıktı tokenı/sn = 24 / 12,5 sn = 1,9
    effort: seçilen Varsayılan · iletilen hiçbir şey (aracın kendi ayarı)
  #14  2026-11-27 15:32  Antigravity sohbeti · Gemini 4 Neon
    token: girdi 9.572 · çıktı 31 · düşünme 28 · önbellek okuma 0 · toplam 9.603
```

- `claude:sonnet → claude-sonnet-5`: seçtiğiniz model → aracın bildirdiği, yanıtlayan model.
- *effort*: seçtiğiniz ve araca iletilen; buradaki hiçbir araç modelin onunla ne yaptığını geri bildirmez.
- *süre*: mesajı gönderdiğiniz andan yanıtın tamamı ekrana gelene kadar; *token/sn* = çıktı tokenı / bu saniyeler.
  *model isteği*: bir mesaj birden çok istek yapabilir.
- *girdi / çıktı / önbellek okuma / önbellek yazma*: sağlayıcının bildirdiği gibi. **`0`, sağlayıcının bildirdiği
  gerçek bir sıfırdır; "bildirilmedi" hiçbir şey söylemediği anlamına gelir**: bilinmeyen asla 0 gösterilmez. Plan
  engeli ya da ret yanıt sayılmaz; tokenları ve maliyeti bilinmiyor kalır.

## Nasıl devam ederim?

- **Aynı klasör:** orada yeniden `ap chat` o klasörün sohbetini kaldığı yerden açar (son yanıt gösterilir); bir görev
  asla kendiliğinden ilerlemez.
- **Bir alt klasörün** kendi sohbeti vardır: `C:\work\proje` ve `C:\work\proje\test` iki ayrı sohbettir.
- **Yerel geçmiş:** `/history` mesajları listeler, `/history 3` birini tümüyle gösterir.
- **Sağlayıcının oturumu:** başlık, sağlayıcının kendi oturumunun sürüp sürmediğini ya da yalnız yerel geçmişin geri
  geldiğini söyler (o durumda sağlayıcı önceki mesajları görmez). Doğrudan sohbet eski mesajları asla kendiliğinden
  göndermez.
- **Görevi başka bir model devralır:** bir görev durduğunda (örneğin kota bittiğinde):

  ```text
  → duraklatıldı: You've hit your session limit
    anlamı: sağlayıcı bu çağrıyı tamamlamadı (kendi sözleri yukarıda); kotası dönünce ya da başka bir modelle (/select) continue yazın
  you> /select yazıcı opencode:opencode/<ücretsiz bir model>
  → bu görevde yazıcı artık opencode:opencode/<ücretsiz bir model> (profil default), bir sonraki çağrısından itibaren; …
  you> /continue
  → devir: yeni yazıcı ilk isteğinde bu görevin özetini alır (kaydından üretilir; ek model çağrısı yok)
  ```

  Özette amaç, onaylarınız tam olarak (bekleyen bir onay beklemede kalır), şimdiye kadarki iş ve değişiklik, testler,
  inceleyicinin açık bulguları, görevin neden durduğu ve sıradaki adım vardır. `/select inceleyici …` inceleyici için
  aynısını yapar. Sonucu bilinmeyen bir çağrı asla yeniden gönderilmez: önce onu çözün (`/settle`).

## Komutları nasıl bulurum, bir şey ters giderse?

Boş bir `you>` satırına `/` yazın: imlecin altında bir liste açılır. Aramak için yazmaya devam edin (`/mo` →
`/models`), ↑ ↓ ile gezinin, Enter çalıştırır, Tab tamamlar, Esc (ya da `/` üzerinde Backspace) kapatır. `/help`
hepsini yazdırır.

| Amaç | Komutlar |
|---|---|
| Modeller ve hesaplar | `/models`, `/connect`, `/accounts`, `/language` |
| Mesajlar | düz bir satır soru sorar; `/history`, `/usage`, `/quit` |
| Görevler | `/task`, `/status`, `/approve`, `/reject`, `/continue`, `/select`, `/result`, `/tasks`, `/settings`, `/writer`, `/reviewer`, `/review codex` |
| Terminal komutu olarak gösterilenler | `/statement`, `/settle`, `/disconnect`, `/limits`, `/alternatives`, `/environment`, `/tests`, `/try-tests`, `/check`, `/setup` |

| Sorun | Ne yapmalı |
|---|---|
| `ap` tanınmıyor | Kurulumdan sonra **yeni** bir terminal açın. VS Code'da VS Code'u kapatıp yeniden açın. |
| Eski sürüm açılıyor | `PowerShell> ap help` neyin çalıştığını gösterir; yeni `Install.cmd`'yi yeniden çalıştırın. |
| Sağlayıcının CLI'ı yok | `/models` → satırı → Enter → *Kurulum yardımı* (resmî komut ve sayfa) → *Yeniden denetle*. |
| "giriş gerekiyor" | `/connect <araç>` ya da `/models` → sağlayıcı → *Giriş yap*. |
| Model listesi boş | Sohbet neyi okuyabildiğini söyler; Qoder için kendi `/model` ekranına bakın (yukarıda). |
| Kota doldu / plan engeli | Sağlayıcının kendi sözleri anlamıyla birlikte gösterilir; bekleyin ya da başka bir model seçin (`/models`, görevde `/select`). Hiçbir şey yeniden gönderilmez. |
| Görev başlamıyor | Git yok ya da klasörde commit yok (sohbet hangisi olduğunu söyler); Docker Desktop çalışmıyor; `/try-tests` testleri modelsiz bir kez çalıştırır. |

**Güncelleme:** yeni zipi indirip onun `Install.cmd`'sini çalıştırın; sohbetler, projeler ve girişler korunur.
**Kaldırma:** `Uninstall.cmd` (zipten çıkan klasörde ya da `%LOCALAPPDATA%\agent-platform-local\app\0.2.0rc6`
içinde); herhangi bir kaydı silmeden önce sorar. Ayrıntılar: [INSTALL.tr.md](INSTALL.tr.md).
