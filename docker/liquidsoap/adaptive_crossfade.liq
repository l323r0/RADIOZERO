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

def radio_soften_highs(~incoming, ~duration, ~delay, s) =
  elapsed = ref(0.)
  progress = ref(0.)
  def update() =
    elapsed.set(elapsed() + frame.duration())
    progress.set(max(0., min(1., (elapsed() - delay) / duration)))
  end
  timed = source.on_frame(s, update)
  def frequency() =
    position = if incoming then 1. - progress() else progress() end
    16000. * pow(3500. / 16000., position)
  end
  def wetness() = if incoming then 1. - progress() else progress() end end
  filtered = filter.iir.eq.low(frequency=frequency, q=0.707, timed)
  add(normalize=false, weights=[wetness, fun () -> 1. - wetness()], [filtered, timed])
end

def radio_soften_lows(~duration, ~delay, s) =
  elapsed = ref(0.)
  progress = ref(0.)
  def update() =
    elapsed.set(elapsed() + frame.duration())
    progress.set(max(0., min(1., (elapsed() - delay) / duration)))
  end
  timed = source.on_frame(s, update)
  def frequency() =
    35. * pow(180. / 35., progress())
  end
  filtered = filter.iir.eq.high(frequency=frequency, q=0.707, timed)
  add(normalize=false, weights=[progress, fun () -> 1. - progress()], [filtered, timed])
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

def radio_bar_fade_duration(bpm, max_win) =
  if bpm <= 0. then
    min(5.5, max_win)
  else
    beat = 60. / bpm
    d16 = 16. * beat
    d12 = 12. * beat
    d8 = 8. * beat
    if d16 >= 4.0 and d16 <= max_win then
      d16
    elsif d12 >= 4.0 and d12 <= max_win then
      d12
    elsif d8 >= 4.0 and d8 <= max_win then
      d8
    else
      max(4.0, min(max_win, d8))
    end
  end
end

def radio_echo_tail(~bpm, ~duration, ~delay, s) =
  elapsed = ref(0.)
  wetness = ref(0.)
  echo_delay = if bpm > 0. then max(0.2, min(0.6, (60. / bpm) * 0.75)) else 0.35 end
  def update() =
    elapsed.set(elapsed() + frame.duration())
    progress = max(0., min(1., (elapsed() - delay) / duration))
    wetness.set(0.45 * progress)
  end
  timed = source.on_frame(s, update)
  echoed = echo(delay=echo_delay, feedback=-10., timed)
  add(normalize=false, weights=[wetness, fun () -> 1. - wetness()], [echoed, timed])
end

def radio_delay_freeze(~bpm, ~duration, ~delay, s) =
  elapsed = ref(0.)
  wetness = ref(0.)
  echo_delay = if bpm > 0. then max(0.22, min(0.55, (60. / bpm) * 0.75)) else 0.35 end
  def update() =
    elapsed.set(elapsed() + frame.duration())
    progress = max(0., min(1., (elapsed() - delay) / duration))
    wetness.set(0.55 * progress)
  end
  timed = source.on_frame(s, update)
  band = filter.iir.eq.low(frequency=2800., q=0.707, filter.iir.eq.high(frequency=220., q=0.707, timed))
  frozen = echo(delay=echo_delay, feedback=-7.5, band)
  add(normalize=false, weights=[wetness, fun () -> 1. - wetness()], [frozen, timed])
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
    bpm_diff =
      if bpm_valid then
        min(abs(a_bpm - b_bpm), min(abs((a_bpm * 2.) - b_bpm), abs((a_bpm * 0.5) - b_bpm)))
      else
        -1.
      end
    b_intro_calme = string.trim(string.case(lower=true, b.metadata["radio_intro_calme"])) == "true"
    camelot_ok = radio_camelot_compatible(a.metadata["radio_camelot"], b.metadata["radio_camelot"])
    acoustic_tags = ["acoustic", "jazz", "drumless", "rap"]
    club_tags = ["house", "techno", "dnb", "breakbeat", "fouronthefloor", "disco"]
    electronic_tags = ["house", "techno", "dnb", "breakbeat", "fouronthefloor"]
    is_acoustic = radio_has_any_tag(a.metadata["radio_tags"], acoustic_tags) or radio_has_any_tag(b.metadata["radio_tags"], acoustic_tags)
    is_club = radio_has_any_tag(a.metadata["radio_tags"], club_tags) and radio_has_any_tag(b.metadata["radio_tags"], club_tags)
    is_electronic = radio_has_any_tag(a.metadata["radio_tags"], electronic_tags) and radio_has_any_tag(b.metadata["radio_tags"], electronic_tags)

    raw_cross = string.to_float(default=0., a.metadata["liq_cross_duration"])
    cross_win =
      if raw_cross >= 5.5 then
        if raw_cross > 8.0 then 8.0 else raw_cross end
      else
        2.5
      end

    let (fade_duration_base, auto_mode, reason) =
      if bpm_valid and bpm_diff > 20. and not b_intro_calme then
        (0.8, "volume", "anti_galop")
      elsif is_electronic and bpm_valid and bpm_diff <= 4. and (camelot_ok or b_intro_calme) then
        (radio_bar_fade_duration(a_bpm, cross_win), "low_high", "mix_electro_long")
      elsif is_electronic and bpm_valid and bpm_diff <= 8. then
        (min(3.5, cross_win), "low_high", "mix_electro")
      elsif b_intro_calme then
        (2.5, "volume", "intro_calme")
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

    a_onset = string.to_float(default=0., a.metadata["radio_onset_out"])
    b_onset = string.to_float(default=0., b.metadata["radio_onset_in"])
    dense_edges = a_onset >= 1.9 and b_onset >= 1.9
    sparse_edges = a_onset > 0. and a_onset <= 0.9 and b_onset > 0. and b_onset <= 0.9
    fade_duration =
      if (reason == "niveau" or reason == "acoustique") and dense_edges then
        min(fade_duration_base, 1.2)
      elsif (reason == "niveau" or reason == "acoustique") and sparse_edges then
        min(cross_win, max(fade_duration_base, 2.5))
      else
        fade_duration_base
      end

    asymmetric_a_loud = reliable and a_level >= -16. and b_level <= -24. and not b_intro_calme
    asymmetric_b_loud = reliable and a_level <= -24. and b_level >= -16.
    clean_cut = reason == "anti_galop" and not is_acoustic and not b_intro_calme
    fade_out_duration =
      if clean_cut then
        0.35
      elsif asymmetric_a_loud then
        1.2
      elsif asymmetric_b_loud then
        2.5
      else
        fade_duration
      end
    fade_in_duration =
      if clean_cut then
        0.04
      elsif asymmetric_a_loud then
        2.5
      elsif asymmetric_b_loud then
        0.9
      else
        fade_duration
      end
    delay_out = if clean_cut then max(0., cross_win - 0.95) else max(0., cross_win - fade_out_duration) end
    delay_in = if clean_cut then max(0., cross_win - 0.8) else max(0., cross_win - fade_in_duration) end

    mode =
      if transition_mode == "auto" then
        auto_mode
      elsif transition_mode == "random" then
        choice = random.int(min=0, max=3)
        if choice == 0 then "volume" elsif choice == 1 then "low_high" else "high_low" end
      else
        transition_mode
      end
    a_cent = string.to_float(default=0., a.metadata["radio_centroid_out"])
    b_cent = string.to_float(default=0., b.metadata["radio_centroid_in"])
    cent_diff = a_cent - b_cent
    use_delay_freeze = reliable and a_level >= -18. and (clean_cut or asymmetric_a_loud) and not is_acoustic
    timbre_rule =
      if use_delay_freeze then
        "delay_freeze"
      elsif mode != "volume" or a_cent <= 0. or b_cent <= 0. then
        "none"
      elsif cent_diff >= 1500. and a_cent >= 2800. then
        "soften_a"
      elsif cent_diff <= -1500. and b_cent >= 2800. then
        "soften_b"
      elsif a_cent <= 1900. and (b_cent - a_cent) >= 900. then
        "soften_a_lows"
      else
        "none"
      end
    log("Fondu adaptatif: out=#{fade_out_duration}s in=#{fade_in_duration}s, type=#{mode}, regle=#{reason}, timbre=#{timbre_rule}, niveaux A=#{a_level} dB B=#{b_level} dB")

    before_source =
      if mode == "low_high" then
        radio_sweep_filter(mode="low", incoming=false, duration=fade_out_duration, delay=delay_out, a.source)
      elsif mode == "high_low" then
        radio_sweep_filter(mode="high", incoming=false, duration=fade_out_duration, delay=delay_out, a.source)
      elsif use_delay_freeze then
        radio_delay_freeze(bpm=a_bpm, duration=max(0.5, fade_out_duration), delay=delay_out, a.source)
      elsif reason == "anti_galop" and not is_acoustic then
        radio_echo_tail(bpm=a_bpm, duration=max(0.4, fade_out_duration), delay=delay_out, a.source)
      elsif timbre_rule == "soften_a" then
        radio_soften_highs(incoming=false, duration=fade_out_duration, delay=delay_out, a.source)
      elsif timbre_rule == "soften_a_lows" then
        radio_soften_lows(duration=fade_out_duration, delay=delay_out, a.source)
      else
        a.source
      end
    after_source =
      if mode == "low_high" then
        radio_sweep_filter(mode="high", incoming=true, duration=fade_in_duration, delay=0., b.source)
      elsif mode == "high_low" then
        radio_sweep_filter(mode="low", incoming=true, duration=fade_in_duration, delay=0., b.source)
      elsif timbre_rule == "soften_b" then
        radio_soften_highs(incoming=true, duration=fade_in_duration, delay=0., b.source)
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
    mixed =
      if delay_in > 0. then
        after_delayed = sequence(merge=true, [blank(duration=delay_in), after])
        add(normalize=false, [after_delayed, before])
      else
        add(normalize=false, [after, before])
      end
    limit(threshold=-1.5, attack=5., release=100., ratio=20., mixed)
  end
end

def radio_adaptive_crossfade(~transition_mode="volume", source) =
  cross(
    duration=2.5,
    width=1.,
    minimum=2.4,
    conservative=true,
    assume_autocue=false,
    override_duration="liq_cross_duration",
    fun (a, b) -> radio_adaptive_transition(transition_mode=transition_mode, a, b),
    source
  )
end
