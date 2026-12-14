<h1 align="center">Wumin</h1>

<p align="center">
  <b>Skapa bilder i animestil på din egen Windows-dator genom att beskriva dem med vanliga ord.</b><br>
  Wumin installerar de gratisverktyg som behövs, kör dem åt dig i bakgrunden och håller allt på din dator.
</p>

<p align="center">
  <img alt="Windows 10 / 11" src="https://img.shields.io/badge/Windows-10%20%C2%B7%2011-c0392b?style=flat-square">
  <img alt="NVIDIA-grafikkort" src="https://img.shields.io/badge/GPU-NVIDIA-555?style=flat-square">
  <img alt="Körs lokalt" src="https://img.shields.io/badge/runs-on%20your%20PC-c0392b?style=flat-square">
  <img alt="Licens" src="https://img.shields.io/badge/license-MIT-555?style=flat-square">
</p>

<p align="center">
  <a href="../../README.md">English</a> ·
  <a href="README.es.md">Español</a> ·
  <a href="README.fr.md">Français</a> ·
  <b>Svenska</b> ·
  <a href="README.zh-CN.md">简体中文</a> ·
  <a href="README.ja.md">日本語</a> ·
  <a href="README.ko.md">한국어</a>
</p>

<!-- SCREENSHOT: docs/screenshots/create.png — Skapa-skärmen med en färdig bild, en beskrivning och en vald stil -->

---

## Vad Wumin är

Wumin är ett skrivbordsprogram för lokal AI-bildgenerering. Du skriver vad du vill se (”en svärdskvinna som vilar
under ett plommonträd i skymningen”), väljer en stil och Wumin målar bilden på ditt grafikkort. Inget skickas till en
bildtjänst på nätet.

Under huven styr Wumin två gratisprogram:

- **[Forge Neo](https://github.com/Haoming02/sd-webui-forge-classic/tree/neo)** målar bilderna. Wumin installerar det
  åt dig, startar det när det behövs och stänger av det när du är klar.
- **[LM Studio](https://lmstudio.ai)** (valfritt) kör en liten språkmodell som gör om din beskrivning till en prompt
  som bildmodellen förstår. Utan den bygger Wumin prompten av dina ord och stilens egna taggar.

Wumin finns bara för Windows.

## Funktioner

- **Beskriv, tagga inte.** Skriv vanliga meningar: promptassistenten räknar ut motiv, miljö, bildutsnitt och stämning
  och bygger prompten. Varje bilds detaljer visar exakt vilken prompt Wumin skickade.
- **11 utvalda stilar** för två modellfamiljer: på **Anima** Anime Through the Lens, Flat Color, Madruga3D, MeMaAni,
  Painterly och Wumin's Enhanced; på **Illustrious XL** Marvel Rivals, Xu Er Thick Paint, Disney Golden Age, Breath of
  the Wild och Pixel Art. Dessutom en grundstil för varje modell. Spara vilken stil som helst som din egen.
- **Enkla reglage** för sådant som annars kräver taggar eller LoRA: ljus (Anima), ålder och hudton (Illustrious).
- **Karaktärer** som du kan spara och använda igen, var och en beskriven i en egen mening.
- **Galleri** med alla inställningar för varje bild, bild till bild, inpainting (måla över en del för att ändra den)
  och uppskalning.
- **Bibliotek och Upptäck:** se dina modeller och LoRA, sök på Civitai och Hugging Face och installera filer i rätt
  Forge-mapp med kontrollsummor verifierade. Inlägg från communityn visar hur andra har gjort sina bilder.
- **Ansikten och händer** (ADetailer) installeras tillsammans med Forge Neo under installationen.
- **Säkert som standard.** Säkert läge är på från början, och bilder på barn eller tonåringar görs alltid som Säker.
- **Sju språk:** English, Español, Français, Svenska, 简体中文, 日本語 och 한국어, plus mörkt och ljust tema.
- En guidad **genomgång** av programmet efter konfigurationen.

<!-- SCREENSHOT: docs/screenshots/gallery.png — Galleriet med en öppen bild och dess inställningspanel -->
<!-- SCREENSHOT: docs/screenshots/library.png — Upptäck med Civitai-resultat för en stilsökning -->

## Systemkrav

| | |
|---|---|
| System | Windows 10 eller 11, 64-bitars |
| Grafikkort | NVIDIA (Forge Neo kräver det). Wumin utvecklades och mättes på ett RTX 4060 med 8 GB; kort med mindre minne har inte testats |
| Minne | Testat med 32 GB RAM. Den större assistentmodellen föreslås från 15 GB RAM och 7,5 GB grafikminne |
| Diskutrymme | Cirka 20 GB ledigt för Forge Neo, plus 5,6 GB för Anima, 6,9 GB för WAI-Illustrious och 2,7–5,6 GB för assistentmodellen |
| Internet | Behövs under konfigurationen och när du installerar modeller eller stilar. Att skapa bilder fungerar offline |
| Konton | Ett gratis Civitai-konto och dess API-nyckel för startmodellerna och de flesta stilar (se nedan) |

## Installation

1. Ladda ner **`WuminSetup.exe`** från sidan Releases i det här repot.
2. Kör den. Den installeras bara för din Windows-användare, så inga administratörsrättigheter behövs. Välj
   installationsprogrammets språk på första skärmen.
3. Windows kan visa **”Windows skyddade datorn”**, eftersom installationsprogrammet ännu inte är kodsignerat. Välj
   **Mer information → Kör ändå**.
4. Starta Wumin från Start-menyn eller genvägen på skrivbordet. Konfigurationen öppnas första gången.

### Vad installationsprogrammet innehåller, och vad det inte innehåller

Installationsprogrammet är litet (cirka 14 MB) eftersom det bara innehåller Wumin:

| I installationsprogrammet | Laddas ner under konfigurationen, från den officiella källan |
|---|---|
| Programmet Wumin (`wumin.exe`) | Forge Neo, från GitHub |
| Ett eget Python 3.13 (inbäddningsbart), som bara Wumins motor använder | Portabla Git och uv, för att installera Forge Neo |
| Wumins motor | PyTorch och Forges övriga paket (Forges egen installation sköter dem) |
| De 11 utvalda stilarna och 15 LoRA-profiler (bara inställningar, inga modellfiler) | Startmodeller: Anima (med sin textkodare och VAE) och WAI-Illustrious v17 |
| | Assistentmodellen (Qwen3.5 9B eller 4B), till LM Studios modellmapp |
| | Varje stils LoRA, när du installerar stilen |

Wumin laddar inte ner LM Studio själv: det har ett eget installationsprogram och egna villkor, så konfigurationen
guidar dig. Python, Git och uv behöver inte finnas på datorn innan, och Wumin ändrar inte de du har.

## Första konfigurationen

Konfigurationen är en lista med steg som du kan göra i ordning, hoppa över och återkomma till senare (Inställningar →
Konfiguration och genomgång).

1. **Språk.** Väljs på första skärmen, eller följer Windows.
2. **Forge Neo.** Wumin hittar en befintlig Forge Neo eller installerar en egen kopia i `C:\Wumin\Forge-Neo` (du kan
   välja en annan tom mapp). Räkna med 6–10 GB och 15–40 minuter. Om det avbryts fortsätter **Fortsätt** där det
   stannade.
3. **LM Studio** (valfritt). Wumin öppnar LM Studios nedladdningssida och visar varje klick i dess
   installationsprogram med skärmbilder.
4. **Civitai-nyckel.** Klistra in din API-nyckel (se nästa avsnitt).
5. **Startmodeller.** Ladda ner Anima, Illustrious eller båda. Wumin lägger dem i Forges mappar och kontrollerar dem.
6. **Assistentmodell.** Wumin föreslår Qwen3.5 9B eller 4B utifrån din hårdvara och laddar ner den till LM Studio.
7. **Anslut.** Wumin startar LM Studios lokala server och kontrollerar att assistenten svarar.

Därefter kommer en kort genomgång av programmet.

<!-- SCREENSHOT: docs/screenshots/setup.png — konfigurationen under steget Forge Neo -->

## Civitai API-nyckel

Civitai har startmodellerna och stilarnas LoRA, och många skapare tillåter bara nedladdning för inloggade användare.
Wumin använder din egen nyckel för att ladda ner dem, precis som din webbläsare skulle göra.

1. Logga in på [civitai.com](https://civitai.com) (kontot är gratis).
2. Öppna dina **Account settings**, sedan **Security & Apps**, och under **API Keys** väljer du **Add API key**.
3. Ge den ett namn, skapa den och kopiera den.
4. Klistra in den i Wumins konfiguration, eller senare under **Inställningar → Konton**.

Nyckeln sparas i Windows Autentiseringshanteraren, aldrig i en inställningsfil eller logg, och Wumin visar bara dess
fyra sista tecken. Du kan ta bort den i Inställningar när du vill. Att bläddra på Civitai i Wumin fungerar utan nyckel.

## LM Studio och promptassistenten

Promptassistenten är valfri men rekommenderas: den läser dina meningar och gör om dem till den taggbaserade engelska
prompt som bildmodellerna tränats på.

- **Modell:** Wumin föreslår **Qwen3.5 9B** (Q4_K_M, 5,6 GB) när grafikkortet har 7,5 GB eller mer och datorn 15 GB
  RAM eller mer, och annars **Qwen3.5 4B** (Q4_K_M, 2,7 GB). På ett RTX 4060 tog 9B-modellen cirka 5,4 s per
  beskrivning och 4B cirka 2,8 s ([mätningar](../LLM_HARDWARE_PROFILES.md)).
- **Minne:** Wumin laddar ur språkmodellen medan en bild målas, så båda får plats på ett grafikkort.
- **Server:** Wumin startar LM Studios lokala server när assistenten behövs. Om du startade servern själv låter Wumin
  den vara igång.

## Integritet och dina filer

Wumin har inget konto, ingen telemetri och ingen statistikinsamling. Det ansluter till internet bara för att ladda ner
det du väljer (Forge Neo, modeller, LoRA, förhandsbilder) och för att söka på Civitai och Hugging Face när du använder
Bibliotek eller Upptäck. Dina beskrivningar och bilder stannar på din dator.

| Vad | Var |
|---|---|
| Programmet | `%LOCALAPPDATA%\Wumin` |
| Inställningar, historik, profiler, nedladdningar, loggar och cacheminnen | `%LOCALAPPDATA%\com.wumin.desktop` |
| Dina bilder | `Bilder\Wumin` (`Pictures\Wumin`) |
| Forge Neo, dess modeller och LoRA (om Wumin installerade det) | `C:\Wumin\Forge-Neo`, eller mappen du valde |
| Assistentmodellen | LM Studios modellmapp |
| API-nycklar | Windows Autentiseringshanteraren |

Wumin och dess motor pratar bara med varandra via `127.0.0.1`, med en slumpmässig port och en ny token varje session.

## Uppdatera och avinstallera

- **Uppdatera:** kör en nyare `WuminSetup.exe`. Dina inställningar, din historik och dina bilder behålls.
- **Avinstallera:** Windows Inställningar → Appar → **Wumin**. Avinstallationen behåller dina data om du inte kryssar
  i ”delete app data”. Dina bilder i `Bilder\Wumin`, Forge Neo med modeller och LM Studio ligger separat och finns kvar
  tills du tar bort dem själv.

## Felsökning

| Problem | Vad du kan prova |
|---|---|
| ”Windows skyddade datorn” | Installationsprogrammet är ännu inte kodsignerat. Välj **Mer information → Kör ändå**. |
| Installationen av Forge Neo stannar | Kontrollera internetanslutningen och ledigt diskutrymme och välj **Fortsätt**. Den fortsätter där den stannade. |
| En nedladdning misslyckas med ”inloggning krävs” (401/403) | Lägg till eller kontrollera din Civitai-nyckel under **Inställningar → Konton**. |
| Första bilden tar lång tid utan procent | Forge laddar modellen och rapporterar inget förlopp under tiden (cirka 45 s på referensdatorn). |
| Promptassistenten svarar inte | Kontrollera att LM Studio är installerat och modellen nedladdad, öppna sedan **Inställningar → Konfiguration och genomgång** och kör steget Anslut igen. |
| Ansikten och händer är gråmarkerat | Forges tillägg ADetailer eller dess detektormodeller saknas. Välj **Lägg till Ansikten och händer** under alternativet (eller i installationen) så installerar Wumin dem. |
| En LoRA med filnamn på kinesiska, japanska eller med emoji misslyckas i en Forge du själv startat | Låt Wumin starta Forge, eller sätt `PYTHONIOENCODING=utf-8` innan du startar din egen. |
| Något annat | Se [kända problem](../KNOWN_ISSUES.md) (på engelska). Loggarna finns i `%LOCALAPPDATA%\com.wumin.desktop\logs`. |

## Rapportera fel och bidra

Felrapporter och pull requests är välkomna. Läs först [CONTRIBUTING.md](../../CONTRIBUTING.md) (på engelska): där står
vad en felrapport ska innehålla (Wumin-version, Windows-version, grafikkort, steg och relevanta loggrader utan
nycklar), hur du kör testerna och hur översättningarna fungerar. Använd GitHubs mallar för issues.

## Bygga från källkoden

Se [docs/BUILDING.md](../BUILDING.md) för att bygga `WuminSetup.exe` på Windows, och
[docs/DEVELOPMENT.md](../DEVELOPMENT.md) för motorn, dess lokala API och skrivbordsprogrammet (på engelska).

## Varför Wumin är fritt och öppen källkod

Jag använde Claude som ett verktyg för att bygga det här programmet. Jag är varken för eller emot AI; jag är för
konsumenten. Jag vill att företag ska äga ingenting och att användarna ska äga allt. Du ska inte behöva hyra din
kreativitet eller stängas ute från verktygen du behöver för att skapa. Projektet är öppen källkod för att makten hör
hemma hos dem som skapar.

<sub><i>Ansvarsfriskrivning: Projektet byggdes med hjälp av Claude (Anthropic) som programmeringsverktyg.</i></sub>

### Om att forka

Wumin är fritt och öppen källkod, och det är gjort för att byggas vidare på: forka det, ändra det, gör det till ditt.
Om du gör det, behåll den ursprungliga upphovsrättsnoteringen (`© 2026 Aden`) i koden, behåll namnet Wumin på det som
fortfarande är Wumin och låt erkännandet stå kvar. Jag gjorde det här för communityn, inte för att någon ska sätta sitt
eget namn på det och sälja tillbaka det till dig.

## Tack

Wumin bygger på andras arbete: Forge Neo av Haoming02 (byggt på lllyasviels Forge och AUTOMATIC1111:s Stable Diffusion
WebUI), LM Studio, modellen Anima av CircleStone Labs, WAI-Illustrious av WAI0731 (byggt på Illustrious XL av OnomaAI),
Qwen av Alibabas Qwen-team, Tauri, React och Python, och varje LoRA-skapare vars stil finns med här.

Licenser för komponenterna i installationsprogrammet: [docs/THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md) (på engelska).

## Licens

MIT. Se [LICENSE](../../LICENSE).

© 2026 Aden. All rights reserved.
