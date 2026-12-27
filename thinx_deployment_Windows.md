# Deploying Thinx on Windows with Docker Desktop

The Windows counterpart of **thinx_deployment_Linux.md** and **thinx_deployment_MAC.md**, written on
2026-12-22. Every box is PowerShell and can be pasted as it stands, in Windows PowerShell 5.1 or in
PowerShell 7.

This guide follows the **docker-compose.yml** of branch "Ali" as it is now, like the Linux and macOS
guides since their update of the same day: the interface is at **https://localhost**, and the
backend, the database and Ollama are not published on the host.

Three things about Windows shape the whole file:

- Docker does not run on Windows directly. Docker Desktop runs its containers in a Linux virtual
  machine under WSL 2, so the memory and disk that matter are the ones WSL 2 is given.
- Git for Windows converts line endings to CRLF on checkout by default. The project folder is
  mounted into Linux containers, where CRLF breaks shell scripts, so the clone in step 3 turns that
  conversion off.
- In Windows PowerShell 5.1, **curl** is an alias for **Invoke-WebRequest**. The checks below call
  **curl.exe**, which ships with Windows 10 and 11.

## Alternative: WSL or a Linux virtual machine

The installation can also be done on Linux running inside Windows, by following
**thinx_deployment_Linux.md** instead of this file:

- **WSL.** Install a distribution with **wsl --install -d Ubuntu**, open it, and follow the Linux
  guide from step 1 inside it. If Docker Desktop is installed as well, switch on its integration for
  that distribution (Settings, Resources, WSL integration) and skip the Linux step 1; do not run
  Docker Desktop and a separate Docker Engine in the same distribution. Keep the code in the
  distribution's own file system (**/opt/thinx** or **~/thinx**), not under **/mnt/c**: bind mounts
  from the Windows drives are much slower.
- **A Linux virtual machine** (Hyper-V, VMware, VirtualBox). Follow the Linux guide in full inside
  the virtual machine. A virtual machine usually does not see the host's GPU, so for the AI Smart
  Mapper it is better to run Ollama on the Windows host and point the virtual machine at it; see
  step 8.

## What the stack provides

| Service       | Container      | Reachable at                       | Purpose                             |
| ------------- | -------------- | ---------------------------------- | ----------------------------------- |
| Entry point   | thinx_caddy    | https://localhost                  | HTTPS, forwards to the two below    |
| Web interface | vue_ui         | through Caddy, https://localhost   | What researchers use                |
| API           | flask_api      | through Caddy, https://localhost/api | Flask backend                     |
| Database      | agraph_db      | Docker network only                | AllegroGraph triple store           |
| AI            | ollama_service | Docker network only                | Local model for the Smart Mapper    |

Caddy binds to **127.0.0.1** by default, so nothing is exposed to the network until we decide it
should be. See step 4.

**GPU for the AI Smart Mapper.** If the computer has a dedicated GPU, it is strongly recommended to
run Ollama where that GPU is recognized. On the CPU the Smart Mapper still works, but every mapping
suggestion takes several times longer. Step 8 shows the two ways to do it on Windows.

---

## Step 1 - Install Docker Desktop and Git

In a PowerShell window opened as administrator:

    wsl --install --no-distribution     # WSL 2; restart Windows if it asks
    winget install -e --id Docker.DockerDesktop
    winget install -e --id Git.Git

Then, after signing in again, start Docker Desktop from the Start menu, accept the WSL 2 backend it
offers, and wait until it reports "Engine running". In a normal PowerShell window:

    docker --version; docker compose version
    docker run --rm hello-world

Without winget, download Docker Desktop from docker.com and Git from git-scm.com and install them
the usual way. Virtualization has to be enabled in the BIOS or UEFI; Docker Desktop says so if it is
not.

## Step 2 - Give WSL 2 enough memory, and check the ports

    "{0:N0} GB RAM in this PC" -f ((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB)
    docker info --format 'Docker VM RAM: {{.MemTotal}} bytes'
    Get-PSDrive C | Select-Object @{n='Free GB'; e={[math]::Round($_.Free / 1GB)}}
    Get-NetTCPConnection -LocalPort 80,443 -State Listen -ErrorAction SilentlyContinue |
        Select-Object LocalPort, OwningProcess, @{n='Process'; e={(Get-Process -Id $_.OwningProcess).Name}}

The last command prints nothing when ports 80 and 443 are free, which is what Caddy needs.

WSL 2 gets half of the PC's memory by default. The **no-ai** profile needs at least **8 GB** of it
and the full profile with the AI model **16 GB**. To change the limit, put this in
**%USERPROFILE%\.wslconfig** and restart WSL:

    Set-Content "$env:USERPROFILE\.wslconfig" '[wsl2]', 'memory=16GB'
    wsl --shutdown          # then start Docker Desktop again

Disk: about 5 GB for **no-ai** and about 15 GB for the full profile, inside Docker Desktop's
virtual disk on drive C.

## Step 3 - Get the code

Set the BRANCH variable value with the GitHub branch name ("Agata", "Loes", "Emre", "Ali" - case
sensitive).

    $BRANCH = ''
    git clone -c core.autocrlf=false -b $BRANCH https://github.com/amomen9/Thinx.git "$env:USERPROFILE\thinx"
    cd "$env:USERPROFILE\thinx"; git log -1 --oneline

**-c core.autocrlf=false** keeps the files exactly as they are in the repository, with LF line
endings. Without it, scripts that run inside the containers fail with "/bin/bash^M: bad
interpreter" or "$'\r': command not found".

The code goes under the user profile. Docker Desktop with the WSL 2 backend can mount any Windows
folder, but a folder synced by OneDrive should be avoided: the sync locks files the containers are
writing.

## Step 4 - Decide how the platform will be reached

**Path A (recommended - works best for local).** The platform is used on this PC only. Nothing is
published to the network and no extra configuration is needed: the default **THINX_BIND=127.0.0.1**
already does this.

**Path B.** Other machines open it by this PC's IP address. This exposes the interface and the API
to the local network, so it is only for a network we trust. The address comes from:

    Get-NetIPAddress -AddressFamily IPv4 | Where-Object PrefixOrigin -ne 'WellKnown' | Select-Object IPAddress, InterfaceAlias

Then three variables in **.env** have to change after step 5:

    THINX_BIND=0.0.0.0
    THINX_DOMAIN=192.168.1.50                  # this PC's IP
    CORS_ORIGINS=https://192.168.1.50          # how the browser addresses it

Windows Firewall also has to let the connections in. In a PowerShell window opened as
administrator:

    New-NetFirewallRule -DisplayName 'Thinx HTTPS' -Direction Inbound -Protocol TCP -LocalPort 80,443 -Profile Private -Action Allow

The database and the AI service stay on the Docker network in both paths. There is no reason for
anything else to reach them directly.

## Step 5 - Create .env

**SECRET_KEY**, **CONNECTION_ENCRYPTION_KEY** and **AGRAPH_SUPER_PASSWORD** are required; the stack
refuses to start without them. **DATA_ENCRYPTION_KEY** and **ID_HMAC_KEY** are needed as soon as
data is uploaded, so they are generated here too. The keys come from the .NET random generator, so
no Python is needed on Windows.

    cd "$env:USERPROFILE\thinx"
    Copy-Item .env.example .env
    function New-RandomBytes([int]$Count) { $b = New-Object byte[] $Count; [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b); $b }
    function New-HexKey { -join (New-RandomBytes 32 | ForEach-Object { $_.ToString('x2') }) }
    function New-FernetKey { [Convert]::ToBase64String((New-RandomBytes 32)).Replace('+', '-').Replace('/', '_') }
    $abc = [char[]]'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789'
    $values = [ordered]@{
        SECRET_KEY                = New-HexKey
        CONNECTION_ENCRYPTION_KEY = New-FernetKey
        DATA_ENCRYPTION_KEY       = New-FernetKey
        ID_HMAC_KEY               = New-HexKey
        AGRAPH_SUPER_PASSWORD     = -join (New-RandomBytes 24 | ForEach-Object { $abc[$_ % 62] })
        OLLAMA_HOST               = 'http://ollama:11434'
    }
    $lines = Get-Content .env | ForEach-Object {
        $line = $_
        foreach ($k in $values.Keys) { if ($line -match "^$k=") { $line = "$k=$($values[$k])" } }
        $line
    }
    [System.IO.File]::WriteAllText((Join-Path $PWD.Path '.env'), ($lines -join [char]10) + [char]10)
    icacls .env /inheritance:r /grant:r "$($env:USERNAME):F" | Out-Null
    Select-String '^(COMPOSE_PROFILES|THINX_BIND|THINX_DOMAIN|CORS_ORIGINS|OLLAMA_HOST)=' .env
    "Database password: $($values.AGRAPH_SUPER_PASSWORD)"

The file is written with LF line endings and without a byte order mark, and the **icacls** line
leaves only the current user able to read it, like **chmod 600** on Linux. **OLLAMA_HOST** is set to
a full URL because the AI mapper and the value review expect one. The current **.env.example**
already has it; the line stays so that a branch whose **.env.example** still has the bare **ollama**
is corrected too.

That database password has to be written down; it is typed into the interface once, in step 10. It
is applied when the database volume is first created, so changing it in **.env** later does not
change the database. **DATA_ENCRYPTION_KEY** must be kept as well: without it, the encrypted values
in the database cannot be read any more.

Set **COMPOSE_PROFILES=no-ai** in **.env** if WSL 2 has less than about 16 GB, or if Ollama will run
natively on Windows (step 8). Everything else works the same.

## Step 6 - Build and start

    cd "$env:USERPROFILE\thinx"
    docker compose up -d --build        # the profile comes from COMPOSE_PROFILES in .env
    docker compose ps

Double-clicking **start.bat** does the same: it checks that Docker Desktop is running, takes the
profile from **COMPOSE_PROFILES** in **.env** (an argument such as **start.bat no-ai** overrides it),
refuses to start while a required key is empty or still a placeholder, and prints the HTTPS address.
The first build takes about 5 to 15 minutes: it installs the Python and Node dependencies. Docker
Desktop must be running before this, otherwise the commands fail with "error during connect".

## Step 7 - Wait for startup and verify

    cd "$env:USERPROFILE\thinx"
    Write-Host -NoNewline "Waiting"
    do { Start-Sleep 5; Write-Host -NoNewline "."; curl.exe -skf -o NUL https://localhost/api/health } until ($LASTEXITCODE -eq 0)
    Write-Host " up"

    curl.exe -sk https://localhost/api/health; ""
    curl.exe -sk https://localhost/api/session; ""      # setup_required: true on a fresh install
    curl.exe -sk -o NUL -w 'Frontend: HTTP %{http_code}\n' https://localhost/
    docker compose exec backend sh -c 'curl -s -o /dev/null -w ''DB login: HTTP %{http_code} (200 = password OK)\n'' -u admin:$AGRAPH_SUPER_PASSWORD http://allegrograph:10035/repositories'

    # The API is closed without a session, so this one SHOULD say 401:
    curl.exe -sk -o NUL -w 'Unauthenticated /api/connections: HTTP %{http_code} (401 expected)\n' https://localhost/api/connections

**-k** is there because the certificate comes from Caddy's own local CA, which Windows does not
trust yet; step 9 changes that. The database check runs inside the backend container, because the
database is not published on the host. If the wait loop is still running after about 5 minutes,
press Ctrl+C and look at **docker compose logs --tail=50**.

## Step 8 - The AI model, and the GPU

**Recommended when the PC has a dedicated GPU: run Ollama where the GPU is recognized.** The
**ollama** service in **docker-compose.yml** reserves no GPU, so the model in **ollama_service** runs
on the CPU unless one of the two options below is used.

**Without a GPU (full profile):** pull the model into the container.

```powershell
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

**Option 1 - native Ollama for Windows (NVIDIA or AMD GPU, the simplest).** Ollama for Windows uses
the GPU directly. Install it, pull the model, and point the backend at it:

    winget install -e --id Ollama.Ollama
    ollama pull llama3
    ollama run llama3 "Say ok"; ollama ps      # PROCESSOR should say GPU

Then in **.env**:

    COMPOSE_PROFILES=no-ai
    OLLAMA_HOST=http://host.docker.internal:11434

and apply it:

    docker stop ollama_service
    docker compose up -d
    docker compose exec backend curl -s http://host.docker.internal:11434/api/tags

The last line should list the models of the native Ollama. Only local models belong here: the
Ollama app can also offer cloud models (names ending in **:cloud**), which send the prompt, and so
column names and sample values, off the PC.

The same native Ollama can serve a Linux virtual machine on this PC. Ollama listens on 127.0.0.1
only, so the virtual machine needs a port proxy on the host's virtual network address, plus a
firewall rule limited to that network (as administrator; the addresses are examples):

    netsh interface portproxy add v4tov4 listenaddress=192.168.171.1 listenport=11434 connectaddress=127.0.0.1 connectport=11434
    New-NetFirewallRule -DisplayName 'Ollama for VMs' -Direction Inbound -Protocol TCP -LocalPort 11434 -RemoteAddress 192.168.171.0/24 -Action Allow

In the virtual machine's **.env**: **OLLAMA_HOST=http://192.168.171.1:11434** and
**COMPOSE_PROFILES=no-ai**.

**Option 2 - Ollama in the container on an NVIDIA GPU.** Docker Desktop passes NVIDIA GPUs through
WSL 2 when a current NVIDIA driver is installed on Windows (**nvidia-smi** in PowerShell shows the
card). Give the container the GPU with an override file, and add it to **COMPOSE_FILE** so every
later **docker compose** command picks it up (Windows separates the files with **;**):

    @'
    services:
      ollama:
        deploy:
          resources:
            reservations:
              devices:
                - driver: nvidia
                  count: all
                  capabilities: [gpu]
    '@ | Set-Content docker-compose.gpu.yml
    Add-Content .env "COMPOSE_FILE=docker-compose.yml;docker-compose.gpu.yml"
    docker compose up -d
    docker exec ollama_service ollama run llama3 "Say ok"; docker exec ollama_service ollama ps

When pasting the first block, the **'@** that closes it has to stay at the start of its line. AMD
GPUs are not passed through to containers on Windows; with an AMD card, use option 1.

## Step 9 - Open the interface

- **Path A**: open https://localhost
- **Path B**: open https://pc-ip on the other machine

The browser warns about the certificate until Caddy's local CA is trusted. To trust it on this PC
(Windows asks for a confirmation):

    cd "$env:USERPROFILE\thinx"
    docker compose cp caddy:/data/caddy/pki/authorities/local/root.crt .\caddy-root.crt
    Import-Certificate -FilePath .\caddy-root.crt -CertStoreLocation Cert:\CurrentUser\Root

Edge and Chrome use that store at once; restart the browser if it was open. For Path B, the same
**caddy-root.crt** has to be imported on each machine that opens the platform.

Then, in the interface:

- **Register.** The first account created becomes the administrator. Minimum password length is 12.
   Set **ALLOW_REGISTRATION=false** in **.env** afterwards if only administrators should add accounts.

## Step 10 - Connect the interface to the database

- **Log in**, open the connection manager and add a connection

1. **Local connection**:

For local connection:

| Field      | Value                                                                                      |
| ---------- | ------------------------------------------------------------------------------------------ |
| Host       | **allegrograph** (not localhost: the backend reaches the database over the Docker network) |
| Port       | **10035**                                                                                  |
| Repository | **humantrafficking**                                                                       |
| Username   | **admin**                                                                                  |
| Password   | the **AGRAPH_SUPER_PASSWORD** from step 5                                                  |

2. **Remote connection**:

We'll get back to the remote connections later.

- For any connection, tick **Test connection before saving**, save, then activate the connection.
   The repository is created automatically on first connect.

## Step 11 (optional) - Load the HDS ontology

Run this after step 10, once the repository exists. It runs inside the backend container, which
sees the project folder as **/workspace** and the database by its Docker name.

    cd "$env:USERPROFILE\thinx"
    docker compose exec backend sh -c 'curl -s -w ''HTTP %{http_code} (2xx = loaded)\n'' -u admin:$AGRAPH_SUPER_PASSWORD -H Content-Type:text/turtle --data-binary @/workspace/hds_cdm.ttl http://allegrograph:10035/repositories/humantrafficking/statements'

For test data, upload the files in **Mock data/** through the workflow in the interface.

---

## Day-to-day commands

    cd "$env:USERPROFILE\thinx"
    docker compose logs -f backend      # services: allegrograph, ollama, backend, frontend, caddy
    docker compose stop                 # pause, keeps data
    docker compose start
    docker compose down                 # removes containers, keeps data
    # docker compose down -v            # DELETES all data, including the database and accounts

    # Update to the latest code on this branch
    git pull; docker compose up -d --build

    # Back up the database and the accounts and connections
    docker compose stop allegrograph backend
    foreach ($v in 'agraph_data_volume', 'backend_data_volume') {
        docker run --rm -v "${v}:/data" -v "${PWD}:/backup" alpine tar czf "/backup/$v-$(Get-Date -Format yyyy-MM-dd).tgz" -C /data .
    }
    docker compose start allegrograph backend

Back up **.env** as well, somewhere other than this PC. Without **AGRAPH_SUPER_PASSWORD** a restored
database volume cannot be opened, and without **DATA_ENCRYPTION_KEY** its encrypted values cannot be
read. Quitting Docker Desktop stops every container; to have the stack back after a restart, switch
on **Start Docker Desktop when you sign in** in Settings, General. The containers then start by
themselves.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| "error during connect" or "cannot find the file specified" from docker | Docker Desktop is not running. Start it and wait for "Engine running". |
| Docker Desktop says WSL is missing or out of date | **wsl --install --no-distribution** or **wsl --update**, as administrator, then restart. |
| "/bin/bash^M: bad interpreter" or "$'\r': command not found" | The clone converted line endings to CRLF. Clone again with **-c core.autocrlf=false**. Step 3. |
| Caddy fails with "bind: address already in use" or "access permissions" on 80 or 443 | Another program holds the port; step 2 shows which. Process "System" means a Windows web service (IIS or another http.sys user): stop it. **netsh interface ipv4 show excludedportrange protocol=tcp** lists ports reserved by Hyper-V. |
| Compose exits with "Set SECRET_KEY in .env" or another "Set ... in .env" | **.env** is missing or incomplete. Step 5. |
| The browser warns about the certificate | Caddy's local CA is not trusted yet. Step 9. |
| Everything answers 401 in the browser | No session. Log in again; if it repeats, the browser's address is not in **CORS_ORIGINS**. Step 4. |
| Connection test fails in the interface | The host must be **allegrograph**, and the password the one from step 5. |
| AI features unavailable | Model not pulled (step 8), the profile is **no-ai** without a native Ollama, or **OLLAMA_HOST** is not a full URL. With native Ollama, check that the Ollama app is running. |
| The Smart Mapper is very slow | The model runs on the CPU. Step 8, option 1 or 2, or a lighter model such as **phi3**. |
| The stack is slow in general | WSL 2 has too little memory (step 2), or the code sits in a OneDrive folder or under **/mnt/c** from WSL. |

---

## What differs from the Linux guide

| Step | On Linux | On Windows |
|---|---|---|
| 1 | get.docker.com script, systemctl, usermod | Docker Desktop on WSL 2, Git for Windows, both through winget |
| 2 | free, ss, df on the host | Get-CimInstance, Get-NetTCPConnection; the memory limit comes from **.wslconfig** |
| 3 | clone into **/opt/thinx** | clone into **%USERPROFILE%\thinx**, with **core.autocrlf=false** |
| 4 | SSH tunnel for use from a laptop | This PC only; Windows Firewall rule for Path B |
| 5 | sed and python3 | PowerShell and .NET, writing LF and no byte order mark |
| 6 | **docker compose up** or **./start.sh** | **docker compose up** or **start.bat** |
| 7 | curl and **./scripts/check_tls.sh** | **curl.exe**; the bash check script is not run |
| 8 | Container, with the GPU through the NVIDIA Container Toolkit | Native Ollama for Windows with the GPU, or the container with an NVIDIA GPU |
| 9 | CA added with **update-ca-certificates** | CA added with **Import-Certificate** |

The appendix of **thinx_deployment_Linux.md** records what a deployment of upstream **main** needed
before branch "Ali" fixed it. That history applies to every system and is not repeated here.
