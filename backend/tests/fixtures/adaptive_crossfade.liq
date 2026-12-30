%include "/etc/liquidsoap/adaptive_crossfade.liq"

settings.init.allow_root.set(true)
log.level.set(3)

def music(s) = metadata.map(fun (_) -> [("radio_zero_kind", "music")], s) end
def fx_tag(s) = metadata.map(fun (_) -> [("radio_zero_kind", "fx")], s) end

def render(~input="", ~mode="volume", name) =
  playlist_name = if input == "" then name else input end
  input_source = music(playlist(loop=false, mode="normal", "/work/#{playlist_name}.m3u"))
  result = radio_adaptive_crossfade(transition_mode=mode, input_source)
  frames = ref(0)
  result = source.on_frame(result, fun () -> frames.set(frames() + 1))
  def started(m) =
    path = m["filename"]
    seconds = float_of_int(frames()) * 0.04
    log("TEST START #{name} #{path} #{seconds}")
  end
  result = radio_observe_audible(result, started)
  output.file(fallible=true, %wav, "/work/#{name}.wav", result)
end

render("short")
render("medium")
render("normal")
render("silent")
render("peak")
render("tiny")
render(input="filter_short", mode="volume", "filter_short_volume")
render(input="filter_short", mode="low_high", "filter_short_low_high")
render(input="filter_short", mode="high_low", "filter_short_high_low")
render(input="filter_short", mode="auto", "filter_short_auto")
render(input="filter_normal", mode="volume", "filter_normal_volume")
render(input="filter_normal", mode="low_high", "filter_normal_low_high")
render(input="filter_normal", mode="high_low", "filter_normal_high_low")
render(input="filter_normal", mode="auto", "filter_normal_auto")
render(input="peak", mode="low_high", "filter_peak_low_high")
render(input="peak", mode="high_low", "filter_peak_high_low")
render(input="tiny", mode="low_high", "tiny_low_high")
render(input="tiny", mode="high_low", "tiny_high_low")
render(input="dj_calm", mode="auto", "dj_calm")
render(input="dj_bpm_gap", mode="auto", "dj_bpm_gap")
render(input="dj_mix", mode="auto", "dj_mix")
render(input="asym_a_loud", mode="auto", "asym_a_loud")
render(input="asym_b_loud", mode="auto", "asym_b_loud")
render(input="tags_acoustic", mode="auto", "tags_acoustic")
render(input="tags_club", mode="auto", "tags_club")
render(input="cue_out", mode="auto", "cue_out")
render(input="electro_long", mode="auto", "electro_long")
render(input="timbre_soft", mode="auto", "timbre_soft")
render(input="timbre_lows", mode="auto", "timbre_lows")
render(input="dense_onset", mode="auto", "dense_onset")

fx = request.queue(id="test_fx")
fx_music = music(playlist(loop=false, mode="normal", "/work/fx.m3u"))
fx_source = fallback(track_sensitive=true, [fx_tag(fx), fx_music])
fx_result = radio_adaptive_crossfade(transition_mode="low_high", fx_source)
def fx_started(m) =
  path = m["filename"]
  log("TEST START fx #{path} #{time()}")
end
fx_result = radio_observe_audible(fx_result, fx_started)
output.file(fallible=true, %wav, "/work/fx.wav", fx_result)
thread.run(delay=3., fun () -> fx.push(request.create("/work/effect.wav")))

late_fx = request.queue(id="test_late_fx")
late_music = music(playlist(loop=false, mode="normal", "/work/fx.m3u"))
late_source = fallback(track_sensitive=true, [fx_tag(late_fx), late_music])
late_result = radio_adaptive_crossfade(transition_mode="high_low", late_source)
late_frames = ref(0)
late_pushed = ref(false)
late_result = source.on_frame(late_result, fun () -> begin
  late_frames.set(late_frames() + 1)
  if not late_pushed() and float_of_int(late_frames()) * 0.04 >= 6.5 then
    late_pushed.set(true)
    late_fx.push(request.create("/work/effect.wav"))
  end
end)
output.file(fallible=true, %wav, "/work/late.wav", late_result)

def render_dynamic(~mode, name) =
  gate = radio_crossfade_gate()
  reservation = ref("")
  number = ref(0)
  def get_next() =
    if not gate.may_request() or number() >= 3 then
      null()
    elsif reservation() != "" then
      log("TEST DUPLICATE RESERVATION #{name} #{reservation()}")
      request.create(reservation())
    else
      n = number()
      number.set(n + 1)
      path = if n == 0 then "/work/a.wav" elsif n == 1 then "/work/b.wav" else "/work/c.wav" end
      reservation.set(path)
      log("TEST RESERVE #{name} #{path} #{time()}")
      request.create(path)
    end
  end
  dynamic = request.dynamic(prefetch=1, retry_delay=0.25, get_next)
  dynamic.on_track(gate.prepared)
  dynamic.on_wake_up(gate.wake_up)
  dynamic = radio_adaptive_crossfade(transition_mode=mode, music(dynamic))
  def dynamic_started(m) =
    path = m["filename"]
    log("TEST START #{name} #{path} #{time()}")
    thread.run(delay=0.6, fun () -> begin
      if reservation() == path then reservation.set("") end
      gate.started(m)
    end)
  end
  dynamic = radio_observe_audible(dynamic, dynamic_started)
  output.file(fallible=true, %wav, "/work/#{name}.wav", dynamic)
end
render_dynamic(mode="volume", "dynamic")
render_dynamic(mode="low_high", "dynamic_low_high")
render_dynamic(mode="high_low", "dynamic_high_low")

thread.run(delay=27., fun () -> shutdown())
