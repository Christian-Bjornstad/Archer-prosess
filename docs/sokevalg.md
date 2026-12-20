# Søk og skjermbilder i VPM Tolkning

Velg **Kilder og søk → Søk og skjermbilder**. Marker gjerne pasienten i
tabellen først. Denne pasientens varianter kommer først i listen. Det er
også to syntetiske eksempler, en enkel endring og en duplikasjon.
Søkeplanen lages lokalt. **Rediger i Edge**, **Fra sidebilde** og
**Test oppsett** åpner et fast eksempel uten å sende den valgte TSV-raden.

**Planlagt rekkefølge** lages av samme kode som arbeidskøen bruker. Det er
mulige forsøk for variantens tilgjengelige felt. Et treff kan avslutte søket
etter første navn. Innlogging, kvoter, tvetydige treff og tekniske feil kan
også stoppe videre forsøk. Utelatte rader kan inspiseres uten å bli sendt.

**Siste registrerte oppslag** gjelder valgt variant og kilde. Her finner du
registrerte søkestrenger eller OncoKB-adresser, status og detaljer der disse er
lagret. Se også filen og skjermbildet. En startet navigasjon bekrefter ikke
at nettstedet mottok søket. Det kan mangle historikk i gamle filer. En
ny kjøring av et uferdig oppslag kan erstatte siste forsøk.

## Felles databaseoppsett

1. Åpne **Innstillinger → Referanselister → Felles databaseoppsett**.
   Velg en eksisterende mappe, eller skriv hele banen til en ny mappe.
   Bruk en egen plassering med tilgang for arbeidsgruppen. Velg **Lagre innstillinger**.
2. VPM oppretter manglende mapper og en undermappe som heter `VPM-oppsett`.
   Den første filen `00000001.json` er en kopi av gjeldende søkemetoder,
   bildeutsnitt, strukturkontroller, makrotrinn og valg for informasjonskapsler.
   Et eksisterende oppsett i mappen lastes inn. Velg samme overordnede mappe
   på de andre PC-ene. En ny tom mappe får en uavhengig historikk.
3. Endre og test valgene under **Kilder og søk → Søk og skjermbilder**.
   **Lagre for alle** skriver en ny versjon i fellesmappen. VPM henter
   endringer ved oppstart, før redigering, før kildetest og før søk.
   Pågående søk beholder sin versjon. Fullførte treff beholdes.
4. Velg **Versjoner** under Innstillinger for å hente tilbake et tidligere
   oppsett eller standardvalgene. Gjenoppretting lagres som en ny versjon
   når innholdet endres. Tøm mappefeltet og lagre for å gå tilbake til
   det personlige oppsettet.

Bruk samme VPM-versjon på alle maskinene og en mappe med felles filsystem
og fillåsing. Unngå separate synkroniserte kopier. Den som endrer oppsettet
må ha skrivetilgang. Hvis to brukere redigerer samtidig, avvises en lagring
som bygger på en utdatert versjon. Åpne søkevalgene på nytt for å se siste
endring. Ved brutt forbindelse fortsetter søk med siste lokale kopi.
Redigering av fellesoppsettet venter til mappen er tilgjengelig igjen.

Kontoinformasjon, Edge-profiler, pasientrader, rapporter og bilder følger
ikke med i oppsettet. Bruk bare faste navn fra nettsiden i trinnene. Teksten
du skriver i navnefeltet blir delt med alle som bruker mappen.

## Test alle kilder

Velg **Test alle kilder → Start test**. For å prøve én kilde, marker raden og
velg **Test valgt kilde**. De andre radene beholder resultatene. «18 bilder OK»
betyr at 18 bildefiler fra ett eksempeloppslag besto bildekontrollen.
VPM kontrollerer tilgangen i Edge.
Ved bekreftet tilgang gjør VPM et eksempeloppslag og kontrollerer bildene
i ClinVar, Franklin, OncoKB og COSMIC. Testen bruker faste eksempler med
TP53 og BRAF. Ingen rader fra den åpne analysen brukes. Midlertidige
testbilder slettes. Eksemplene kan belaste kvoten hos leverandøren.
MTBP får kun tilgangskontroll. Det opprettes ingen testrapport der.

## Les resultatet i tabellen

Kolonnen **Til søk** viser antallet varianter etter samme filtrering som i
søket. Bare inkluderte, automatiske utelatelser og tidligere X-valg påvirker
utvalget. Har pasienten fem rader hvorav to er artefakter, teller tre.

| Eksempel etter kjøring | Tolkning |
| --- | --- |
| Grønn 3/3 | Alle tre har treff og ferdig oppslag. |
| Gul 2/3 eller 1/3 | Noen av variantene har treff. Åpne detaljene for å finne de andre. |
| Gul 3/3 med varsel | Treff registrert, men eksempelvis et bilde mangler. |
| Rød 0/3 | Ingen bekreftede treff. Se etter feil, behov for manuell kontroll eller eksplisitt ingen treff. |
| Venter, søker, ikke valgt eller hoppet over | Disse statusene er ikke et ferdig søkeresultat. |

Farge beskriver oppslaget, aldri klinisk betydning. Vedlegg har egen status.
Under **Søk og skjermbilder** står variantgrunnlaget ved siden av det som
kunne leses fra kilden. Grunnlaget kan være en koordinat, endring, rapporttekst,
en adresse eller ID-er som står på siden. Eldre data kan mangle felt. Kontroller
selve kildeposten ved avvik. Ingen lagrede bilder vises i dette vinduet.

Åpne en kildecelle i tabellen og velg **Vis søk og skjermbilder** for å
sammenligne planen og siste registrerte oppslag. Den aktuelle kilden er valgt
og pasientens varianter står først. Dette endrer ikke avkryssingene for søk.
Bruk **Sjekk innlogging** for en samlet sjekk eller **Sjekk** under én kilde.
Oversikten viser hvilke kilder som mangler bekreftelse.

Klikk på en gul eller rød celle for å se hvilke varianter som mangler
fullstendig treff. Høyreklikk for å prøve manglende oppslag for bare den
pasienten og kilden. Velg kilden først. Dette kan også prøve «Ingen treff»
på nytt utenfor MTBP. **Skjul ferdige**, **Feil og mangler** og **Flest mangler**
endrer visningen. Avkryssinger og søkeutvalg gjelder fortsatt hele tabellen.
**Klar for vedlegg** betyr at alle valgte kilder har fullstendige treff i
utvalget. Kontroller innholdet før bruk.

Under søk vises antall behandlede oppslag og et anslag på tiden som gjenstår.
Hold pekeren over telleren for å se tidsbruk per kilde. Identiske, fullførte
oppslag med tilgjengelige bilder kan gjenbrukes i samme kjøring, unntatt MTBP.
Ved midlertidig avbrudd kan VPM prøve de berørte oppslagene på nytt én gang.
Ved manglende tilgang, brukt kvote eller gjentatte feil kan kilden settes på
pause. De andre kildene fortsetter. Sjekk innlogging og prøv uferdige på nytt.

Når Excel låser en fil ved bakgrunnslagring, forsøker VPM å lagre igjen
opptil tre ganger mens analysen er åpen. Hvis filen er endret i mellomtiden,
må du kontrollere den før manuell lagring. **Avansert → Lagre teknisk feillogg**
lager en JSON-fil med programversjon, kjent Edge-versjon, oppsettversjon og
tekniske feilkoder. Den inneholder ingen fritekst fra søk eller feilmeldinger.

## Standardrekkefølge

| Kilde | Vanlig førstevalg | Andre muligheter og detaljer |
| --- | --- | --- |
| ClinVar | Gen + enkel proteinendring. Ved ulik allellengde og lesbare baser kommer eksakt GRCh37-allelsøk først. | HGVSc, gen + cDNA ved indel eller manglende enkel proteinendring, deretter gen + kromosom + posisjon på GRCh37. VPM kontrollerer identitet etter søket. En åpnet post som avvises, vises med begrunnelse. Uten annet godkjent treff blir den markert for manuell vurdering. |
| Franklin | Gen og cDNA i somatisk hg19-modus | Posisjon og REF/ALT. HGVSc er reserve hvis disse mangler. Kan også velges først med transkript. |
| OncoKB | Gen og protein i somatisk visning | Genomisk HGVS med GRCh37. Når brukbar proteinendring mangler, kommer den genomiske adressen først hvis tilgjengelig. Gensiden bruker da cDNA. |
| COSMIC | COSM- eller COSV-ID i rekkefølgen fra TSV | Kan prioritere ID-type. Ingen oppslag uten gyldig ID. Ved flyttet ID kan GRCh38 brukes for å finne ny ID før GRCh37-kontroll. Samples filtreres på lymphoid. Gjenbrukte oppslag er merket. |
| MTBP | Foretrekker navn med transkript. Gen og endring kan brukes hvis nødvendig. | Rapport per variantsett, generert rapport-ID og valgt krefttype. Ved avvisning kan et alternativ brukes. VPM husker avviste transkriptsøk i kjøringen. Ny historikk viser navn ved registrerte klikk på innsending. Kontroller status ved usikker mottakelse. |

**DUP** velges fra `dup` i HGVSc, eventuelt HGVSp når HGVSc mangler,
eller fra typen DUP/duplication. Andre rader bruker **øvrige**. En lengre ALT
gjør i seg selv ikke en rad til en DUP. For eksempel kan en syntetisk rad med
`NM_999999.1:c.10dup` og allelene A/AA gi `17:1000:A:AA(GRCh37)` i ClinVar
og et navn med `ins` i et genomisk MTBP-søk. Navnene beregnes fra hvert sitt
felt. At de vises sammen er ingen bekreftelse på at innholdet er samsvarende.

Velg første søkemåte for hver kilde. For ClinVar og Franklin kan du også
velge **Deretter**. VPM prøver den andre metoden hvis det er behov for flere
forsøk. Resten av rekkefølgen følger standardoppsettet. Identiske søk
gjentas ikke. Hvis nødvendige
felt mangler, fortsetter VPM med tilgjengelige alternativer. Kun disse metodene
kan velges. Det finnes ingen plass for pasientnavn, fritekstsøk, egne nettadresser
eller skript. Se [NCBIs veiledning om søk i ClinVar](https://www.ncbi.nlm.nih.gov/clinvar/docs/help/)
og [Microsofts beskrivelse av Edge DevTools Protocol](https://learn.microsoft.com/en-us/microsoft-edge/devtools/protocol/).
Oppslag i appen går via Edge uten nye database-API-er.

## Husk et svar på en spørreundersøkelse

1. Velg **Søk og skjermbilder** og riktig kilde. Under **Spørreundersøkelse**
   velger du knappeteksten, for eksempel **No thanks**. Velg **Av** for å fjerne regelen.
2. Hvis spørsmålet er synlig i **Rediger i Edge**, kan du i stedet klikke
   på avvisningsknappen i **Utsnitt** før du endrer bilde 1. Velg **Husk**
   i panelet. Du kommer tilbake til VPM med uendrede bilder.
3. Velg **Prøv på øvelsesside**. Dette åpner en lokal test i Edge uten
   databaseoppslag. **Test oppsett** bruker kildens eksempelside. En test uten
   spørreundersøkelse bekrefter ikke at en fremtidig dialog blir gjenkjent.
4. Velg **Lagre valg**. Ved fellesoppsett må alle maskiner være oppdatert til
   minst 0.2.2 før gruppen deler en ny regel. Bruk **Test oppsett** og
   **Lagre for alle** og bekreft endringen.

Regelen brukes i ClinVar, COSMIC, OncoKB eller Franklin, avhengig av hvilken
kilde du valgte. VPM ser etter én synlig invitasjon og én entydig knapp før
bildeopptak. Hver kilde har ett valg. Hvis spørsmålet ligger i en innebygd
ramme eller bruker en annen knapp, må du kanskje lukke det selv. Ved redigering
kan du bruke **Pause** og **Fortsett** for et engangsvalg. Informasjonskapsler
har et eget valg. Regelen gjelder ikke reCAPTCHA.

## Kontrollere grafene i Franklin

Bruk standardoppsettet for å få med **Predictions** og **Population Frequencies**.
VPM ruller til hver graf og venter til tekst, plassering og søyler har vært
stabile i to sekunder. Enkeltverdier kan være grå. En helt grå prediksjonsgraf
uten tydelig melding om manglende data blir ikke godkjent. Hvis alle
frekvensene viser N/A, venter VPM på tolv sekunder med uendret visning.

Ved tidsavbrudd prøver VPM å åpne Assessment Tools én gang til for samme
variant. Hvis bildet fortsatt mangler, vises oppslaget som ufullstendig.
Kontroller varianten i Franklin før du bruker vedlegget.

## Kontrollere standardbildet i ClinVar

Velg **ClinVar → Test oppsett**. Hvis det er lagret egne bilder, prøver VPM
dem i stedet. Velg **Standardutsnitt** for å prøve standardbildet igjen.
Lagre bare hvis du vil beholde endringen.

Se etter hele variantnavnet og begge radene **Germline** og **Somatic** i
eksempelet med Variation ID 12374. Meldingen **NIH Websites Are Changing**
kan stå over navnet. VPM følger feltene og prøver opptil tre ganger på samme
side hvis innholdet flytter seg. Hvis en dialog fortsatt dekker utsnittet,
kontroller siden i Edge og kjør testen på nytt.

## Redigere bilder direkte i Edge

1. Sjekk innloggingen. Velg ClinVar, OncoKB, Franklin eller COSMIC og trykk
   **Rediger i Edge**. VPM bruker et fast eksempel (ClinVar 12374, OncoKB BRAF
   V600E, Franklin chr17-7578406-C-T eller COSMIC COSM476). Vanlige kvoter
   og tilgangskrav gjelder. Velg **Flytt** hvis panelet dekker en boks.
2. Velg **Fane eller felt** og klikk på en fane eller et felt som kan åpnes
   eller lukkes. VPM viser trinnet i panelet. Gjenta ved behov, opptil seks
   trinn per bilde. Vanlige lenker, skjemaer og tekstinntasting er ikke trinn.
3. Velg **Utsnitt**. Klikk på en boks, eller først på den øverste og så på
   den nederste boksen. Alt innenfor den grønne rammen kommer med.
   **Større felt** og **Mindre felt** bytter mellom overlappende bokser.
   **Angre** går ett utsnittsvalg tilbake på dette bildet. En oransje ramme
   betyr at området må justeres før det kan brukes.
4. Velg **+ Neste bilde** for flere utsnitt på samme side. VPM bruker
   trinnene i rekkefølge. En fane som åpnes før første bilde blir stående
   til den endres. Du kan velge opptil fem bilder. **Bruk** sender valgene
   til VPM. **Avbryt** forkaster hele den pågående redigeringen i Edge.
5. **Test oppsett** åpner eksempelet på nytt, utfører trinnene og prøver
   bildene. Etter en vellykket test med egne utsnitt vises bildene i VPM.
   Klikk på nummeret, velg **100 %** for full størrelse og **Endre i Edge**
   for å justere det valgte bildet. **Tilbake** beholder valget i VPM.
   **Vis testbilder** åpner bildene igjen frem til du endrer oppsettet eller
   bytter kilde. Bildene beholdes bare i minnet etter testen.
   Test hele serien på nytt etter endringer. Velg **Lagre valg**.
   Ved fellesoppsett heter knappen **Lagre for alle**. Endrede egne utsnitt,
   trinn og aktive valg for informasjonskapsler må testes i samme vindu før
   deling. Bekreft endringene for å lagre en ny versjon. Valgene brukes ved neste uferdige oppslag.
   Kontroller første vedlegg. Et godkjent testbilde bekrefter ikke at
   alt relevant innhold er med på alle variantsider.

Hvis en dialog dekker nettsiden under redigering, velg **Pause**, lukk
dialogen på nettsiden og velg **Fortsett**. Klikk i pausen blir ikke lagret.
Hold deg på samme side. Bruk valget for informasjonskapsler for gjentatte bannere.

Hvis ClinVar viser reCAPTCHA når du åpner eksempelet, fullfør kontrollen i
samme Edge-fane eller avbryt testen. Dette gjelder redigering, sidebilde og test av oppsett.

Velg et lagret bilde og **Trinn**. Dra trinnene i ønsket rekkefølge eller
bruk pilene. Velg **Åpne**, **Lukk**, **Fane** eller **Vent på** og skriv
navnet slik det står på nettsiden. Velg **Oppdater** eller **Legg til**.
**Hvis synlig** hopper over et felt som mangler. Flere like knapper stopper
fortsatt trinnet. **Av** beholder trinnet uten å kjøre det. **Test trinn**
kjører eksempelet frem til og med markert trinn. Velg **Bruk trinn**, test
hele oppsettet og lagre.

For å bytte ett utsnitt velger du bildenummeret og **Rediger i Edge**.
**Fjern trinn** sletter handlingene for dette bildet. **Fjern** sletter
selve bildevalget og handlingene. Test serien etter endringer, særlig når
senere bilder er avhengige av tidligere trinn. **Standardutsnitt** fjerner
alle egne bilder og trinn. **Tilbakestill kilden** nullstiller også søkevalg
og regelen for informasjonskapsler.

**Fra sidebilde** er et alternativ for oppsett uten egne trinn. VPM viser
et stillbilde av de første 8000 pikslene i høyden på eksempelsiden.
Lagrede pasientbilder vises aldri i redigeringen.

### Informasjonskapsler

Velg **Avvis valgfrie informasjonskapsler** for ekstra kontroll på kilden.
Du kan gjøre det i VPM selv om banneret allerede er borte. VPM ser etter en
entydig avvisningsknapp og kan åpne kjente menyvalg for innstillinger først.
Uten banner går oppslaget videre. Hvis et gjenkjent banner ikke kan avvises,
må det avklares i Edge. Innebygde rammer, uvanlige knapper eller andre språk
kan kreve manuell håndtering. Et valg gjort på nettstedet kan huskes av Edge
selv om redigeringen avbrytes. VPM endrer ikke tidligere lagrede samtykker.

**Franklin** bruker klassifiseringssiden. Egne utsnitt erstatter også de
automatiske bildene fra andre faner, inkludert Assessment Tools. Velg
standardoppsettet hvis dere trenger hele serien. **COSMIC** beholder
lymphoid-filteret før opptak. Egne utsnitt erstatter alle tre standardbildene.
**MTBP** bruker fortsatt automatisk utsnitt av riktig rad i en felles rapport.

## Endret nettside

Ved opptak sjekkes valgte bokser før og etter skjermbildet. Nye oppsett
sammenligner også blant annet elementtype, rolle og innholdstyper med
eksempelet. Ren flytting mellom oppslag er tillatt. Ved **Sjekk nettsiden**
åpner du detaljene, velger utsnittet på nytt og prøver uferdige oppslag igjen.
Dette er en kontroll ved bruk. Den oppdager ikke alle endringer i innhold,
innlogging, skjemaer eller knapper. Slike endringer kan kreve teknisk hjelp.
Åpne og bekreft gamle utsnitt på nytt for å lagre strukturkontrollen.

## Dele et kontrollert oppsett

1. Prøv oppsettet med syntetiske data. Velg **Eksporter oppsett** for å
   lagre de viste valgene som JSON. Filen inneholder søkemetoder, valgte
   bokser, kontrollverdier for strukturen, visningstrinn og valg for
   informasjonskapsler. Den inkluderer ikke
   TSV-rader, resultater, bilder, kontoopplysninger eller filbaner.
2. Del filen på godkjent område. Ikke del config.json eller Edge-profilen.
   VPM kontrollerer filformatet, men bekrefter ikke avsender eller godkjenning.
3. Mottakeren kan eksportere sitt gamle oppsett først. **Importer oppsett**
   viser hva som vil erstatte valgene for alle kildene. Kontroller avsender,
   kilder og bilder. Eldre oppsettsfiler har ingen egne trinn. Kjør
   **Test oppsett** for hver endret kilde. **Lagre valg** aktiverer oppsettet
   lokalt. **Lagre for alle** deler det importerte oppsettet i aktiv fellesmappe.
   Lukk uten lagring for å forkaste endringen.

## Lokal utprøving på Windows

Bruk et testmiljø med egen bruker, dedikert rapportmappe og konstruerte data.
Avklar bruk av eksterne kilder lokalt. Start med eksemplene i søkevinduet.

- Opprett en analyse fra TSV to ganger i to økter. Kontroller at første fil og bildemappe er intakte.
- Gjenåpne en kopi av en eldre testanalyse. Se at gamle utelatelser beholdes etter lagring. Nye arbeidsbøker mangler den gamle X-kolonnen og har forskjøvede råkolonner. Kontroller lokale makroer før bruk.
- Velg HGVSc først bare for DUP. Sammenlign plan og siste oppslag for begge variantgruppene. Sjekk innlogging, variant, referanse og bilder i hver kilde som brukes.
- Prøv et egendefinert bilde, tilbakestill og kontroller neste uferdige oppslag. Kontroller at et feiltreff eller manglende bilde ikke presenteres som komplett.
- Kontroller pasientvedlegg, lagring ved låst Excel-fil, stopp og gjenopptak. Testversjonen må vurderes lokalt før bruk i ordinær drift.

## Bekreftelse ved ClinVar-søk

1. Før søk kan du velge **Sjekk innlogging**, **Sjekk** under ClinVar eller
   **Test alle kilder → Start test**. Ved **Bekreft i Edge** fullfører du
   kontrollen i fanen som VPM åpner. En godkjent test gjelder der og da.
2. Hvis VPM gjenkjenner reCAPTCHA i sidetittelen under søket, utsettes
   oppslaget og resten av ClinVar-køen med en gang. Andre kilder fortsetter.
3. Når søket er ferdig, viser VPM antall utsatte oppslag. Velg
   **Åpne Edge og fortsett**. Fullfør kontrollen hvis den vises.
   VPM forsøker bare de utsatte ClinVar-oppslagene fra denne kjøringen.
   En ny kontroll senere i køen gir et nytt varsel ved slutten av søket.
4. Velg **Senere** for å avslutte uten nye oppslag. Eventuelle bestilte
   vedlegg lages da med tilgjengelige resultater. Velg ClinVar og samme
   pasienter når du starter ventende søk senere. Lag vedleggene på nytt
   hvis du trenger de nye treffene.
