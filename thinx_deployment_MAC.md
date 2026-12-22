# Deploying Thinx on macOS with Docker

The macOS counterpart of **thinx_deployment_Linux.md**. It is prepared on 2026-09-24 from that Linux
guide, changing only what actually differs, and updated on 2026-12-22 for the HTTPS entry point
(Caddy) and the keys the backend now requires; the stack, the **.env** variables, the ports and the
first login are identical on both systems. Every box can be pasted as it stands.

Two things about macOS shape the whole file:

- Docker does not run on macOS directly. Docker Desktop runs a Linux virtual machine, so the
  memory and disk that matter are the ones given to that virtual machine, not the ones the Mac has.
- On Apple Silicon the database image is emulated. **franzinc/agraph:v8.0.1** is published for
  **linux/amd64** only, which is why the compose file pins **platform: linux/amd64** for that
  service. It works through Rosetta, and it is slower than on Linux. The backend, the interface and
  Ollama all have native arm64 images and are unaffected.

## What the stack provides

| Service | Container | Reachable at | Purpose |
|---|---|---|---|
| Entry point | thinx_caddy | https://localhost | HTTPS, forwards to the two below |
| Web interface | vue_ui | through Caddy, https://localhost | What researchers use |
| API | flask_api | through Caddy, https://localhost/api | Flask backend |
| Database | agraph_db | Docker network only | AllegroGraph triple store |
| AI | ollama_service | Docker network only | Local model for the Smart Mapper |

Only Caddy is published, and it binds to **127.0.0.1** by default, so nothing is exposed to the
network until we decide it should be. See step 4.

---

## Step 1 - Install Docker Desktop

The Linux installer script does not work here, and there is no **systemctl**, **usermod** or
**newgrp** on macOS.

    brew install --cask docker-desktop || brew install --cask docker
    open -a Docker          # wait until the whale in the menu bar reports "running"
    docker --version && docker compose version

Without Homebrew, download Docker Desktop from docker.com and install it the usual way.

On Apple Silicon, Rosetta is needed for the database image:

    softwareupdate --install-rosetta --agree-to-license

Then open Docker Desktop, Settings, General, and switch on **Use Rosetta for x86_64/amd64
emulation**.

## Step 2 - Give the virtual machine enough memory, and check the ports

**free** and **ss** do not exist on macOS, and the Mac's own totals are not the limit that matters.

    sysctl -n hw.memsize | awk '{printf "Mac RAM:       %.0f GB\n", $1/1073741824}'
    docker info --format 'Docker VM RAM: {{.MemTotal}} bytes'
    df -h ~
    lsof -nP -iTCP:80,443 -sTCP:LISTEN || echo "Ports 80 and 443 free"

In Docker Desktop, Settings, Resources, set the memory to at least **8 GB** for the **no-ai**
profile and **16 GB** for the full profile with the AI model. Disk: about 5 GB for **no-ai** and
about 15 GB for the full profile, inside the virtual machine's disk image.

## Step 3 - Get the code

Set the BRANCH variable value with the GitHub branch name ("Agata", "Loes", "Emre", "Ali" - case
sensitive). Git comes with the Xcode command line tools.

    BRANCH=
    command -v git || xcode-select --install
    git clone -b $BRANCH https://github.com/amomen9/Thinx.git ~/thinx
    cd ~/thinx && git log -1 --oneline

The code goes in the home directory, not in **/opt**. Docker Desktop shares **/Users**,
**/Volumes**, **/private** and **/tmp** with its virtual machine and nothing else, and this stack
bind-mounts the project directory into the containers, so a checkout under **/opt** would fail to
mount unless that path is added by hand in Settings, Resources, File sharing.

The first line of that log should be the security hardening commit. If it says
**Update push_to_allegrograph.py** instead, the branch has not been pushed yet and the clone holds
upstream code: copy the working tree across instead of cloning, or push the branch first.

## Step 4 - Decide how the platform will be reached

**Path A (recommended - works best for local).** The platform is used on the Mac itself, or from
another machine through an SSH tunnel. Nothing is published to the network and no extra
configuration is needed: the default **THINX_BIND=127.0.0.1** already does this.

**Path B.** Other machines open it by the Mac's IP address. This exposes the interface and the API
to the local network, so it is only for a network we trust. The traffic is HTTPS, but with a
certificate from Caddy's own local CA, which every machine that opens the platform has to trust
(step 9). The address comes from:

    ipconfig getifaddr en0 || ipconfig getifaddr en1

Then three variables in **.env** have to change after step 5:

    THINX_BIND=0.0.0.0
    THINX_DOMAIN=192.168.1.50                  # the Mac's IP
    CORS_ORIGINS=https://192.168.1.50          # how the browser addresses it

Remote access also needs Remote Login switched on in System Settings, General, Sharing, if the SSH
tunnel of Path A is used from another machine.

The database and the AI service stay on the Docker network in both paths. There is no reason for
anything else to reach them directly.

## Step 5 - Create .env

**SECRET_KEY**, **CONNECTION_ENCRYPTION_KEY** and **AGRAPH_SUPER_PASSWORD** are required; the stack
refuses to start without them. **DATA_ENCRYPTION_KEY** and **ID_HMAC_KEY** are needed as soon as
data is uploaded, so they are generated here too. Only the Python standard library is used.

macOS ships BSD sed, which needs an explicit empty backup suffix after **-i**. The Linux form of
these lines fails here with "invalid command code".

    cd ~/thinx
    cp .env.example .env
    hexkey()    { python3 -c 'import secrets; print(secrets.token_hex(32))'; }
    fernetkey() { python3 -c 'import base64, os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())'; }
    sed -i '' "s|^SECRET_KEY=.*|SECRET_KEY=$(hexkey)|" .env
    sed -i '' "s|^CONNECTION_ENCRYPTION_KEY=.*|CONNECTION_ENCRYPTION_KEY=$(fernetkey)|" .env
    sed -i '' "s|^DATA_ENCRYPTION_KEY=.*|DATA_ENCRYPTION_KEY=$(fernetkey)|" .env
    sed -i '' "s|^ID_HMAC_KEY=.*|ID_HMAC_KEY=$(hexkey)|" .env
    sed -i '' "s|^AGRAPH_SUPER_PASSWORD=.*|AGRAPH_SUPER_PASSWORD=$(LC_ALL=C tr -dc 'A-Za-z0-9' </dev/urandom | head -c 24)|" .env
    sed -i '' "s|^OLLAMA_HOST=.*|OLLAMA_HOST=http://ollama:11434|" .env
    chmod 600 .env
    grep -E '^(COMPOSE_PROFILES|THINX_BIND|THINX_DOMAIN|CORS_ORIGINS|OLLAMA_HOST)=' .env
    echo "Database password: $(grep '^AGRAPH_SUPER_PASSWORD=' .env | cut -d= -f2)"

**OLLAMA_HOST** is set to a full URL because the AI mapper and the value review expect one. The
current **.env.example** already has it; the line stays so that a branch whose **.env.example**
still has the bare **ollama** is corrected too.

That database password has to be written down; it is typed into the interface once, in step 10. It
is applied when the database volume is first created, so changing it in **.env** later does not
change the database. **DATA_ENCRYPTION_KEY** must be kept as well: without it, the encrypted values
in the database cannot be read any more.

Set **COMPOSE_PROFILES=no-ai** in **.env** if the virtual machine has less than about 16 GB.
Everything works except the AI Smart Mapper.

## Step 6 - Build and start

    cd ~/thinx
    docker compose up -d --build        # the profile comes from COMPOSE_PROFILES in .env
    docker compose ps

The first build takes about 5 to 15 minutes: it installs the Python and Node dependencies. Docker
Desktop must be running before this, otherwise the commands fail with "Cannot connect to the Docker
daemon". **./start.sh** does the same: it takes the profile from **COMPOSE_PROFILES** in **.env** (an
argument such as **./start.sh no-ai** overrides it), refuses to start while a required key is empty
or still a placeholder, and prints the HTTPS address.

## Step 7 - Wait for startup and verify

    cd ~/thinx
    echo -n "Waiting"
    until curl -skf -o /dev/null https://localhost/api/health; do
      sleep 5; echo -n "."
    done; echo " up"

    curl -sk https://localhost/api/health; echo
    curl -sk https://localhost/api/session; echo      # setup_required: true on a fresh install
    curl -sk -o /dev/null -w "Frontend: HTTP %{http_code}\n" https://localhost/
    docker compose exec backend sh -c 'curl -s -o /dev/null -w "DB login: HTTP %{http_code} (200 = password OK)\n" -u "admin:$AGRAPH_SUPER_PASSWORD" http://allegrograph:10035/repositories'

    # The API is closed without a session, so this one SHOULD say 401:
    curl -sk -o /dev/null -w "Unauthenticated /api/connections: HTTP %{http_code} (401 expected)\n" \
      https://localhost/api/connections

    # HTTPS redirect, security headers, and the internal ports closed on the host:
    ./scripts/check_tls.sh

**-k** is there because the certificate comes from Caddy's own local CA, which the Mac does not
trust yet; step 9 changes that. The database check runs inside the backend container, because the
database is not published on the host. With **THINX_DOMAIN** set (Path B), use that IP instead of
**localhost**, and run **THINX_DOMAIN=192.168.1.50 ./scripts/check_tls.sh**. The database takes
longer to answer here than on Linux, because it is emulated. If the wait loop is still running after
about 5 minutes, press Ctrl+C and look at **docker compose logs --tail=50**.

## Step 8 - Pull the AI model (full profile only)

```shell
docker exec ollama_service ollama pull llama3     # ~4.7 GB, the model the API asks for by default

# Other models:
# Lighter:
# docker exec -it ollama_service ollama pull phi3

# Another Heavy model:
# docker exec -it ollama_service ollama pull phi4

# Get list of installed models:
docker exec ollama_service ollama list

```

Any other Ollama model works too; pull it here, then it can be picked in the interface.

**GPU (recommended).** Ollama should run where a local GPU is recognized: on the CPU the Smart
Mapper still works, but every mapping suggestion takes several times longer. A container on macOS
has no access to the Mac's GPU, so a model running in **ollama_service** uses the CPU only and is
noticeably slower than the same model on a machine where Ollama sees a GPU. On Apple Silicon the
recommended setup is therefore the native Ollama below, which uses the GPU through Metal. On an
Intel Mac, Ollama runs on the CPU either way, and a lighter model such as **phi3** is the answer.
The native Ollama:

    brew install ollama
    ollama serve            # leave running, or: brew services start ollama
    ollama pull llama3

To point the stack at it, set these two lines in **.env** (the backend reads **OLLAMA_HOST** from
there, so **docker-compose.yml** stays as it is) and apply them:

    COMPOSE_PROFILES=no-ai
    OLLAMA_HOST=http://host.docker.internal:11434

    docker stop ollama_service 2>/dev/null; docker compose up -d
    docker compose exec backend curl -s http://host.docker.internal:11434/api/tags

The last line should list the models of the native Ollama. Only local models belong here: Ollama can
also offer cloud models (names ending in **:cloud**), which send the prompt, and so column names and
sample values, off the Mac.

## Step 9 - Open the interface

- **Path A**, on the Mac itself: open https://localhost
- **Path A**, from another machine: run the tunnel below, keep it open, then browse to
  https://localhost:8443
- **Path B**: open https://mac-ip

The tunnel for the second case, run on the other machine and left open:

    ssh -N -L 8443:localhost:443 user@mac

The local port is **8443** and not 443, because ports below 1024 need root on a Linux laptop. The
interface calls the API on its own address, so no other port has to be tunnelled.

**The certificate.** The browser warns until Caddy's local CA is trusted. To trust it on the Mac:

    cd ~/thinx
    docker compose cp caddy:/data/caddy/pki/authorities/local/root.crt ./caddy-root.crt
    sudo security add-trusted-cert -d -r trustRoot -k /Library/Keychains/System.keychain caddy-root.crt

Safari and Chrome use the keychain at once; restart the browser if it was open. Firefox keeps its own
store unless **security.enterprise_roots.enabled** is on. Every other machine that opens the
platform needs the same **caddy-root.crt** imported (**thinx_deployment_Linux.md** and
**thinx_deployment_Windows.md**, step 9, show how on those systems).

**The database admin UI** is not published any more. To open it for a while, uncomment the
**127.0.0.1:10035:10035** port lines of the **allegrograph** service in **docker-compose.yml** and
run **docker compose up -d**; it is then at http://localhost:10035. A Mac has no reserved port
ranges, so a tunnel from another Mac or Linux machine can map 10035 straight through. From a Windows
machine that is not true: 10035 usually falls inside a range reserved for Hyper-V, so map it to
11035 (**-L 11035:localhost:10035**) and open http://localhost:11035. Comment the lines out again
afterwards.

Then, in the interface:

- **Register.** The first account created becomes the administrator. Minimum password length is 12.
   Set **ALLOW_REGISTRATION=false** in **.env** afterwards if only administrators should add accounts.

## Step 10 - Connect the interface to the database

- **Log in**, open the connection manager and add a connection

1. **Local connection**:

For local connection:

| Field | Value |
|---|---|
| Host | **allegrograph** (not localhost: the backend reaches the database over the Docker network) |
| Port | **10035** |
| Repository | **humantrafficking** |
| Username | **admin** |
| Password | the **AGRAPH_SUPER_PASSWORD** from step 5 |

2. **Remote connection**:

We'll get back to the remote connections later.

- For any connection, tick **Test connection before saving**, save, then activate the connection.
   The repository is created automatically on first connect.

## Step 11 (optional) - Load the HDS ontology

Run this after step 10, once the repository exists. It runs inside the backend container, which
sees the project folder as **/workspace** and the database by its Docker name.

    cd ~/thinx
    docker compose exec backend sh -c 'curl -s -w "HTTP %{http_code} (2xx = loaded)\n" -u "admin:$AGRAPH_SUPER_PASSWORD" \
      -H "Content-Type: text/turtle" --data-binary @/workspace/hds_cdm.ttl \
      http://allegrograph:10035/repositories/humantrafficking/statements'

For test data, upload the files in **Mock data/** through the workflow in the interface.

---

## Day-to-day commands

    cd ~/thinx
    docker compose logs -f backend      # services: allegrograph, ollama, backend, frontend, caddy
    docker compose stop                 # pause, keeps data
    docker compose start
    docker compose down                 # removes containers, keeps data
    # docker compose down -v            # DELETES all data, including the database, accounts and certificates

    # Update to the latest code on this branch
    git pull && docker compose up -d --build

    # Back up the database and the accounts and connections
    docker compose stop allegrograph backend
    for v in agraph_data_volume backend_data_volume; do
      docker run --rm -v $v:/data -v "$PWD":/backup alpine tar czf /backup/$v-$(date +%F).tgz -C /data .
    done
    docker compose start allegrograph backend

Back up **.env** as well, somewhere other than the Mac itself. Without **AGRAPH_SUPER_PASSWORD** a
restored database volume cannot be opened, and without **DATA_ENCRYPTION_KEY** its encrypted values
cannot be read. Quitting Docker Desktop stops every container, so the
stack has to be started again after a reboot or a logout.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| "Cannot connect to the Docker daemon" | Docker Desktop is not running. **open -a Docker** and wait for the whale icon. |
| sed reports "invalid command code" or "extra characters at the end of the command" | The Linux form of **sed -i** was used. BSD sed needs **sed -i ''**. Step 5. |
| "mounts denied" or an empty **/workspace** in the container | The checkout is outside the paths Docker Desktop shares. Move it under the home directory, or add the path in Settings, Resources, File sharing. Step 3. |
| The database container never becomes healthy on Apple Silicon | Rosetta is off, or the virtual machine has too little memory. Step 1 and step 2. |
| Everything is very slow | The database runs emulated on Apple Silicon and the AI model runs on the CPU. Give the virtual machine more memory, use a lighter model, or run Ollama natively. Step 8. |
| Compose exits with "Set SECRET_KEY in .env" or another "Set ... in .env" | **.env** is missing or incomplete. Step 5. |
| Caddy fails with "address already in use" on 80 or 443 | Another program holds the port; **lsof -nP -iTCP:80,443 -sTCP:LISTEN** shows which. Stop it. |
| The browser warns about the certificate | Caddy's local CA is not trusted yet. Step 9. |
| curl or the browser fails with a TLS error on https://localhost | **THINX_DOMAIN** is set to another name or IP (Path B); Caddy only answers for that one. Use it in the address. |
| Everything answers 401 in the browser | No session. Log in again; if it repeats, the browser's address is not in **CORS_ORIGINS**. Step 4. |
| "Network Error" in the interface | Same cause as above, or the backend is down. Recheck step 4, then **docker compose up -d** and **docker compose logs backend**. |
| "Blocked request. This host is not allowed" | The Vite dev server rejects host names it does not know, which happens with a real domain in **THINX_DOMAIN**. Use the IP address, or add the name to **server.allowedHosts** in **frontend/vite.config.js**. |
| Connection test fails in the interface | The host must be **allegrograph**, and the password the one from step 5. |
| AI features unavailable | Model not pulled (step 8), the profile is **no-ai** without a native Ollama, or **OLLAMA_HOST** is not a full URL. With native Ollama, check that **ollama serve** is running. |

---

## What differs from the Linux guide

Everything not listed here is identical, including the **.env** variables, the ports, the first
login, steps 6, 7, 10 and 11, and the day-to-day commands.

| Step | On Linux | On macOS |
|---|---|---|
| 1 | get.docker.com script, systemctl, usermod | Docker Desktop, plus Rosetta on Apple Silicon |
| 2 | free, ss, df on the host | sysctl and lsof, and the limits come from Docker Desktop's virtual machine |
| 3 | apt-get, clone into **/opt/thinx** | Xcode command line tools, clone into **~/thinx** because Docker Desktop only shares a few paths |
| 5 | **sed -i "s|...|"** | **sed -i '' "s|...|"** |
| 8 | Container, with the GPU through the NVIDIA Container Toolkit | CPU only in the container; native Ollama for Metal |
| 9 | CA added with **update-ca-certificates** | CA added with **security add-trusted-cert** |
| Database | Runs natively | Emulated amd64, so slower |

The appendix of **thinx_deployment_Linux.md** records what a deployment of upstream **main** needed before
branch "Ali" fixed it. That history applies to both systems and is not repeated here.
