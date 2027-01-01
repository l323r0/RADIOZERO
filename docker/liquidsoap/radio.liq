# ==============================================================================
# PROJET RADIO - SCRIPT PRINCIPAL LIQUIDSOAP (LOT 0)
# ==============================================================================
# Configuration conforme à architecture.md :
# 1. request.dynamic (interrogation FastAPI asynchrone à T-30)
# 2. input.harbor sécurisé (Live DJ avec bascule prioritaire et FX In / Out)
# 3. Diffusion Icecast native en codec Opus
# ==============================================================================

%include "/etc/liquidsoap/adaptive_crossfade.liq"

# Paramètres généraux
settings.init.allow_root.set(true)
log.level.set(3)
settings.server.telnet.set(true)
settings.server.telnet.bind_addr.set("0.0.0.0")
settings.server.telnet.port.set(int_of_string(environment.get(default="1234", "LIQUIDSOAP_TELNET_PORT")))

# Variables d'environnement
backend_url = environment.get(default="http://backend:8080", "BACKEND_URL")
api_token = environment.get(default="", "LIQUIDSOAP_API_TOKEN")
adaptive_crossfade_setting = environment.get(default="false", "ADAPTIVE_CROSSFADE")
if adaptive_crossfade_setting != "true" and adaptive_crossfade_setting != "false" then
  error.raise(error.register("radio_config"), "ADAPTIVE_CROSSFADE doit valoir true ou false.")
end
adaptive_crossfade_enabled = adaptive_crossfade_setting == "true"
frequency_transitions_setting = environment.get(default="false", "FREQUENCY_TRANSITIONS")
if frequency_transitions_setting != "true" and frequency_transitions_setting != "false" then
  error.raise(error.register("radio_config"), "FREQUENCY_TRANSITIONS doit valoir true ou false.")
end
transition_mode = if frequency_transitions_setting == "true" then "auto" else "volume" end
started_notify_delay = max(0., min(10., string.to_float(default=0., environment.get(default="0.0", "STARTED_NOTIFY_DELAY_SEC"))))
crossfade_gate = radio_crossfade_gate()

icecast_host = environment.get(default="icecast", "ICECAST_HOST")
icecast_port = int_of_string(environment.get(default="8000", "ICECAST_PORT"))
icecast_password = environment.get(default="hackme_source", "ICECAST_SOURCE_PASSWORD")
icecast_mount = environment.get(default="/live.opus", "ICECAST_MOUNT")

harbor_port = int_of_string(environment.get(default="8005", "LIQUIDSOAP_HARBOR_PORT"))
harbor_user = environment.get(default="live_dj", "LIQUIDSOAP_HARBOR_USER")
harbor_password = environment.get(default="change_this_harbor_dj_password", "LIQUIDSOAP_HARBOR_PASSWORD")

# Jingle de secours d'urgence si la base de données / API est injoignable
emergency = single("/media/jingles/emergency.mp3")
api_failed = ref(false)
last_nominal_ready = ref(time())

# ------------------------------------------------------------------------------
# 1. AUTOMATION DYNAMIQUE (request.dynamic)
# ------------------------------------------------------------------------------
# Récupération asynchrone du prochain morceau calculé par l'algorithme FastAPI
def get_next_track() =
  if adaptive_crossfade_enabled and not crossfade_gate.may_request() then
    null()
  else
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
        log("Alerte: Réponse invalide (HTTP #{status}). Activation du secours si indisponibilité prolongée.")
        api_failed.set(true)
        null()
      else
        log("Succès: Piste suivante programmée: #{body}")
        api_failed.set(false)
        if adaptive_crossfade_enabled then crossfade_gate.requested() end
        request.create(body)
      end
    catch err do
      log("Erreur HTTP FastAPI: #{err}")
      api_failed.set(true)
      null()
    end
  end
end

# Source dynamique : prépare et charge la piste ~30s avant la fin (T-30)
automation_source =
  if adaptive_crossfade_enabled then
    request.dynamic(id="automation", prefetch=1, retry_delay=0.25, get_next_track)
  else
    request.dynamic(id="automation", get_next_track)
  end
transition_fx_source = request.queue(id="transition_fx", interactive=false)

def skip_with_optional_fx(fx_path) =
  try
    last_nominal_ready.set(time())
    api_failed.set(false)
    if fx_path != "" then transition_fx_source.push(request.create(fx_path)) end
    if adaptive_crossfade_enabled then crossfade_gate.reset() end
    automation_source.set_queue([])
    automation_source.skip()
    "Done."
  catch err do
    transition_fx_source.set_queue([])
    log("Erreur skip Liquidsoap: #{err}")
    "Error: #{err}"
  end
end
server.register(namespace="radio", description="Skip avec FX optionnel", "skip", skip_with_optional_fx)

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
    thread.run(delay=started_notify_delay, fun () -> begin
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
      if final_status < 200 or final_status >= 300 then
        log("Échec définitif notify_track_started après 3 tentatives.")
      elsif adaptive_crossfade_enabled then
        crossfade_gate.started(m)
      end
    end)
  end
end

if adaptive_crossfade_enabled then
  automation_source.on_track(crossfade_gate.prepared)
  automation_source.on_wake_up(crossfade_gate.wake_up)
else
  automation_source.on_track(notify_track_started)
end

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
# Les FX de skip sont joués comme clips autonomes.
# Le secours emergency.mp3 n'est activé qu'en cas critique (panne API ou absence > 4s).
nominal_radio =
  if adaptive_crossfade_enabled then
    def mark_fx(_) = [("radio_zero_kind", "fx")] end
    def mark_music(m) =
      kind = if m["filename"] == "/media/jingles/emergency.mp3" then "emergency" else "music" end
      [("radio_zero_kind", kind)]
    end
    marked_transition_fx = metadata.map(mark_fx, transition_fx_source)
    marked_music = metadata.map(mark_music, cue_cut(automation_source))
    sources = fallback(
      track_sensitive=true,
      [marked_transition_fx, marked_music]
    )
    radio_adaptive_crossfade(transition_mode=transition_mode, sources)
  else
    fallback(
      track_sensitive=true,
      [transition_fx_source, cue_cut(automation_source)]
    )
  end

nominal_radio = source.on_frame(nominal_radio, fun () -> last_nominal_ready.set(time()))

def emergency_allowed() =
  api_failed() or (time() - last_nominal_ready() >= 4.0)
end

marked_emergency = metadata.map(fun (_) -> [("radio_zero_kind", "emergency")], emergency)
emergency_gate = switch(
  track_sensitive=false,
  [(emergency_allowed, marked_emergency)]
)

automation_radio = fallback(
  track_sensitive=false,
  [nominal_radio, emergency_gate]
)

# Fallback prioritaire :
# 1. live_harbor (si connecté)
# 2. automation_radio (FX de skip en file puis request.dynamic)
radio = fallback(
  track_sensitive=false,
  [live_harbor, automation_radio]
)

radio = if adaptive_crossfade_enabled then radio_observe_audible(radio, notify_track_started) else radio end

# Sécurisation du flux global
radio = mksafe(radio)

# ------------------------------------------------------------------------------
# 4. SORTIES DE DIFFUSION (ICECAST OPUS NATIVE)
# ------------------------------------------------------------------------------
# Coupe le chaining Ogg (nouveau BOS/EOS) aux transitions : l'UI lit déjà les titres via /ws.
icecast_radio = add(
  normalize=false,
  [blank(), metadata.map(update=false, fun (_) -> [], radio)]
)

output.icecast(
  %opus(
    bitrate=128,
    signal="music",
    application="audio",
    complexity=6
  ),
  host=icecast_host,
  port=icecast_port,
  password=icecast_password,
  mount=icecast_mount,
  name="RADIO - Flux Live Opus",
  description="Webradio stochastique haute fidélité",
  genre="Eclectic",
  url="https://radio.local",
  send_icy_metadata=false,
  icecast_radio
)

output.icecast(
  %mp3(bitrate=192),
  host=icecast_host,
  port=icecast_port,
  password=icecast_password,
  mount="/live.mp3",
  name="RADIO - Flux Live MP3",
  description="Webradio stochastique (secours universel MP3)",
  genre="Eclectic",
  url="https://radio.local",
  send_icy_metadata=false,
  fallible=true,
  icecast_radio
)
