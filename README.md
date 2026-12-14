<p align="center">
  <img src="src/archer_processor/assets/vpm-tolkning-icon.png" alt="VPM Tolkning" width="104" height="104">
</p>

# VPM Tolkning

VPM Tolkning er en Windows-app for gjennomgang av somatiske varianter fra
Archer Analysis. Appen samler variantutvalg, databasesøk, dokumentasjon og
Excel-vedlegg i én arbeidsflyt. Archer-eksporter fra v6 og v7 støttes.

![Arbeidsflaten med syntetiske demonstrasjonsdata](docs/assets/vpm-tolkning-evidence.png)

Appen er et tolkningsverktøy. Funn, variantidentitet, referanselister og rapporter
må kontrolleres av kvalifisert personell før klinisk bruk.

- [Hurtigguide for testversjonen med PDF og nettleserversjon](docs/brukerguide/README.md)
- [Felles databaseoppsett, trinn og kildetest](docs/sokevalg.md)
- [Redigerbare artefakt- og WHO-lister](reference_lists/README.md)
- [Lagring, innlogging og feilsøking](docs/drift.md)

## Krav og installasjon

Denne grenen er en testversjon. Prøv den i et eget testmiljø med syntetiske data.
Innstillinger og Edge-profiler tilhører Windows-brukeren og deles mellom installasjoner.
Velg en egen rapportmappe for testen. Bruk kopier hvis du tester gjenåpning.


Du trenger Windows, Python 3.11 eller nyere, Microsoft Edge og tilgang til
databasene du vil bruke. Excel brukes til manuell gjennomgang av arbeidsbøkene.
Innlogging og tilgang hos den enkelte dataleverandøren må ordnes separat.

Pakken installeres i et eget Python-miljø. Fra mappen der du har lastet ned
wheel-filen for versjonen du skal bruke:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install .\archer_prosess-0.2.0.dev9-py3-none-any.whl
.\.venv\Scripts\vpm-tolkning.exe
```

Installasjonen henter også Python-avhengighetene og trenger derfor nettverk
eller et lokalt pakkelager. Dette er en Python-distribusjon; en separat
Windows-installer følger ikke med. Ved installasjon fra kildekode, se
[utviklingsveiledningen](CONTRIBUTING.md).

## Arbeidsflyt

1. Velg **Ny analyse · TSV** og kontroller sekvenseringsdatoen. **Opprett analyse**
   lager Excel-filen i **Innstillinger → Referanselister → Rapportmappe**.
   Hvis navnet eller bildemappen finnes, velger appen et nytt nummer.
2. Velg **Til kilder og søk**. Du kan åpne Excel for kontroll, men lukk filen før søket.
   Nye arbeidsbøker har ingen X-kolonne for søk. Ved gjenåpning beholdes tidligere
   utelatelser. Automatiske filtre og valget **Bare inkluderte** gjelder fortsatt.
3. Bruk **Søk og skjermbilder** for å se mulige søk og siste lagrede forsøk
   for en variant. Velg første søk per kilde for DUP eller øvrige varianter.
   For ClinVar og Franklin kan du også velge andre søk.
   For ClinVar, OncoKB, Franklin og COSMIC kan du velge ett til fem utsnitt
   på en fast eksempelside. Med **Rediger i Edge** kan du også åpne faner og
   felt før bildet tas. Velg **Test oppsett** og **Lagre valg**. Oppsettet kan deles.
   Kolonnen **Til søk** viser antallet etter filtrering. Grønt betyr alle treff
   og fullført, gult betyr delvis eller mangelfullt, rødt betyr null treff.
   Les også status ved tekniske feil.
   [Slik fungerer søk og bildeutsnitt](docs/sokevalg.md).
4. Velg kilder og kontroller innloggingen. Start søket. Med avkryssede pasienter
   behandles disse først og vedlegg lages etter lagring. Uten avkryssing
   fortsetter søket med uferdige oppslag for alle pasienter.
5. Kontroller resultatene og bildene. **Vedlegg for …** lager vedlegg manuelt
   for avkryssede pasienter, eller for alle hvis ingen er avkrysset.

Avkryssing bestemmer arbeidsomfanget; markering av en rad bestemmer hvilken
pasient som vises i **Detaljer**. Vedlegg lagres i `VEDLEGG_APP` ved siden av
arbeidsboken som `<DIT>_VPM_Tolkning_APP.xlsx`.

**Pause** stanser ved neste trygge søkepunkt. **Fortsett** fortsetter køen.
**Stopp** beholder ferdige resultater og forsøker å lagre dem. En tidligere
analyse kan gjenåpnes fra den behandlede Excel-filen.

## Kilder og resultater

Appen søker i MTBP, Franklin, ClinVar, OncoKB og COSMIC. Nettlesersøk bruker
appens egne Edge-profiler. Edge åpnes synlig som standard. Velg **Innstillinger → Avansert**
for å starte automatiske oppslag minimert. Velg dette på nytt ved oppgradering fra dev5.
Manuell innlogging og bilderedigering åpnes synlig.

Se [oppdaterings- og testplan for dev6](docs/testplan-dev6.md).

Treffstatus og lagringsstatus vises hver for seg. Hvis Excel-filen er låst,
kan et mottatt resultat fortsatt vises i appen. Lukk filen og bruk
**Prøv ventende lagring igjen** for å fullføre lagringen. En feil eller et
uferdig søk skal ikke tolkes som «ingen treff».

Hvis en COSMIC-ID er flyttet, kan appen bruke GRCh38 som reserve for å finne
ny ID. Varianten må deretter bekreftes i GRCh37 før resultatet godtas.
ID-overgangen merkes **endret cosmic id** i Excel og evidensdataene.

Kildenes nettsider kan endres. Kontroller derfor at dokumentasjonen gjelder
rett variant og riktig genomreferanse, også når et oppslag er fullført.

## Innstillinger og data

Under **Innstillinger** velger du referanselister, utmappe, kontoer, Edge-profiler
og søketempo. En valgt referansefil erstatter den tilsvarende innebygde listen.
Se [formatkravene for referanselistene](reference_lists/README.md) før endring.

Pasientfiler, logger, skjermbilder og nettleserprofiler er lokale arbeidsdata og
skal oppbevares i egnede områder med tilgangskontroll. Ikke del arbeidsmappen
som en programdistribusjon. Se [driftsveiledningen](docs/drift.md) for hvor data
lagres og hva databasesøk sender ut.

## Bidrag og lisens

Feilrettinger og forbedringer er velkomne. Bruk syntetiske data i feilrapporter,
skjermbilder og tester. Se [CONTRIBUTING.md](CONTRIBUTING.md) for tester og bygging.

Prosjektet er lisensiert under **GNU GPL versjon 3**;
se [LICENSE](LICENSE). Når du distribuerer en endret versjon, må mottakerne få
tilgang til den tilhørende kildekoden under GPLv3. Lisensen tillater også salg
og krever ikke publisering av private endringer eller varsling til opphavspersonen.
Vi setter pris på at forbedringer foreslås tilbake til prosjektet.

Eksterne biblioteker og data har egne vilkår;
se [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
