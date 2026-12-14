# VPM Tolkning · testversjon 0.2.0.dev8

Bruk den nye hurtigguiden når du har knappen **Søk og skjermbilder**.
Den viser import, søkevalg for alle fem kildene, bildeutsnitt og kontroll av vedlegg.
Se [oppsett for arbeidsgruppen](../sokevalg.md) for fellesmappe, versjoner,
trinn og kildetest som er lagt til etter at hurtigguiden ble laget.

- [Hurtigguide i PDF, seks sider](VPM_Hurtigguide.pdf)
- [Hurtigguide i nettleseren, alle bilder innebygd](VPM_Hurtigguide.html)
- [Detaljert søkegrunnlag og lokal utprøving](../sokevalg.md)

## Arkiv for tidligere versjon med manuelle X-valg

Dokumentene nedenfor beskriver eldre programvare. Trinn for filvalg, X og
skjulte rader er utgått i testversjonen.

Guiden forklarer arbeidsflyten fra Archer-eksport til pasientrapport med detaljerte
trinn, 22 unike skjermbilder, røde rammer og nummererte markeringer.

- [PDF: 41 sider med klikkbar innholdsfortegnelse](VPM_Tolkning_Brukerguide.pdf)
- [Nettleserversjon med bildeforstørring](VPM_Tolkning_Brukerguide.html)

Last ned HTML-filen og åpne den lokalt i en nettleser. GitHub viser HTML-kilden,
ikke den interaktive guiden. Alle bilder er innebygd i HTML-filen, og guiden kan
leses uten nettverk. PDF-lenken øverst fungerer når PDF-filen ligger i samme mappe.

## Omfang og versjon

Utgave 1.0, dokumentert 18. oktober 2026 mot appen i commit `dc32d9d`.
Guiden dekker Import, Excel-gjennomgang, X-valg, kildevalg og innlogging,
databasesøk, prioritert pasientkø, pause/stopp/gjenopptak, rapporter,
innstillinger, artefaktregler, logg og feilsøking.

Bildene bruker syntetiske demonstrasjonsdata. Aktive søketilstander er iscenesatt
i appens faktiske grensesnitt. Excel-bildene viser syntetiske filer laget av
appens rapportkode. Ingen eksterne databasesøk eller kliniske resultater er
verifisert som del av dokumentasjonsarbeidet.

## Vedlikehold

`guideinnhold.json` inneholder teksten per kapittel. `bilder/` inneholder de
annoterte skjermbildene. PDF og HTML er ferdige leveranser og må oppdateres sammen
med innholdsgrunnlaget når knapper, arkfaner eller arbeidsflyt endres.

Kontroller spesielt sidehenvisninger, nummermarkeringer, variantidentitet,
rapportnavn og at det ikke har kommet med pasient- eller kontoopplysninger.
Råbilder, arbeidsfiler og demonstrasjonsarbeidsbøker er ikke inkludert.
