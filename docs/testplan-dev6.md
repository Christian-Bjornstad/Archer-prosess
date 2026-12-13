# VPM 0.2.0.dev6 – oppdatering og test

## Funn i dev5

«Logg inn» viste grønt for OncoKB. «Sjekk» rett etterpå ga «Ikke bekreftet». Det faste BRAF-eksempelet åpnet med «Variant Overview». En åpen variantside alene bekrefter ikke tilgang til alle felt.

Innloggingen godtok tidligere en adresse uten /login. Kildetesten krevde synlig utlogging. [OncoKBs navigasjon](https://github.com/oncokb/oncokb-public/blob/master/src/main/webapp/app/components/Header.tsx) viser kontomenyen til innloggede brukere i bred visning. [Menyen](https://github.com/oncokb/oncokb-public/blob/master/src/main/webapp/app/pages/menus/account.tsx) inneholder utlogging. Derfor kan en lukket meny forklare avviket. Vi har ikke bekreftet hvilken meny som var synlig da kontrollen avsluttet på jobb-PC-en.

Edge åpnet nærmest helt utenfor skjermen også etter at minimering var slått av. Eldre oppstartskode plasserte minimerte vinduer ved koordinatene −32000, −32000.

## Endringer i dev6

- Innlogging, kildetest og oppslag bruker samme kontroll av OncoKB. Synlig kontomeny eller utlogging på riktig nettsted kan bekrefte økten. Feilside, uvedkommende adresse eller omdirigering alene skal ikke gi grønt.
- Edge starter ved 24, 24. Ved oppgradering er minimering av. Brukere som tidligere ønsket minimering, må krysse av én gang til. Manuell innlogging og bilderedigering skal åpne synlig.
- Redigering, sidebilde og testbilder tilpasses tilgjengelig skjermplass.

## Prøve på én vanlig Windows-PC

Bruk samme Edge-profil som før, egen testmappe og faste eksempeloppslag. Noter programversjon, skjermskalering, resultat og tidspunkt uten pasientdata eller kontodetaljer. Eksempeloppslag kan bruke kvote.

| Rekkefølge | Prøve | Godkjent når |
| --- | --- | --- |
| 1 | Installer dev6 i testmiljøet og åpne Innstillinger → Avansert. | Minimering er av. Andre innstillinger er bevart. |
| 2 | Velg «Logg inn» for OncoKB. Kjør «Sjekk» to ganger. | Synlig Edge. Samme status ved uendret økt. Ved avvik, noter om kontomeny, innloggingsfelt eller en feilmelding var synlig. |
| 3 | Test alle kilder → marker OncoKB → Test valgt kilde. | Tilgang, oppslag og bildekontroll rapporteres separat. Bekreft BRAF V600E på eksempelsiden og kontroller at relevant innhold vises. |
| 4 | Slå på minimering, lagre og åpne VPM på nytt. Kjør en kildetest, deretter Rediger i Edge. | Automatisk søk starter minimert. Redigering åpner synlig. Slå av minimering igjen og kontroller at valget huskes. |
| 5 | Lag to ClinVar-bilder og endre kun nr. 2. Test med «Vent på Variant Details» og avvisning av valgfrie informasjonskapsler. | To riktige bilder, uendret første bilde, tilgjengelige knapper og lesbart variantnavn. Test faktisk banner separat hvis det ikke dukker opp. |
| 6 | Lagre personlig, start appen på nytt og kontroller bilder og trinn. Gjenopprett opprinnelig oppsett. | Ingen endring i fellesoppsettet. |
| 7 | Først etter godkjente enkeltprøver, test utvalg på inntil fem pasienter i godkjent arbeidsflyt. | Bare valgte rader og kilder kjøres. Tell inkluderte varianter per pasient og sammenlign med tabell og vedlegg. |

## Ved avvik og videre arbeid

Stopp ved feil variant, feil bilde eller falsk grønn status. Behold tidligere arbeidsbøker. Gå tilbake til dev5 i testmiljøet ved regresjon og kontroller visningsvalget. Ikke del nye bildeoppsett før de er verifisert.

Ved fortsatt ukjent OncoKB-status må neste undersøkelse skille mellom smal mobilmeny, innloggingskrav, forsinket lasting og manglende kontomeny. Prioriter deretter varsel om avkortet variantnavn i ClinVar og test av felles versjonshistorikk mellom to arbeidsplasser.
