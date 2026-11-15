[English](README.md) | **Türkçe** | [Русский](README.ru.md)

# agent-platform-local 0.2.0rc5: kendi hesaplarınızla yapay zekâ ile kodlama (sürüm adayı)

Arkadaşlarla denemek için bir sürüm adayı; bitmiş bir ürün değil. Kodu hangi yapay zekânın yazacağını ve hangisinin
inceleyeceğini **kendi** aboneliklerinizle siz seçersiniz. agent-platform kodlamayı projenizin bir kopyasında, kendi
araçları, onay kapısı ve Docker sanal alanıyla yürütür; ardından testleri, incelemeyi ve sınırlı sayıda düzeltmeyi
yapar ve her çağrının ne kullandığını gösterir. Kendiliğinden hiçbir ücretli yolu kullanmaz ve proje klasörünüze
asla yazmaz: sonucu projenize siz alırsınız. Bu aday agent-platform **0.2.0rc5** ve local-ai-accounts **0.4.4**'tür
(yapay zekâ araçlarıyla konuşan kısım; `packages/` içinde wheel olarak gelir, bu deponun dışında hiçbir şey gerekmez).

## Nasıl çalışır

- **Sağlayıcılar.** Yapay zekâ araçlarının kendi komut satırı programları, sizin hesaplarınızla oturum açılmış olarak
  (onları local-ai-accounts yönetir): **Claude Code** (Claude aboneliği) ve **OpenCode** (ücretsiz modelleri hesap
  istemez; OpenCode Zen hesabı da olur) yazar ve inceler. **Codex yazma ve incelemede kullanılmaz** ("Bilinen
  sınırlamalar"a bakın). Grok, Qoder, Cursor ve Antigravity sunulmaz.
- **Soru** (sohbette düz cümle) yazıcıya gider; yazıcı projenizi kendi salt okunur araçlarıyla okur ve cevaplar.
  Hiçbir şeyi değiştirmez.
- **Görev** (`task: <what to change>`) projenizin son commit'inin bir kopyasında çalışır: yazıcı her adımı önerir
  (dosya oku, dosya yaz, testleri çalıştır); agent-platform adımı kopyada, onay kurallarına göre yürütür ve testleri
  Docker sanal alanında çalıştırır; sonra inceleyici değişikliği inceler ve sınırlı sayıda düzeltme turu gelir. Onay
  kurallarının tuttuğu bir adım, siz onaylayana ya da reddedene kadar görevi duraklatır. Sınırlar (varsayılan): 60
  model isteği, 120 dakika, 40 kodlama turu, 25 düzeltme turu, 2 inceleme turu (`project set-limits`).
- **Proje klasörünüze asla yazılmaz.** Görev tamamlandığında `result`, değişikliğin dokunduğu dosyaları listeler ve
  değişikliği projenize alacak git komutlarını yazar; onları siz çalıştırırsınız.

## Bu adayda desteklenenler

- Windows 10 veya 11 (yalnız Windows 11'de denendi), **Python 3.14** (denenen tek sürüm), Git, çalışır durumda
  **Docker Desktop**.
- **pytest ile test edilen Python projeleri**: doğrulanmış kapsam.
- **Lite**: projenin kendi test komutu, bilgisayarınızda zaten bulunan ve sizin onayladığınız bir Docker imajında
  çalışır (sizin yerinize asla indirilmez ya da kurulmaz). Yalnız ağsız ve `python -m unittest` ile denendi:
  **başka dilde (npm, TypeScript, ...) gerçek bir proje doğrulanmadı.**

## İndirme ve kurulum

1. Bu depoyu kısa yollu bir klasöre alın. Git ile:
   ```powershell
   git clone https://github.com/sulikchina/agent_platform.git C:\apl
   cd C:\apl\agent-platform
   ```
   Git olmadan: deponun sayfasında **Code > Download ZIP** seçin, sonra:
   ```powershell
   Expand-Archive $HOME\Downloads\agent_platform-main.zip C:\
   cd C:\agent_platform-main\agent-platform
   ```
   Bunlar denetlenmiş sürüm ZIP'inin, `agent-platform-local-0.2.0rc5.zip` (SHA256 `b1829ecc7ab6025d3efa31d06b9ed9af6e728e37989dd7747f5ef61e6174411e`), dosyalarıdır;
   `MANIFEST.json` her dosyanın SHA256'sını listeler.
2. PowerShell'de, o `agent-platform` klasöründen kurun:
   ```powershell
   py -3.14 -m venv .venv
   .venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements-local.txt (Get-Item ..\packages\local_ai_accounts-*.whl).FullName
   .venv\Scripts\python.exe integrations\local_tasks.py check
   .venv\Scripts\python.exe integrations\local_accounts.py providers
   ```
   **Yalnız `check` `ready` ile bittiğinde devam edin.** Sabitlenmiş paketleri, local-ai-accounts'u ve görev
   akışının modüllerini denetler, hiçbir model çağırmaz; kurulum tamamlanana kadar her `local_tasks.py` komutu
   reddeder ve eksik olanı söyler. `providers`, bulduğu araçları hiçbir model çağırmadan listeler. local-ai-accounts
   bu depodaki `packages\` klasöründen kurulur; PyPI'dan yalnız sabitlenmiş paketler gelir.
3. Kısa komut `ap`, bir kez, aynı klasörden:
   ```powershell
   .venv\Scripts\python.exe integrations\ap.py setup
   ```
   Önce kurulumu denetler; bilgisayarınızda başka bir `ap` varsa reddeder (`--name` başka bir ad seçer);
   `%LOCALAPPDATA%\agent-platform-local\bin` içine küçük bir başlatıcı yazar ve bu klasörü kullanıcı PATH'inize
   ekler. `ap setup --remove` hepsini geri alır. Sonra **yeni** bir terminal açın (VS Code: kapatıp yeniden açın;
   "Kurulum sorunları"na bakın).

## Hesaplarınız ve ücret ayarları (bir kez, herkes kendi hesabıyla)

Herkes kendi bilgisayarında kendi hesaplarıyla oturum açar; hiçbir şey paylaşılmaz. Oturum açma ve ücretli kullanım
hakkındaki beyanınız yalnız bu komutlarla yapılır (`agent-platform` klasöründen). Beyan, bir hesabın tek bir ayarını o
sağlayıcının kendi ayarlarında kontrol ettiğinize dair sözünüzdür; araç bu ayarı okuyamaz, bu yüzden beyanınız
olmadan o hesapta hiçbir şey çağırmaz. `--i-checked` olmadan `confirm` yalnız beyan edeceğiniz cümleyi gösterir.

```powershell
# Claude Code (a Claude subscription)
.venv\Scripts\python.exe -m local_ai_accounts --provider claude connect
.venv\Scripts\python.exe -m local_ai_accounts --provider claude confirm
# In claude.ai, Settings > Usage: check that usage credits (extra usage) are off for this account. Only if they are:
.venv\Scripts\python.exe -m local_ai_accounts --provider claude confirm --i-checked

# OpenCode with no sign-in (free models only): pick a model marked "billing free"
.venv\Scripts\python.exe -m local_ai_accounts --provider opencode models --refresh
```

(Kod bloğundaki açıklamalar: claude.ai'de Settings > Usage altında bu hesap için kullanım kredilerinin (extra usage)
kapalı olduğunu kontrol edin; yalnız kapalıysa `--i-checked` ile beyan edin. OpenCode'da oturum açmadan yalnız
ücretsiz modeller kullanılır: "billing free" işaretli bir model seçin.)

OpenCode Zen hesabı, ücretsiz modellerin sınırları ve bir beyanı geri çekmek (`confirm --revoke`)
[INSTALL.md](INSTALL.md) içinde. Ücretli bir model asla kullanılmaz; bir çağrı sırasında
görülen ücretli kullanım, siz yeniden kontrol edip beyan edene kadar sonraki çağrıyı durdurur.

## Yazıcıyı ve inceleyiciyi seçmek

- Sohbet, henüz kaydı olmayan bir projeyi açtığında sorar: `writer (provider:model)` ve
  `reviewer (provider:model)`, her biri profiliyle (yalnız Enter'a basarsanız `default`).
- Ya da terminalde: `project init --dir <folder> --coder claude:sonnet --reviewer opencode:opencode/<a free model>`.
- Sonradan, sohbette: `writer: provider:model[@profile]` ya da `reviewer: provider:model[@profile]`; terminalde:
  `project set-role --dir <folder> --role coder|reviewer --use PROVIDER[:MODEL]`, çalışan bir görev için
  `task select`. Önceki her seçim geçmişte saklanır. Alternatifler (`--alt`) yalnız kota bittiğinde ya da model
  bulunamadığında, her biri yeniden denetlenerek kullanılır.

## Kullanım: sohbet

```powershell
cd C:\work\calc-example
ap chat
```

(Her yerden `ap chat --dir "C:\work\calc-example"`; `ap` olmadan:
`.venv\Scripts\python.exe integrations\local_chat.py --dir C:\work\calc-example`.)

- **Soru mu görev mi:** düz cümle sorudur (hiçbir şey değişmez); `task: <what to change>` bir görev başlatır; aynı
  anda bir görev, her adım için kısa bir satır; gereken bir onay, bir durma (örneğin biten kota) ya da bir hata tam
  olarak gösterilir.
- **Sözcükler:** `approve`, `reject: why`, `status`, `continue`, `usage`, `result`, `history` (`history 3` bir
  mesajı tam gösterir), `help`, `quit`; Türkçe sözcükler de çalışır: `durum`, `devam`, `kullanım`, `sonuç`, `geçmiş`,
  `yardım`, `çık`.
- **`/` ve Enter** menüyü açar: sohbetin yaptığı her şey ve her hesap ve ayar işlemi, ne yaptığına dair birer
  satırla; yalnız terminalde yapılanlar (oturum açma, ücretli kullanım beyanı, Lite, alternatifler, sınırlar) tam
  komutlarıyla gösterilir. Her sözcük `/` ile de çalışır (`/kullanım`, `/geçmiş 3`); bilinmeyen bir `/sözcük` modele
  asla gönderilmez. `/hesaplar` her aracın oturumunu son bilinen hâliyle gösterir; `/hesaplar yenile` araçlara şimdi
  sorar (kendi durum komutlarıyla, model çağrısı yok).
- Kapatınca her şey saklanır; yeniden açınca son cevap tam olarak ve görevin nerede olduğu gösterilir, kendiliğinden
  hiçbir şey ilerlemez. Aynı adımlar terminal komutları olarak da var (`task run`, `task approve|reject`,
  `task continue`, `task status`, `task usage`, `task result`): [INSTALL.md](INSTALL.md).

## Değişikliği projenize almak

Görev projenizin **son commit'inden** başlar (commit edilmemiş değişiklikler içinde değildir) ve yalnız kendi
kopyasında çalışır. `result` değişikliğin dokunduğu dosyaları listeler ve git komutlarını yazar: görevin dalının
`git fetch`'i ve bakmak için `git diff` (hiçbir şey değiştirmezler); sonra çalışma ağacınız temizken
`git merge --squash FETCH_HEAD`, değişikliği commit etmeden, staged olarak getirir: testlerinizi çalıştırın ve
commit'i kendiniz yapın. Bir yama dosyası da yazılır (`git apply --3way`).

## Sayılar ne anlama gelir

`usage` (sohbet) ve `task usage`, çağrıların ne kullandığını role göre gösterir:

- **Token'lar**, her aracın bildirdiği gibi, ayrı ayrı: girdi, önbellekten okunan, önbelleğe yazılan, çıktı,
  akıl yürütme.
- **Kota**: planın kullanım pencereleri, aracın bildirdiği gibi (kullanılan yüzde); asla token'a çevrilmez ve kalan
  kota tahmin edilmez ("estimates: none").
- **Maliyet**: yalnız bir aracın kendisinin bildirdiği rakam (kendi tahmini, fatura değil); abonelikte çoğu zaman
  yoktur.
- **Bilinmeyen asla sıfır değildir:** bir aracın bildirmediği sayı "bildirilmedi" olarak gösterilir ve her toplam
  kaç çağrıya dayandığını söyler.
- **Yerel toplamlar** yalnız bu kurulumun profiliyle yapılan çağrıları kapsar; aynı hesabın aracın kendi
  uygulamasında, web'de ya da başka bir bilgisayarda kullanımı bunlarda yoktur.

## Veri ve güvenlik sınırları

- **Her model çağrısı o sağlayıcıya veri gönderir.** Soru, yazıcının projenizden okuduğunu gönderir; görev, üzerinde
  çalıştığı kodu içeren konuşmasını gönderir. Yalnız hesabınızın koşullarına göre o sağlayıcıya gönderebileceğiniz
  projelerde kullanın.
- **Sorular** aracın kendi programını bilgisayarınızda, proje klasörünüzde, kendi salt okunur kurallarıyla çalıştırır
  (Claude Code: Read, Glob, Grep; OpenCode: salt okunur ajanı, bash yasak). Hiçbir şey yazmaz ve komut çalıştırmaz,
  ama agent-platform'un sanal alanında değildir.
- **Görevlerde** araç kendi araçlarından hiçbirini çalıştırmaz, özel boş bir klasörde çalışır (projenizde değil);
  kopya üzerinde agent-platform'un kendi araçları onay kurallarına göre çalışır; projenizin kodu (testleri) yalnız
  Docker sanal alanında çalışır, asla doğrudan bilgisayarınızda değil.
- Cevaplar güvenilmeyen metindir; hiçbir anahtar bir araca verilmez; planınızın ötesinde ücretlendirilebilecek bir
  çağrı reddedilir.

## Bilinen sınırlamalar

- **Codex** yazma ve incelemede kullanılmaz: araçlarından biri kapatılamaz, bu yüzden hiçbir turunun araç
  kullanmadığı gösterilemez. Model-only denemesi (`--codex-trial`) bu adayda kilitlidir ve gerekçesiyle reddedilir.
  Terminaldeki soru komutu (`local_accounts.py`) Codex'e yalnız `--allow-codex-commands` ile, soru başına sorar.
- Yalnız Windows (11 denendi), yalnız Python 3.14, Docker Desktop gerekli; Linux ve macOS denetlenmedi.
- Doğrulanan: pytest ile Python projeleri. Lite: başka dilde gerçek proje doğrulanmadı; test imajları sizin yerinize
  asla hazırlanmaz.
- Görev son commit'ten başlar; commit edilmemiş değişiklikler içinde değildir.
- Arkadaşlar henüz denemedi. 0.2.0rc5'in kendisi gerçek bir modelle çalıştırılmadı; aynı akışın önceki adayları
  Claude Code ile gerçek bir görevi baştan sona tamamladı.

## Kurulum sorunları

- pip `Could not find a version that satisfies the requirement <name>==<version> (from versions: none)` ile durursa:
  o anda PyPI'daki paket sayfasını okuyamamıştır; hiçbir şey kurulmadı. Aynı pip komutunu yeniden çalıştırın (`-v`
  pip'in nedenini gösterir).
- Yolun çok uzun olduğuna dair bir pip hatası: daha kısa bir klasör kullanın (yukarıdaki `C:\apl` gibi).
- `check` `ready` ile bitmiyorsa: eksik olanı söyler; önce onu giderin.
- `ap` tanınmıyorsa: yeni bir terminal açın. VS Code'da kapatıp yeniden açın ya da açık terminalde PATH'i yeniden
  okuyun:
  `$env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")`
- Başka bir `ap` olduğu için `ap setup` reddederse başka bir ad seçin:
  `.venv\Scripts\python.exe integrations\ap.py setup --name <another name>`.
- Docker Desktop çalışmıyorsa: başlatın; Docker'a ulaşılamadığında görev ilk model çağrısından önce durur.
- OpenCode'un ücretsiz modelleri bitebilir ("Free usage limit reached"): görev duraklar ve bunu söyler; başka bir
  model seçin ve `continue` deyin.

## Bir arkadaş için ilk deneme (yaklaşık 15 dakika)

1. `check` `ready` diyene kadar yukarıdaki gibi kurun; `ap setup` çalıştırın ve yeni bir terminal açın.
2. Claude Code'a bağlanın ve beyanı yapın (ya da yalnız OpenCode'un ücretsiz modellerini kullanın).
3. Örnek projeyi oluşturun (`agent-platform` klasöründen):
   ```powershell
   Copy-Item -Recurse ..\example\project C:\work\calc-example
   git -C C:\work\calc-example init
   git -C C:\work\calc-example add .
   git -C C:\work\calc-example commit -m start
   ```
4. `cd C:\work\calc-example`, sonra `ap chat`. Sorulunca yazıcı `claude:sonnet`, inceleyici `claude:sonnet` (ya da
   ücretsiz listelenen bir OpenCode modeli).
5. Bir soru sorun, örneğin `What does test_calc.py test?`
6. `task: ` yazıp ardından `example\TASK.md` metnini ekleyin; sorduğunda `approve` ya da `reject: why` deyin; sonra
   `usage` ve `result`; yazdığı git komutlarını `C:\work\calc-example` içinde çalıştırın.
7. Olanları geri bildirin: her hatayı tam olarak ve `usage`'ın yazdığı satırları.

## Daha fazla ayrıntı

- [INSTALL.md](INSTALL.md): sürümün rehberi (OpenCode Zen, terminal komutları, Lite, her şeyi kaldırma). İngilizcedir.
- `MANIFEST.json`: sürüm, sürüm numaraları ve her dosyanın SHA256'sı.
