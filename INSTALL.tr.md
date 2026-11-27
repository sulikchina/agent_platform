[English](INSTALL.md) | [Türkçe](INSTALL.tr.md) | [Русский](INSTALL.ru.md)

# agent-platform-local 0.2.0rc6 kurulumu

Kısası [README](README.tr.md) içinde. Bu sayfada her adım, her birinin ne gerektirdiği, bir adım durursa ne
yapılacağı, önceki bir betadan güncelleme ve kaldırma var. `PowerShell>` terminale yazdığınızı gösterir.

## Başlamadan önce

| Gereken | Hangi adım için | Denetim | Nasıl edinilir |
|---|---|---|---|
| Windows 10 ya da 11 | hepsi | — | yalnız Windows 11'de denendi |
| Python 3.14 | kurulum ve `ap`'nin her çalışması (kurulu kalmalı) | `PowerShell> py -3.14 --version` | `PowerShell> winget install Python.Python.3.14` ya da python.org (64-bit; "Add python.exe to PATH" işaretli) |
| İnternet, bir kez | kurulum: pip sabitlenmiş paketleri PyPI'dan indirir | — | bir proxy varsa pip'e izin vermeli |
| Bir sağlayıcının CLI'ı | o sağlayıcıyla sohbet | `/models` onu kurulu gösterir | `/models` → satırı → *Kurulum yardımı* resmî komutu ve sayfayı verir |
| Git | yalnız görevler | `PowerShell> git --version` | `PowerShell> winget install Git.Git` |
| Docker Desktop, çalışır hâlde | yalnız görevler (testleri onun sandbox'ında çalışır) | `PowerShell> docker version` bir Server gösterir | docker.com |

## Kurulum

1. Zipi istediğiniz yere çıkarın. Zipin kendi içinden hiçbir şey çalıştırmayın.
2. **`Install.cmd`** dosyasına çift tıklayın (ya da o klasörde `PowerShell> .\Install.cmd`). Windows çalıştırıp
   çalıştırmayacağınızı sorarsa *Çalıştır*'ı seçin.
3. Dili seçin: `1` English, `2` Türkçe, `3` Русский. Seçim `ap` ve her sohbet için saklanır; sonra `/language`
   değiştirir.
4. Kurulum her adımı söyler:
   - `[1/5]` Python 3.14'ü bulur;
   - `[2/5]` sürümü `%LOCALAPPDATA%\agent-platform-local\app\0.2.0rc6` klasörüne kopyalar;
   - `[3/5]` orada kendi Python ortamını kurar, sabitlenmiş paketleri ve zipteki local-ai-accounts 0.4.10'u yükler
     (1–3 dakika);
   - `[4/5]` kurulumun kendi denetimini çalıştırır (hiçbir model, hesap ya da Docker kullanılmaz);
   - `[5/5]` `ap` komutunu yazar: `%LOCALAPPDATA%\agent-platform-local\bin` içinde bir başlatıcı ve bu klasör kullanıcı
     PATH'inizin sonunda (PATH'in geri kalanı değişmez).
5. **Yeni** bir terminal açın (kurulumdan önce açılmış bir terminal `ap`'yi tanımaz; VS Code'da VS Code'u kapatıp yeniden
   açın), sonra neyin çalıştığını denetleyin:

   ```text
   PowerShell> ap help
   ```

   Son satırları sürümü (`agent-platform-local 0.2.0rc6`), çalıştırdığı Python'u ve kodu
   (`%LOCALAPPDATA%\agent-platform-local\app\0.2.0rc6` altında) ve `local-ai-accounts 0.4.10, bu Python'a kurulu`
   bilgisini gösterir.

Yönetici yetkisi kullanılmaz; hiçbir sağlayıcı CLI'ına, hesaba ya da modele dokunulmaz. Kurulumdan sonra zipten çıkan
klasöre gerek kalmaz.

### Neler nerede

| Klasör | İçinde |
|---|---|
| `%LOCALAPPDATA%\agent-platform-local\app\0.2.0rc6` | kurulu sürüm ve kendi Python ortamı |
| `%LOCALAPPDATA%\agent-platform-local\bin` | `ap` başlatıcısı (kullanıcı PATH'inizde) |
| `%LOCALAPPDATA%\agent-platform-local` (geri kalanı) | sohbetleriniz, projelerin seçimleri, görevlerin kopyaları, `settings.json` (dil) |
| `%LOCALAPPDATA%\local-ai-accounts` | local-ai-accounts profilleri: giriş kayıtları, konuşmalar, kullanım |

### Bir adım durursa

| Mesaj | Ne yapmalı |
|---|---|
| Python 3.14 bulunamadı | Kurun (yukarıdaki tablo), yeni bir terminal açın, `Install.cmd`'yi yeniden çalıştırın. |
| … kullanımda | Bu sürümün bir `ap chat`'i açık: bütün ap pencerelerini kapatın, `Install.cmd`'yi yeniden çalıştırın. |
| pip paketleri kuramadı | İnternet, bir proxy ya da PyPI yanıt vermedi; `Install.cmd`'yi yeniden çalıştırın (pip'in kendi mesajı üstünde). |
| denetim ready demedi | `Install.cmd`'yi yeniden çalıştırın; tekrarlarsa o satırları size zipi verene gönderin. |
| başka bir `ap` var | Başka bir program, alias ya da fonksiyon `ap` adını taşıyor; setup onun yerine asla geçmez. Onu kaldırın ya da adını değiştirin, ya da buna başka bir ad verin: `PowerShell> & "$env:LOCALAPPDATA\agent-platform-local\app\0.2.0rc6\venv\Scripts\python.exe" "$env:LOCALAPPDATA\agent-platform-local\app\0.2.0rc6\agent-platform\integrations\ap.py" setup --name apx` |
| Kullanıcınız için LAI_PACKAGE tanımlı | Bir geliştirici ayarı: tanımlıyken `ap`, o klasördeki local-ai-accounts'u yükler. Mesajdaki gibi kaldırın, sonra yeni bir terminal açın. |

## Önceki bir betadan (0.2.0rc4, 0.2.0rc5)

Yeni `Install.cmd`'yi çalıştırın. Önceki `ap` başlatıcısının yerine geçer ("önceki ap … ile çalışıyordu" satırı neyi
çalıştırdığını söyler); sohbetlerinizi, projelerinizi, dilinizi ve local-ai-accounts profillerinizi ve girişlerinizi
olduğu gibi korur. Önceden zipten çıkardığınız klasör artık kullanılmaz; istediğinizde silin. Yeni bir terminalde
`ap help`, 0.2.0rc6 ve local-ai-accounts 0.4.10 göstermelidir. Boşluk içeren bir klasör yolu (sizin ya da kullanıcı
adınızın) sorun değildir.

## Hesaplar

- **Girişler** her sağlayıcının kendisinindir: `/connect <araç>` ya da `/models` → sağlayıcı → *Giriş yap*. Tarayıcıyla
  yapılan bir giriş kendi adresini açar (adres kopyalamak için ekranda da kalır); CLI'ın kendi ekranında yapılan bir
  giriş bu terminalde açılır. Tokenlarınızı hiçbir şey okumaz; giriş adresi sohbetin kayıtlarında asla tutulmaz.
- **Ücretli kullanım beyanı** (Claude Code, OpenCode Zen), hesap başına bir kez: `you> /statement` bu kurulum için iki
  komutunu gösterir. Belirttiği ayarı sağlayıcının sitesinde denetleyin (Claude: Settings → Usage, ek kullanım kapalı;
  OpenCode Zen: bakiye 0, otomatik yükleme kapalı), sonra ikinci komutu (`… confirm --i-checked`) çalıştırın. O zamana
  kadar o hesapta hiçbir şey sorulmaz. `… confirm --revoke` beyanı geri alır.
- **OpenCode'un ücretsiz modelleri** giriş ve beyan gerektirmez; yalnız kataloğunun 0 fiyatlı gösterdiği modeller
  sorulur.
- **Codex** yalnız sohbet sorularını yanıtlar; her biri sohbette izninizi ister.
- **Doğrudan sohbetler** (Antigravity, Grok Build, Kimi, Qoder, Qwen, Cursor, MiniMax): Antigravity dışındakilerin
  hepsi, oturum başına bir kez, ek kredi harcanabilip harcanamayacağını sorar; yalnız *evet* devam ettirir.

## Görevler

- Proje klasörü, en az bir commit'i olan bir git deposunun üst klasörü olmalı (`git init`, `git add .`,
  `git commit -m start`); görev son commit'in bir kopyasında çalışır, klasörünüzde asla.
- Docker Desktop çalışıyor olmalı: testler yalnız onun sandbox'ında çalışır. Python projelerinde pytest çalışır;
  başka bir test komutu `/tests`, `/environment` ve `/try-tests` ile tanımlanır (her biri kendi terminal komutunu
  gösterir).
- Yazıcı ve inceleyici: Claude Code ya da OpenCode (`/models` → bir model → *Yazıcı* / *İnceleyici*, ya da ilk `/task`
  sorar).
- Zipin `example` klasöründe denemek için küçük bir proje ve bir görev var (`example\TASK.md`).

## Güncelleme

Yeni zipi indirip onun `Install.cmd`'sini çalıştırın: yeni sürüm kendi `app` klasörüne kurulur, `ap` onu gösterir ve
kayıtlarınız kalır. Aynı sürümün `Install.cmd`'sini yeniden çalıştırmak o kurulumu onarır.

## Kaldırma

**`Uninstall.cmd`**'yi çalıştırın (zipten çıkan klasörde ya da `%LOCALAPPDATA%\agent-platform-local\app\0.2.0rc6`
içinde). `ap` başlatıcısını ve PATH girdisini kaldırır, kurulu sürümleri siler ve herhangi bir kaydı silmeden önce
sorar: önce agent-platform'unkileri (sohbetler, projeler, görevlerin kopyaları), sonra local-ai-accounts'unkileri
(profillerinin girişleri ve kullanımı). Varsayılan, onları korumaktır. Sağlayıcı CLI'ları ve onların kendi girişleri
kendilerinindir, onlara dokunulmaz; kendi kaldırıcılarıyla kaldırın.

Elle: `PowerShell> ap setup --remove`, sonra `%LOCALAPPDATA%\agent-platform-local\app` klasörünü silin.
