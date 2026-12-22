def radio_crossfade_gate() =
  pending_rid = ref("")
  pending_since = ref(0.)

  def may_request() =
    if pending_rid() != "" and time() - pending_since() >= 15. then
      log("Alerte: expiration de l'attente de début audible; reprise de la sélection.")
      pending_rid.set("")
    end
    pending_rid() == ""
  end

  def requested() =
    pending_rid.set("__requested__")
    pending_since.set(time())
  end

  def prepared(m) =
    if m["filename"] == "" then
      log("Erreur: chemin absent pour une piste préparée.")
    elsif m["filename"] != "/media/jingles/emergency.mp3" then
      rid = m["rid"]
      if rid == "" then
        log("Erreur: identifiant de requête absent pour une piste préparée.")
      else
        pending_rid.set(rid)
        pending_since.set(time())
      end
    end
  end

  def started(m) =
    if pending_rid() == m["rid"] then pending_rid.set("") end
  end

  def reset() =
    pending_rid.set("")
    pending_since.set(0.)
  end

  def wake_up() =
    if pending_rid() != "" then pending_since.set(time()) end
  end

  { may_request = may_request, requested = requested, prepared = prepared, started = started, reset = reset, wake_up = wake_up }
end

def radio_observe_audible(source, callback) =
  last_rid = ref("")
  def on_metadata(m) =
    if m["radio_zero_kind"] == "music" and m["filename"] != "" then
      rid = m["rid"]
      if rid == "" then
        log("Erreur: identifiant de requête absent pour une piste audible.")
      elsif rid != last_rid() then
        last_rid.set(rid)
        callback(m)
      end
    end
  end
  source.on_metadata(on_metadata)
  source
end

def radio_sweep_filter(~mode, ~incoming, ~duration, ~delay, s) =
  elapsed = ref(0.)
  progress = ref(0.)
  def update() =
    elapsed.set(elapsed() + frame.duration())
    progress.set(max(0., min(1., (elapsed() - delay) / duration)))
  end
  timed = source.on_frame(s, update)
  def frequency() =
    position = if incoming then 1. - progress() else progress() end
    if mode == "low" then
      16000. * pow(700. / 16000., position)
    else
      35. * pow(700. / 35., position)
    end
  end
  def wetness() = if incoming then 1. - progress() else progress() end end
  filtered =
    if mode == "low" then
      filter.iir.eq.low(frequency=frequency, q=0.707, timed)
    else
      filter.iir.eq.high(frequency=frequency, q=0.707, timed)
    end
  add(normalize=false, weights=[wetness, fun () -> 1. - wetness()], [filtered, timed])
end

def radio_adaptive_transition(~transition_mode, a, b) =
  if a.metadata["radio_zero_kind"] != "music" or b.metadata["radio_zero_kind"] != "music" then
    sequence([a.source, b.source])
  else
    a_level = a.db_level
    b_level = b.db_level
    reliable = a_level >= -50. and a_level <= 0. and b_level >= -50. and b_level <= 0.
    edge_level = min(a_level, b_level)
    fade_duration =
      if not reliable then
        2.5
      else
        ratio = max(0., min(1., (edge_level + 35.) / 23.))
        2.5 - 1.5 * ratio
      end
    delay = max(0., 2.5 - fade_duration)
    mode =
      if transition_mode == "auto" then
        if reliable and edge_level >= -20. then "low_high" else "volume" end
      elsif transition_mode == "random" then
        choice = random.int(min=0, max=3)
        if choice == 0 then "volume" elsif choice == 1 then "low_high" else "high_low" end
      else
        transition_mode
      end
    log("Fondu adaptatif: #{fade_duration}s, type=#{mode}, niveaux A=#{a_level} dB B=#{b_level} dB")

    before_source =
      if mode == "low_high" then
        radio_sweep_filter(mode="low", incoming=false, duration=fade_duration, delay=delay, a.source)
      elsif mode == "high_low" then
        radio_sweep_filter(mode="high", incoming=false, duration=fade_duration, delay=delay, a.source)
      else
        a.source
      end
    after_source =
      if mode == "low_high" then
        radio_sweep_filter(mode="high", incoming=true, duration=fade_duration, delay=0., b.source)
      elsif mode == "high_low" then
        radio_sweep_filter(mode="low", incoming=true, duration=fade_duration, delay=0., b.source)
      else
        b.source
      end

    before = fade.out(
      type="lin",
      duration=fade_duration,
      delay=delay,
      override_duration="radio_zero_ignore_fade_out",
      override_delay="radio_zero_ignore_fade_out_delay",
      override_type="radio_zero_ignore_fade_out_type",
      before_source
    )
    after = fade.in(
      type="lin",
      duration=fade_duration,
      override_duration="radio_zero_ignore_fade_in",
      override_delay="radio_zero_ignore_fade_in_delay",
      override_type="radio_zero_ignore_fade_in_type",
      after_source
    )
    if delay > 0. then
      after = sequence(merge=true, [blank(duration=delay), after])
      add(normalize=false, [after, before])
    else
      add(normalize=false, [after, before])
    end
  end
end

def radio_adaptive_crossfade(~transition_mode="volume", source) =
  cross(
    duration=2.5,
    width=1.,
    minimum=2.4,
    conservative=true,
    assume_autocue=false,
    override_duration="radio_zero_ignore_cross_duration",
    fun (a, b) -> radio_adaptive_transition(transition_mode=transition_mode, a, b),
    source
  )
end
