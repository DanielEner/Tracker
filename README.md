# COLMAP Tracker

En Windows-app som gör en film till en 3D-trackad kamera, utan att du behöver köra några skript.

**Film → bildsekvens → COLMAP-tracking → färdig Blender-scen och/eller Maya-scen**

Arbetsflödet bygger på polyfjords
[batch_reconstruct.bat](https://gist.github.com/polyfjord/4ed7e8988bdb9674145f1c270440200d).
Blender-scenen skapas med tillägget
[Photogrammetry Importer](https://github.com/SBCV/Blender-Addon-Photogrammetry-Importer).

## Ladda ner

* **Färdig version:** under *Releases* till höger (`ColmapTracker-win64.zip`).
* **Senaste bygget:** fliken *Actions* → senaste körningen → *Artifacts* → `ColmapTracker-win64`.

Packa upp zip-filen var som helst och starta `ColmapTracker.exe`. Inget behöver installeras.
COLMAP, GLOMAP och FFmpeg följer med. Blender används om det finns installerat (version 3.2 eller senare).
Maya behövs inte för att skapa Maya-scenen.

## Använda

1. **Lägg till filmer …**: en eller flera filmer.
2. **Trimma …** (eller dubbelklicka på filmen): välj start och slut, så trackas bara den delen.
   Bildrutorna behåller sina nummer från filmen, så scenen ligger i fas med originalet.
3. Välj var resultatet ska sparas, och om du vill ha Blender- och/eller Maya-scen.
4. **Starta.**

Varje film får en egen mapp:

| Fil / mapp | Innehåll |
|---|---|
| `images\frame.000001.jpg …` | bildrutorna |
| `sparse\0\` | COLMAP-modellen (bin + txt) |
| `<film>.blend` | animerad kamera, filmen som bakgrund i kameran, punktmoln |
| `<film>.ma` | animerad kamera, image plane med bildsekvensen, punktmoln |
| `colmap_tracker.log` | hela loggen |

### Inställningar

| Inställning | Betydelse |
|---|---|
| Använd grafikkortet | Mycket snabbare med Nvidia-kort. Om GPU:n inte fungerar används processorn automatiskt. |
| Räta upp scenen automatiskt | Vänder scenen så att uppåt blir uppåt (Z i Blender, Y i Maya). Fungerar bäst när kameran panorerar lite. Utan panorering kan scenen luta lika mycket som kameran tittar upp eller ner. |
| Max bildstorlek | Lägre = snabbare men mindre exakt. 4096 är samma som i polyfjords skript. |
| Använd var N:e bildruta | Trackar färre bildrutor. Kameran interpoleras mellan dem. |
| Rekonstruktion | **GLOMAP** (standard) räknar ut hela kamerabanan på en gång och är ofta 10–100 gånger snabbare än **COLMAP**:s klassiska mapper, som lägger till en bildruta i taget. Om GLOMAP misslyckas används COLMAP automatiskt. |
| Matchningsöverlapp | Hur många närliggande bildrutor varje bildruta matchas mot (15 som i originalskriptet). |
| Gör om trackingen | Annars återanvänds en färdig tracking och bara scenerna skapas på nytt. |

## Bygga själv

Bygget sker automatiskt på GitHub (`.github/workflows/build.yml`) vid varje push till `main`.
Det testar också den färdiga appen på en kort testfilm. En tagg som `v1.0.0` skapar en release.

Lokalt på Windows (kräver Python 3.12, 7-Zip, git och GitHub CLI):

```powershell
powershell -ExecutionPolicy Bypass -File packaging\fetch_deps.ps1
powershell -ExecutionPolicy Bypass -File packaging\build.ps1
```

Under utveckling kan appen köras direkt med `python run_app.py`, eller från kommandoraden:

```
python -m colmap_tracker.cli film.mp4 -o utmapp [--start 120 --end 300] [--cpu] [--no-blender] [--no-maya]
```

## Licenser

Se [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
