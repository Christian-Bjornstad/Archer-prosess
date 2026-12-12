# Søk og skjermbilder i VPM Tolkning

Velg **Kilder og søk → Søk og skjermbilder**. Marker gjerne pasienten i
tabellen først. Denne pasientens varianter kommer først i listen. Det er
også to syntetiske eksempler, en enkel endring og en duplikasjon.
Bare knappen **Velg utsnitt i Edge** åpner nettleseren fra dette vinduet.

**Planlagt rekkefølge** lages av samme kode som arbeidskøen bruker. Det er
mulige forsøk for variantens tilgjengelige felt. Et treff kan avslutte søket
etter første navn. Innlogging, kvoter, tvetydige treff og tekniske feil kan
også stoppe videre forsøk. Utelatte rader kan inspiseres uten å bli sendt.

**Siste registrerte oppslag** gjelder valgt variant og kilde. Her finner du
registrerte søkestrenger eller OncoKB-adresser, status og detaljer der disse er
lagret. Se også filen og skjermbildet. En startet navigasjon bekrefter ikke
at nettstedet mottok søket. Det kan mangle historikk i gamle filer. En
ny kjøring av et uferdig oppslag kan erstatte siste forsøk.

## Les resultatet i tabellen

Tabellen viser hvor mange varianter som ga treff og hvor mange som ikke ga
treff per pasient og kilde. **Søker**, **Prøv igjen** og **Manuell vurdering**
kan stå sammen med registrerte treff. MTBP kan for eksempel ha funnet en
variant selv om bildet mangler. Sjekk status før du bruker vedlegget.

Åpne en kildecelle i tabellen og velg **Vis søk og skjermbilder** for å
sammenligne planen og siste registrerte oppslag. Den aktuelle kilden er valgt
og pasientens varianter står først. Dette endrer ikke avkryssingene for søk.
Bruk **Sjekk innlogging** for en samlet sjekk eller **Sjekk** under én kilde.
Oversikten viser hvilke kilder som mangler bekreftelse.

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

Valgene flytter eller legger til en godkjent søkemåte først. Hvis nødvendige
felt mangler, fortsetter VPM med tilgjengelige alternativer. Kun disse metodene
kan velges. Det finnes ingen plass for pasientnavn, fritekstsøk, egne nettadresser
eller skript. Se [NCBIs veiledning om søk i ClinVar](https://www.ncbi.nlm.nih.gov/clinvar/docs/help/)
og [Microsofts beskrivelse av Edge DevTools Protocol](https://learn.microsoft.com/en-us/microsoft-edge/devtools/protocol/).
Oppslag i appen går via Edge uten nye database-API-er.

## Justere utsnitt

1. Velg ClinVar eller OncoKB. Trykk **Velg utsnitt i Edge**. VPM åpner
   et fast eksempel, henholdsvis ClinVar-post 12374 eller OncoKB BRAF V600E.
   Om nødvendig fullfører du nettleserkontrollen selv. En kontrollside kan ikke
   brukes som eksempel. Forhåndsvisningen viser opptil de første 8000 pikslene
   av dokumentet i høyden.
2. I bildet i VPM markerer du én boks eller to ytterpunkter. Alt imellom tas
   med. Kontroller at både variant og relevant innhold synes. Listene under
   bildet lar deg velge en større boks hvis flere overlapper.
3. For flere bilder, trykk **+ Neste bilde** og marker neste utsnitt på samme
   side. Du kan velge ett til fem bilder per kilde. Avslutt med
   **Bruk utsnitt → Lagre valg**. Appen lagrer lokale kjennetegn for
   boksene. Den finner plasseringen på nytt ved hvert oppslag. Hvis en boks
   mangler, er tvetydig, har byttet rekkefølge eller flytter seg under opptaket,
   blir bildet markert som uferdig. En boks kan også få nytt innhold uten
   å bytte navn. Kontroller derfor bildet ved første bruk og etter sideendringer.
4. For å endre ett bilde velger du nummeret og åpner **Velg utsnitt i Edge**.
   Den gamle markeringen vises hvis boksene finnes. **Fjern** sletter bare
   det valgte bildet fra oppsettet. **+ Nytt bilde** legger til et utsnitt.
   Hvis ett av bildene svikter under et oppslag, må hele bildeserien for
   varianten hos denne kilden tas på nytt.
5. Velg **Standardutsnitt** for å fjerne alle bildevalgene for kilden eller
   **Tilbakestill kilden** for å nullstille begge variantgruppene og bildet.
   Trykk **Lagre valg**. Valgene gjelder brukerens fremtidige oppslag,
   også i andre analyser. Fullførte resultater blir stående.

Franklin har flere faner, COSMIC har et eget prøvefilter og MTBP må skille
variantrader i en felles rapport. Disse beholder automatiske bilder.
Endringer i innlogging, skjema og identitetskontroll krever fortsatt teknisk
oppfølging. Ikke kopier hele config.json mellom brukere. Den kan inneholde
kontoopplysninger og private filbaner.

## Lokal utprøving på Windows

Bruk et testmiljø med egen bruker, dedikert rapportmappe og konstruerte data.
Avklar bruk av eksterne kilder lokalt. Start med eksemplene i søkevinduet.

- Opprett en analyse fra TSV to ganger i to økter. Kontroller at første fil og bildemappe er intakte.
- Gjenåpne en kopi av en eldre testanalyse. Se at gamle utelatelser beholdes etter lagring. Nye arbeidsbøker mangler den gamle X-kolonnen og har forskjøvede råkolonner. Kontroller lokale makroer før bruk.
- Velg HGVSc først bare for DUP. Sammenlign plan og siste oppslag for begge variantgruppene. Sjekk innlogging, variant, referanse og bilder i hver kilde som brukes.
- Prøv et egendefinert bilde, tilbakestill og kontroller neste uferdige oppslag. Kontroller at et feiltreff eller manglende bilde ikke presenteres som komplett.
- Kontroller pasientvedlegg, lagring ved låst Excel-fil, stopp og gjenopptak. Testversjonen må vurderes lokalt før bruk i ordinær drift.
