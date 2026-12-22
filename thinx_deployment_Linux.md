# Deploying Thinx on a Linux machine with Docker

Step-by-step deployment. I wrote this on 2026-09-18 for upstream **main** (commit 0b4cd0d) and
updated it on 2026-09-20 for this branch, and on 2026-12-22 for the HTTPS entry point (Caddy) and
the keys the backend now requires. Every box can be pasted as it stands.

Branch "Ali" fixes most of the traps we had to work around the first time. I have kept the steps
that are no longer needed at the end of this file, under **Appendix**, so the history of what was
wrong is not lost.

## What the stack provides

| Service       | Container      | Reachable at                         | Purpose                          |
| ------------- | -------------- | ------------------------------------ | -------------------------------- |
| Entry point   | thinx_caddy    | https://localhost                    | HTTPS, forwards to the two below |
| Web interface | vue_ui         | through Caddy, https://localhost     | What researchers use             |
| API           | flask_api      | through Caddy, https://localhost/api | Flask backend                    |
| Database      | agraph_db      | Docker network only                  | AllegroGraph triple store        |
| AI            | ollama_service | Docker network only                  | Local model for the Smart Mapper |

Only Caddy is published, and it binds to **127.0.0.1** by default, so nothing is exposed to the
network until we decide it should be. See step 4.

---

## Step 1 - Install Docker (skip if both commands already print a version)

    docker --version && docker compose version

    curl -fsSL https://get.docker.com -o get-docker.sh
    sudo sh get-docker.sh && exit 0
    sudo usermod -aG docker $USER
    sudo systemctl enable --now docker
    newgrp docker
    docker run --rm hello-world

## Step 2 - Check resources and ports

    free -h    # no-ai: 4 GB RAM minimum | full (with AI): 16 GB recommended
    df -h /    # no-ai: ~5 GB free       | full: ~15 GB free
    sudo ss -tlnp | grep -E ':(80|443)\b' || echo "Ports 80 and 443 free"

## Step 3 - Get the code

Set the BRANCH variable value with your GitHub branch name ("Agata", "Loes", "Emre", "Ali" - case sensitive)

    BRANCH=
	command -v git || sudo apt-get install -y git
    sudo mkdir -p /opt/thinx && sudo chown $USER:$USER /opt/thinx
    git clone -b $BRANCH https://github.com/amomen9/Thinx.git /opt/thinx
    cd /opt/thinx && git log -1 --oneline

The first line of that log should be the security hardening commit. If it says
**Update push_to_allegrograph.py** instead, the branch has not been pushed yet and the clone holds
upstream code: copy the working tree across instead of cloning, or push the branch first.

## Step 4 - Decide how the platform will be reached

**Path A (recommended - works best for local).** The platform is used on the machine itself, or from a laptop through an
SSH tunnel. Nothing is published to the network and no extra configuration is needed: the default
**THINX_BIND=127.0.0.1** already does this.

**Path B.** Other machines open it by the server's IP address. This exposes the interface and the API
to the local network, so it is only for a network we trust. The traffic is HTTPS, but with a
certificate from Caddy's own local CA, which every machine that opens the platform has to trust
(step 9). Three variables in **.env** have to change after step 5:

    THINX_BIND=0.0.0.0
    THINX_DOMAIN=192.168.1.50                  # the server's IP
    CORS_ORIGINS=https://192.168.1.50          # how the browser addresses it

With a real domain name that points at the server, **THINX_DOMAIN** is that name, **CORS_ORIGINS**
is **https://** followed by it, and **THINX_TLS** is an e-mail address: Caddy then gets a Let's
Encrypt certificate that browsers trust as it is.

The database and the AI service stay on the Docker network in both paths. There is no reason for
anything else to reach them directly.

## Step 5 - Create .env

**SECRET_KEY**, **CONNECTION_ENCRYPTION_KEY** and **AGRAPH_SUPER_PASSWORD** are required; the stack
refuses to start without them. **DATA_ENCRYPTION_KEY** and **ID_HMAC_KEY** are needed as soon as
data is uploaded, so they are generated here too. Only the Python standard library is used.

    cd /opt/thinx
    cp .env.example .env
    hexkey()    { python3 -c 'import secrets; print(secrets.token_hex(32))'; }
    fernetkey() { python3 -c 'import base64, os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())'; }
    sed -i "s|^SECRET_KEY=.*|SECRET_KEY=$(hexkey)|" .env
    sed -i "s|^CONNECTION_ENCRYPTION_KEY=.*|CONNECTION_ENCRYPTION_KEY=$(fernetkey)|" .env
    sed -i "s|^DATA_ENCRYPTION_KEY=.*|DATA_ENCRYPTION_KEY=$(fernetkey)|" .env
    sed -i "s|^ID_HMAC_KEY=.*|ID_HMAC_KEY=$(hexkey)|" .env
    sed -i "s|^AGRAPH_SUPER_PASSWORD=.*|AGRAPH_SUPER_PASSWORD=$(tr -dc 'A-Za-z0-9' </dev/urandom | head -c 24)|" .env
    sed -i "s|^OLLAMA_HOST=.*|OLLAMA_HOST=http://ollama:11434|" .env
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

Set **COMPOSE_PROFILES=no-ai** in **.env** if the machine has less than about 16 GB of RAM. Everything
works except the AI Smart Mapper.

## Step 6 - Build and start

    cd /opt/thinx
    docker compose up -d --build        # the profile comes from COMPOSE_PROFILES in .env
    docker compose ps

The first build takes about 5 to 15 minutes: it installs the Python and Node dependencies.
**./start.sh** does the same: it takes the profile from **COMPOSE_PROFILES** in **.env** (an argument
such as **./start.sh no-ai** overrides it), refuses to start while a required key is empty or still
a placeholder, and prints the HTTPS address.

## Step 7 - Wait for startup and verify

    cd /opt/thinx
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

**-k** is there because the certificate comes from Caddy's own local CA, which the machine does not
trust yet; step 9 changes that. The database check runs inside the backend container, because the
database is not published on the host. With **THINX_DOMAIN** set (Path B), use that name or IP
instead of **localhost**, and run **THINX_DOMAIN=192.168.1.50 ./scripts/check_tls.sh**. If the wait
loop is still running after about 5 minutes, press Ctrl+C and look at
**docker compose logs --tail=50**.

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

Any other Ollama model works too; pull it here, then you can pick it in the interface.

**GPU (recommended when the machine has a dedicated GPU).** Ollama should run where a local GPU is
recognized: on the CPU the Smart Mapper still works, but every mapping suggestion takes several
times longer. The **ollama** service in **docker-compose.yml** reserves no GPU, so by default the
container uses the CPU even on a machine that has one.

- **NVIDIA GPU on this machine.** With the NVIDIA driver installed (**nvidia-smi** shows the card),
  install the NVIDIA Container Toolkit, give the container the GPU with an override file, and add
  that file to **COMPOSE_FILE** so every later **docker compose** command picks it up:

      curl -fsSL https://nvidia.github.io/libnvidia-container/gpgkey | sudo gpg --dearmor -o /usr/share/keyrings/nvidia-container-toolkit-keyring.gpg
      curl -fsSL https://nvidia.github.io/libnvidia-container/stable/deb/nvidia-container-toolkit.list \
        | sed 's#deb https://#deb [signed-by=/usr/share/keyrings/nvidia-container-toolkit-keyring.gpg] https://#g' \
        | sudo tee /etc/apt/sources.list.d/nvidia-container-toolkit.list
      sudo apt-get update && sudo apt-get install -y nvidia-container-toolkit
      sudo nvidia-ctk runtime configure --runtime=docker && sudo systemctl restart docker

      cd /opt/thinx
      cat > docker-compose.gpu.yml <<'EOF'
      services:
        ollama:
          deploy:
            resources:
              reservations:
                devices:
                  - driver: nvidia
                    count: all
                    capabilities: [gpu]
      EOF
      echo "COMPOSE_FILE=docker-compose.yml:docker-compose.gpu.yml" >> .env
      docker compose up -d
      docker exec ollama_service ollama run llama3 "Say ok"; docker exec ollama_service ollama ps   # PROCESSOR should say GPU

  The closing **EOF** has to stay at the start of its line when pasted.

- **No usable GPU here, but one on another machine** (typically this Linux is a virtual machine,
  which does not see the host's GPU). Run Ollama natively on the machine with the GPU, set
  **COMPOSE_PROFILES=no-ai** and **OLLAMA_HOST=http://that-machine:11434** in **.env**, and run
  **docker compose up -d**. Ollama listens on 127.0.0.1 only, so that machine needs a port proxy or
  **OLLAMA_HOST=0.0.0.0** on its side, with a firewall rule that admits this machine alone.
  **thinx_deployment_Windows.md**, step 8, shows this for a Windows host.

## Step 9 - Open the interface

- **Path A**, on the machine itself: open https://localhost
- **Path A**, from a laptop: run the tunnel below, keep it open, then browse to https://localhost:8443
- **Path B**: open https://server-ip

The tunnel for the second case, run on the laptop and left open:

    ssh -N -L 8443:localhost:443 user@server

Example:

ssh -N -L 8443:localhost:443 root@192.168.171.24 -p22

The local port is **8443** and not 443, because ports below 1024 need root on a Linux or macOS
laptop. The interface calls the API on its own address, so no other port has to be tunnelled.

**The certificate.** The browser warns until Caddy's local CA is trusted. To trust it, copy it out
of the container and add it to the system store of every machine that opens the platform (here, the
server itself):

    cd /opt/thinx
    docker compose cp caddy:/data/caddy/pki/authorities/local/root.crt ./caddy-root.crt
    sudo cp caddy-root.crt /usr/local/share/ca-certificates/thinx-caddy-root.crt && sudo update-ca-certificates

Chrome and Firefox on Linux keep their own certificate store; import **caddy-root.crt** there under
the browser's certificate settings, as an authority. On a laptop, copy the file over with **scp**
and import it there (**thinx_deployment_Windows.md** and **thinx_deployment_MAC.md**, step 9, show
how on those systems).

**The database admin UI** is not published any more. To open it for a while, uncomment the
**127.0.0.1:10035:10035** port lines of the **allegrograph** service in **docker-compose.yml**, run
**docker compose up -d**, and from a laptop tunnel it with **-L 11035:localhost:10035**. On Windows,
port 10035 usually cannot be used locally because it falls inside a range Windows reserves for
Hyper-V, which is why the database is mapped to **11035**; the admin UI is then
http://localhost:11035. Comment the lines out again afterwards.

Then, in the interface:

- **Register.** The first account created becomes the administrator. Minimum password length is 12.
  Set **ALLOW_REGISTRATION=false** in **.env** afterwards if only administrators should add accounts.

## Step 10 - Connect the interface to the database

- **Log in**, open the connection manager and add a connection

1. **Local connection**:

For local connection:

| Field      | Value                                                                                            |
| ---------- | ------------------------------------------------------------------------------------------------ |
| Host       | **allegrograph** (not localhost: the backend reaches the database over the Docker network) |
| Port       | **10035**                                                                                  |
| Repository | **humantrafficking**                                                                       |
| Username   | **admin**                                                                                  |
| Password   | the **AGRAPH_SUPER_PASSWORD** from step 5                                                  |

2. **Remote connection**:

We'll get back to the remote connections later.

- Make sure that for any connection you tick **Test connection before saving**, save, then activate the connection. The repository is
  created automatically on first connect.

## Step 11 (optional) - Load the HDS ontology

Run this after step 10, once the repository exists. It runs inside the backend container, which
sees the project folder as **/workspace** and the database by its Docker name.

    cd /opt/thinx
    docker compose exec backend sh -c 'curl -s -w "HTTP %{http_code} (2xx = loaded)\n" -u "admin:$AGRAPH_SUPER_PASSWORD" \
      -H "Content-Type: text/turtle" --data-binary @/workspace/hds_cdm.ttl \
      http://allegrograph:10035/repositories/humantrafficking/statements'

For test data, upload the files in **Mock data/** through the workflow in the interface.

---

## Day-to-day commands

    cd /opt/thinx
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

Back up **.env** as well, somewhere other than the machine itself. Without
**AGRAPH_SUPER_PASSWORD** a restored database volume cannot be opened, and without
**DATA_ENCRYPTION_KEY** its encrypted values cannot be read.

## Troubleshooting

| Symptom                                                | Cause and fix                                                                                                                                                              |
| ------------------------------------------------------ | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Compose exits with "Set SECRET_KEY in .env" or another "Set ... in .env" | **.env** is missing or incomplete. Step 5. |
| Caddy fails with "address already in use" on 80 or 443 | Another web server holds the port; **sudo ss -tlnp** shows which. Stop it, or move it off 80 and 443. |
| The browser warns about the certificate                | Caddy's local CA is not trusted yet. Step 9. |
| curl or the browser fails with a TLS error on https://localhost | **THINX_DOMAIN** is set to another name or IP (Path B); Caddy only answers for that one. Use it in the address. |
| Everything answers 401 in the browser                  | No session. Log in again; if it repeats, the browser's address is not in **CORS_ORIGINS**. Step 4. |
| "Network Error" in the interface                       | Same cause as above, or the backend is down. Recheck step 4, then **docker compose up -d** and **docker compose logs backend**. |
| "Blocked request. This host is not allowed"            | The Vite dev server rejects host names it does not know, which happens with a real domain in **THINX_DOMAIN**. Use the IP address, or add the name to **server.allowedHosts** in **frontend/vite.config.js**. |
| Connection test fails in the interface                 | The host must be **allegrograph**, and the password the one from step 5. |
| AI features unavailable                                | Model not pulled (step 8), the profile is **no-ai** without another Ollama, or **OLLAMA_HOST** is not a full URL. |
| The Smart Mapper is very slow                          | The model runs on the CPU. See the GPU part of step 8, or use a lighter model such as **phi3**. |
| Tunnel says "bind: Permission denied" on Windows       | The local port is in a Windows reserved range. Use another local port, as with 11035 above. **netsh interface ipv4 show excludedportrange protocol=tcp** lists them. |

---

## Appendix - what the original instructions had to patch on upstream main

Kept for reference. **None of this is needed on branch Ali**; it records what our deployment of
upstream **main** (commit 0b4cd0d) required on 2026-09-18, and it is why we made these fixes.

**1. The database password did not match the documentation.** The compose file hardcoded
**admin1233** while the backend and every document used **admin123**:

    sed -i 's/AGRAPH_SUPER_PASSWORD=admin1233/AGRAPH_SUPER_PASSWORD=${AGRAPH_SUPER_PASSWORD:-admin123}/' docker-compose.yml

Now: the password comes from **.env** and the stack refuses to start without one.

**2. Every port was published on all interfaces**, and Docker writes its own firewall rules, so a
host firewall did not stop it:

    sed -i -E 's/- "([0-9]+:[0-9]+)"/- "127.0.0.1:\1"/' docker-compose.yml

Now: only Caddy is published, on **THINX_BIND**, which defaults to 127.0.0.1.

**3. The allowed browser origins were hardcoded in the backend**, so opening the interface by server
IP failed with a CORS error that nothing explained:

    sed -i "s|\"http://localhost:8080\"]|\"http://localhost:8080\", \"http://$SERVER_IP:8080\"]|" backend/app.py

Now: **CORS_ORIGINS** in **.env**.

**4. start.sh started nothing at all**, because every service sits behind a Compose profile and the
script passed none, and **check-setup.sh** looked for the retired **docker-compose** binary and for
port 80 instead of 8080. Both were rewritten.

**5. The interface was documented as port 80** but published on 8080.

**6. Flask ran in debug mode**, published on all interfaces, with a Werkzeug version carrying a
high-severity remote-code-execution advisory. Now: production by default.

**7. A fresh installation created an admin account with the password admin.** Now: the user store
starts empty and the first account registered becomes the administrator.

See **SECURITY_FIXES.md** for the full list of what this branch changed and what is still open.
