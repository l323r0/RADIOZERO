# ==============================================================================
# PROJET RADIO - SCRIPT PRINCIPAL LIQUIDSOAP (LOT 0)
# ==============================================================================
# Configuration conforme à architecture.md :
# 1. request.dynamic (interrogation FastAPI asynchrone à T-30)
# 2. input.harbor sécurisé (Live DJ avec bascule prioritaire et FX In / Out)
# 3. Diffusion Icecast native en codec Opus
# ==============================================================================

# Paramètres généraux
settings.init.allow_root.set(true)
log.level.set(3)
settings.server.telnet.set(true)
settings.server.telnet.bind_addr.set("0.0.0.0")
settings.server.telnet.port.set(int_of_string(environment.get(default="1234", "LIQUIDSOAP_TELNET_PORT")))

# Variables d'environnement
backend_url = environment.get(default="http://backend:8080", "BACKEND_URL")
api_token = environment.get(default="", "LIQUIDSOAP_API_TOKEN")

icecast_host = environment.get(default="icecast", "ICECAST_HOST")
icecast_port = int_of_string(environment.get(default="8000", "ICECAST_PORT"))
icecast_password = environment.get(default="hackme_source", "ICECAST_SOURCE_PASSWORD")
icecast_mount = environment.get(default="/live.opus", "ICECAST_MOUNT")

harbor_port = int_of_string(environment.get(default="8005", "LIQUIDSOAP_HARBOR_PORT"))
harbor_user = environment.get(default="live_dj", "LIQUIDSOAP_HARBOR_USER")
harbor_password = environment.get(default="change_this_harbor_dj_password", "LIQUIDSOAP_HARBOR_PASSWORD")

# Jingle de secours d'urgence si la base de données / API est injoignable
emergency = single("/media/jingles/emergency.mp3")

# ------------------------------------------------------------------------------
# 1. AUTOMATION DYNAMIQUE (request.dynamic)
# ------------------------------------------------------------------------------
# Récupération asynchrone du prochain morceau calculé par l'algorithme FastAPI
def get_next_track() =
  log("DEBUG: Appel FastAPI #{backend_url}/api/v1/liquidsoap/next (token=#{string.length(api_token)} chars)")
  try
    response = http.get(
      backend_url ^ "/api/v1/liquidsoap/next",
      headers=[("X-API-Token", api_token)],
      timeout=10.0
    )
    status = response.status_code
    body = string.trim(response)
    log("DEBUG: HTTP #{status} - body='#{body}'")
    if status != 200 or body == "" or body == "null" then
      log("Alerte: Réponse invalide (HTTP #{status}). Piste de secours.")
      request.create("/media/jingles/emergency.mp3")
    else
      log("Succès: Piste suivante programmée: #{body}")
      request.create(body)
    end
  catch err do
    log("Erreur HTTP FastAPI: #{err}")
    request.create("/media/jingles/emergency.mp3")
  end
end

# Source dynamique : prépare et charge la piste ~30s avant la fin (T-30)
automation_source = request.dynamic(id="automation", get_next_track)
manual_fx_source = request.queue(id="manual_fx")
transition_fx_source = request.queue(id="transition_fx")

def post_track_started(path, started_at) =
  try
    response = http.post(
      backend_url ^ "/api/v1/liquidsoap/started",
      headers=[
        ("Content-Type", "application/json"),
        ("X-API-Token", api_token)
      ],
      data=json.stringify({ path = path, started_at = started_at }),
      timeout=3.0
    )
    if response.status_code < 200 or response.status_code >= 300 then
      log("Erreur notify_track_started: HTTP #{response.status_code}")
    end
    response.status_code
  catch err do
    log("Erreur HTTP notify_track_started: #{err}")
    0
  end
end

def notify_track_started(m) =
  path = m["filename"]
  if path != "" then
    started_at = time()
    thread.run(fun () -> begin
      first_status = post_track_started(path, started_at)
      second_status =
        if first_status == 0 or first_status >= 500 then
          post_track_started(path, started_at)
        else
          first_status
        end
      final_status =
        if second_status == 0 or second_status >= 500 then
          post_track_started(path, started_at)
        else
          second_status
        end
      if final_status == 0 or final_status >= 400 then
        log("Échec définitif notify_track_started après 3 tentatives.")
      end
    end)
  end
end

automation_source.on_track(notify_track_started)

# ------------------------------------------------------------------------------
# 2. ENTRÉE HARBOR (LIVE DJ / DIRECT)
# ------------------------------------------------------------------------------
# Entrée sécurisée acceptant les flux de direct externes
live_harbor = input.harbor(
  "live",
  port=harbor_port,
  user=harbor_user,
  password=harbor_password,
  buffer=3.0,
  max=10.0
)

# ------------------------------------------------------------------------------
# 3. ROUTAGE DU SIGNAL (FALLBACK PRIORITAIRE LIQUIDSOAP 2.2+)
# ------------------------------------------------------------------------------
# Les FX sont joués entre les pistes, sans interrompre une piste en cours.
automation_radio = fallback(
  track_sensitive=true,
  [manual_fx_source, transition_fx_source, automation_source, emergency]
)

# Fallback prioritaire :
# 1. live_harbor (si connecté)
# 2. automation_radio (FX en file puis request.dynamic)
radio = fallback(
  track_sensitive=false,
  [live_harbor, automation_radio]
)

# Sécurisation du flux global
radio = mksafe(radio)

# ------------------------------------------------------------------------------
# 4. SORTIES DE DIFFUSION (ICECAST OPUS NATIVE)
# ------------------------------------------------------------------------------
output.icecast(
  %opus(
    bitrate=128,
    signal="music",
    application="audio",
    complexity=10
  ),
  host=icecast_host,
  port=icecast_port,
  password=icecast_password,
  mount=icecast_mount,
  name="RADIO - Flux Live Opus",
  description="Webradio stochastique haute fidélité",
  genre="Eclectic",
  url="https://radio.local",
  radio
)
