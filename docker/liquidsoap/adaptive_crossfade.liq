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
      16000. * pow(320. / 16000., position)
    else
      35. * pow(320. / 35., position)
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

def radio_parse_camelot(raw) =
  cleaned = string.trim(string.case(lower=false, raw))
  n = string.length(cleaned)
  if n < 2 or n > 3 then
    (0, "")
  else
    letter = string.sub(cleaned, start=n - 1, length=1)
    num = string.to_int(default=0, string.sub(cleaned, start=0, length=n - 1))
    if num >= 1 and num <= 12 and (letter == "A" or letter == "B") then
      (num, letter)
    else
      (0, "")
    end
  end
end

def radio_camelot_compatible(ca, cb) =
  let (na, la) = radio_parse_camelot(ca)
  let (nb, lb) = radio_parse_camelot(cb)
  if na == 0 or nb == 0 then
    false
  elsif na == nb then
    true
  elsif la == lb then
    diff = abs(na - nb)
    diff == 1 or diff == 11
  else
    false
  end
end

def radio_has_any_tag(raw_tags, targets) =
  tags = list.map(fun (t) -> string.trim(string.case(lower=true, t)), string.split(separator=",", raw_tags))
  list.exists(fun (t) -> list.mem(t, targets), tags)
end

def radio_echo_tail(~duration, ~delay, s) =
  elapsed = ref(0.)
  wetness = ref(0.)
  def update() =
    elapsed.set(elapsed() + frame.duration())
    progress = max(0., min(1., (elapsed() - delay) / duration))
    wetness.set(0.45 * progress)
  end
  timed = source.on_frame(s, update)
  echoed = echo(delay=0.35, feedback=-10., timed)
  add(normalize=false, weights=[wetness, fun () -> 1. - wetness()], [echoed, timed])
end

def radio_adaptive_transition(~transition_mode, a, b) =
  if a.metadata["radio_zero_kind"] != "music" or b.metadata["radio_zero_kind"] != "music" then
    sequence([a.source, b.source])
  else
    a_level = a.db_level
    b_level = b.db_level
    reliable = a_level >= -50. and a_level <= 0. and b_level >= -50. and b_level <= 0.
    edge_level = min(a_level, b_level)
    a_bpm = string.to_float(default=0., a.metadata["radio_bpm"])
    b_bpm = string.to_float(default=0., b.metadata["radio_bpm"])
    bpm_valid = a_bpm > 0. and b_bpm > 0.
    bpm_diff = if bpm_valid then abs(a_bpm - b_bpm) else -1. end
    b_intro_calme = string.trim(string.case(lower=true, b.metadata["radio_intro_calme"])) == "true"
    camelot_ok = radio_camelot_compatible(a.metadata["radio_camelot"], b.metadata["radio_camelot"])
    acoustic_tags = ["acoustic", "jazz", "drumless", "rap"]
    club_tags = ["house", "techno", "dnb", "breakbeat", "fouronthefloor", "disco"]
    is_acoustic = radio_has_any_tag(a.metadata["radio_tags"], acoustic_tags) or radio_has_any_tag(b.metadata["radio_tags"], acoustic_tags)
    is_club = radio_has_any_tag(a.metadata["radio_tags"], club_tags) and radio_has_any_tag(b.metadata["radio_tags"], club_tags)

    let (fade_duration, auto_mode, reason) =
      if b_intro_calme then
        (2.5, "volume", "intro_calme")
      elsif bpm_valid and bpm_diff > 20. then
        (0.8, "volume", "anti_galop")
      elsif bpm_valid and bpm_diff <= 6. and camelot_ok and reliable and edge_level >= -28. then
        t = if is_acoustic then "volume" else "low_high" end
        (2.5, t, "mix_dj")
      else
        dur =
          if not reliable then
            2.5
          else
            ratio = max(0., min(1., (edge_level + 35.) / 23.))
            2.5 - 1.5 * ratio
          end
        t =
          if is_acoustic then
            "volume"
          elsif is_club and reliable and edge_level >= -26. then
            "low_high"
          elsif reliable and edge_level >= -20. then
            "low_high"
          else
            "volume"
          end
        r = if is_acoustic then "acoustique" elsif is_club and reliable and edge_level >= -26. then "club" else "niveau" end
        (dur, t, r)
      end

    asymmetric_a_loud = reliable and a_level >= -16. and b_level <= -24. and not b_intro_calme
    asymmetric_b_loud = reliable and a_level <= -24. and b_level >= -16.
    fade_out_duration =
      if asymmetric_a_loud then
        1.2
      elsif asymmetric_b_loud then
        2.5
      else
        fade_duration
      end
    fade_in_duration =
      if asymmetric_a_loud then
        2.5
      elsif asymmetric_b_loud then
        0.9
      else
        fade_duration
      end
    delay_out = max(0., 2.5 - fade_out_duration)
    delay_in = max(0., 2.5 - fade_in_duration)

    mode =
      if transition_mode == "auto" then
        auto_mode
      elsif transition_mode == "random" then
        choice = random.int(min=0, max=3)
        if choice == 0 then "volume" elsif choice == 1 then "low_high" else "high_low" end
      else
        transition_mode
      end
    log("Fondu adaptatif: out=#{fade_out_duration}s in=#{fade_in_duration}s, type=#{mode}, regle=#{reason}, niveaux A=#{a_level} dB B=#{b_level} dB")

    before_source =
      if mode == "low_high" then
        radio_sweep_filter(mode="low", incoming=false, duration=fade_out_duration, delay=delay_out, a.source)
      elsif mode == "high_low" then
        radio_sweep_filter(mode="high", incoming=false, duration=fade_out_duration, delay=delay_out, a.source)
      elsif reason == "anti_galop" and not is_acoustic then
        radio_echo_tail(duration=fade_out_duration, delay=delay_out, a.source)
      else
        a.source
      end
    after_source =
      if mode == "low_high" then
        radio_sweep_filter(mode="high", incoming=true, duration=fade_in_duration, delay=0., b.source)
      elsif mode == "high_low" then
        radio_sweep_filter(mode="low", incoming=true, duration=fade_in_duration, delay=0., b.source)
      else
        b.source
      end

    before = fade.out(
      type="lin",
      duration=fade_out_duration,
      delay=delay_out,
      override_duration="radio_zero_ignore_fade_out",
      override_delay="radio_zero_ignore_fade_out_delay",
      override_type="radio_zero_ignore_fade_out_type",
      before_source
    )
    after = fade.in(
      type="lin",
      duration=fade_in_duration,
      override_duration="radio_zero_ignore_fade_in",
      override_delay="radio_zero_ignore_fade_in_delay",
      override_type="radio_zero_ignore_fade_in_type",
      after_source
    )
    if delay_in > 0. then
      after = sequence(merge=true, [blank(duration=delay_in), after])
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
