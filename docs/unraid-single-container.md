# SpoorTracker Unraid single-container deployment

SpoorTracker kan op Unraid als een container draaien via `Dockerfile.unraid`.
Die image bevat:

- Nginx voor de SPA en reverse proxy
- de Vite productiebuild
- FastAPI/uvicorn op `127.0.0.1:8501`
- Nginx op de interne unprivileged poort `8080`
- persistente data onder `/data`

Alle processen draaien als de expliciete niet-rootgebruiker `spoortracker`
(standaard UID/GID `10001:10001`). De hostpoort blijft `1201`; de gewijzigde
interne poort heeft dus geen invloed op bookmarks, reverse proxies of API-routes.

## Standaard op Unraid

`scripts/unraid_redeploy.sh` bouwt en start de single-container DockerMan-vriendelijk zonder Compose-container:

```bash
docker build --no-cache -f Dockerfile.unraid -t spoortracker:unraid .
docker run --name spoortracker ...
```

De publieke webinterface blijft:

```text
http://<UNRAID-IP>:1201/
```

Unraid toont daarmee een container: `spoortracker`.

## Legacy split-mode

De oude twee-container opstelling blijft beschikbaar via het Compose-profiel `split`:

```bash
docker compose --profile split up -d spoortracker-backend spoortracker-frontend
```

Gebruik split-mode alleen voor lokale diagnose of als frontend en backend apart getest moeten worden.

## Standaard Unraid UI-template

De automatische deployment installeert standaard ook de Unraid DockerMan-template en het DockerMan-icoon. Start het script vanuit een vooraf gecontroleerde lokale checkout:

```bash
cd <spoortracker-checkout>
bash scripts/unraid_redeploy.sh
```

Dat script doet:

- na checkout-validatie `git fetch/reset` naar de ingestelde branch van een bestaande `origin`; het script weigert gewijzigde tracked bestanden en laat untracked runtimebestanden en back-ups ongemoeid
- `unraid/spoortracker-template.xml` installeren naar `/boot/config/plugins/dockerMan/templates-user/my-spoortracker.xml`
- `public/icon-512.png` installeren naar `/boot/config/plugins/dockerMan/images/spoortracker-icon.png`
- verplichte gemaskeerde DockerMan-velden vullen vanuit `<spoortracker-checkout>/.env`
- oude split-containers stoppen/verwijderen
- de oude Compose-container `spoortracker` vervangen
- bestaande data eenmalig migreren van de legacy Compose-volume naar de ingestelde datamap
- het admin-account in `auth.db` synchroniseren met `ADMIN_USERNAME`/`ADMIN_PASSWORD`
- de gevalideerde `/data`-bind-mount zonder symlink- of mount-traversal aan de ingestelde non-root UID/GID toewijzen
- `spoortracker` single-container image bouwen
- de bestaande container alleen na verificatie van een SpoorTracker ownership-label tijdelijk als rollback bewaren
- de nieuwe container starten, begrensd op gezonde status wachten en bij mislukking de vorige container herstellen
- de rollbackcontainer pas na een groene healthcheck verwijderen

Daarmee is de container standaard beschikbaar met template, icoon, poort, volume en env-vars in de Unraid Docker UI. De template gebruikt bewust dezelfde naam als de draaiende container (`spoortracker`), zodat DockerMan de template, het icoon en de editactie beter kan koppelen.
Secrets blijven buiten Git: alleen de geinstalleerde template op Unraid krijgt de actuele gemaskeerde waarden uit `.env`, zodat DockerMan `Apply` een volledige containerconfig heeft. DockerMan's `Mask=true` verbergt die waarden alleen in de UI; `/boot/config/plugins/dockerMan/templates-user/my-spoortracker.xml` bevat ze in platte tekst. Het deployscript beperkt dit bestand daarom tot de eigenaar (`0600`). Behandel `/boot/config` en eventuele flashback-ups als secret-bearing configuratie en beperk toegang en retentie overeenkomstig.
Het admin-wachtwoord wordt bij deployment bewust gelijkgetrokken met de Unraid-config, zodat een wijziging via DockerMan na een rebuild ook effectief bruikbaar is bij login.

Het script bevat geen repository-URL of LAN-adres. Gebruik een bestaande, vooraf gecontroleerde Git-checkout met `origin`; `SPOORTRACK_GIT_REMOTE` kan die bestaande remote expliciet vervangen. Het script valideert de exacte repositoryroot voordat het Git- of Dockeracties uitvoert, gebruikt geen brede `git clean` en wijzigt de globale Git-configuratie niet. Configureer `SPOORTRACK_DIR`, `SPOORTRACK_DATA_DIR_HOST`, `OLLAMA_BASE_URL` en `CORS_ORIGINS` voor de eigen host; de paden in de XML-template zijn alleen voorbeelden. Het script moet als `root` draaien om de Unraid bind-mount veilig voor te bereiden. `SPOORTRACK_RUNTIME_UID` en `SPOORTRACK_RUNTIME_GID` staan standaard op `10001`; wijzig beide alleen vóór een rebuild wanneer de host een andere vaste eigenaar vereist.

Oudere containers van vóór het ownership-label worden standaard niet verwijderd. Gebruik `SPOORTRACK_ALLOW_LEGACY_CONTAINER_REPLACEMENT=true` uitsluitend voor één gecontroleerde migratierun nadat naam, image en data-mount handmatig zijn geverifieerd; verwijder de vlag daarna weer. Een legacy Compose-volume wordt alleen naar een volledig lege doelmap gekopieerd en nooit met bestaande runtimebestanden samengevoegd.

De templatebron staat in:

```text
unraid/spoortracker-template.xml
```

Die template gebruikt dezelfde single-container image:

```text
spoortracker:unraid
```

En gebruikt het SpoorTracker app-icoon:

```text
/boot/config/plugins/dockerMan/images/spoortracker-icon.png
```

Je kunt template-installatie uitschakelen met:

```bash
SPOORTRACK_INSTALL_UNRAID_TEMPLATE=false bash scripts/unraid_redeploy.sh
```

Let op: kies bij voorkeur een beheerpad voor runtime-instellingen.

- Gebruik `scripts/unraid_redeploy.sh` voor automatische pull/rebuild vanuit de zelf ingestelde Git-remote.
- Gebruik de Unraid Docker UI om containerinstellingen handmatig te editen.
- Als je UI-instellingen wijzigt en daarna het deployscript draait, kan Compose die wijzigingen opnieuw overschrijven.
