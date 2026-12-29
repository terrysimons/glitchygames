// Page hooks for scripts/browser_probe.py: what a game's page does while it plays.
//
// The driver injects this file before the page's own scripts (DevTools'
// Page.addScriptToEvaluateOnNewDocument) and reads the data back with window.__probe.snapshot()
// and names a moment with window.__probe.mark(name). It records:
//
//   audio     one row per audio callback of a ScriptProcessorNode (what SDL's Emscripten audio
//             uses): [start time ms, callback duration ms, lead ms (the callback's playback time
//             minus the context's clock: negative means the device already ran dry), output
//             latency ms, peak amplitude of the buffer it filled (0..1; sampled every 4th value)]
//   nodes     each script processor made: buffer size, channels, sample rate, base latency
//   contexts  each AudioContext made: sample rate, state, latencies, constructor arguments
//   frames    every requestAnimationFrame time
//   presents  every canvas upload or draw call (putImageData, WebGL draws): the game's own
//             present, whose spacing is what a player sees
//   longtasks the Long Tasks entries [start ms, duration ms]
//   loaf      the Long Animation Frames entries [start, duration, blocking duration, scripts]
//   marks     the named moments, with the audio context's playbackStats (underrun counts) when
//             Chrome offers them
//
// A game that plays through an AudioWorklet is not hooked (audio stays empty).

(() => {
  const probe = (window.__probe = {
    contexts: [],
    nodes: [],
    audio: [],
    frames: [],
    presents: [],
    longtasks: [],
    loaf: [],
    marks: [],
  });

  probe.mark = (name) => {
    let playbackStats = null;
    try {
      const entry = probe.contexts[0];
      const stats = entry && entry.context.playbackStats;
      if (stats) {
        playbackStats = {
          underrunEvents: stats.underrunEvents,
          underrunDuration: stats.underrunDuration,
          totalDuration: stats.totalDuration,
          averageLatency: stats.averageLatency,
          maximumLatency: stats.maximumLatency,
        };
      }
    } catch (error) {
      playbackStats = null;
    }
    probe.marks.push({ name, t: performance.now(), ps: playbackStats });
  };

  probe.snapshot = () =>
    JSON.stringify({
      contexts: probe.contexts.map((entry) => ({
        sampleRate: entry.context.sampleRate,
        state: entry.context.state,
        baseLatency: entry.context.baseLatency,
        outputLatency: entry.context.outputLatency,
        args: entry.args,
      })),
      nodes: probe.nodes,
      audio: probe.audio,
      frames: probe.frames,
      presents: probe.presents,
      longtasks: probe.longtasks,
      loaf: probe.loaf,
      marks: probe.marks,
      user_agent: navigator.userAgent,
      device_pixel_ratio: window.devicePixelRatio,
      hardware_concurrency: navigator.hardwareConcurrency,
      page: pageState(),
    });

  // The window as the player would have it: sizes in CSS pixels, whether the page is shown and
  // has the keyboard (a hidden or unfocused window is throttled)
  const pageState = () => {
    const canvas = document.querySelector('canvas');
    const box = canvas ? canvas.getBoundingClientRect() : null;
    return {
      viewport_width: window.innerWidth,
      viewport_height: window.innerHeight,
      canvas_width: box ? box.width : null,
      canvas_height: box ? box.height : null,
      visibility: document.visibilityState,
      focused: document.hasFocus(),
    };
  };

  // How fast this machine runs the page's JavaScript right now: the time of a fixed loop, in
  // milliseconds. The same game reads very different main-thread load on a machine in another
  // power or thermal state; this number tells such runs apart.
  probe.calibrate = () => {
    const started = performance.now();
    let value = 0;
    for (let index = 0; index < 30000000; index += 1) {
      value = (value + index * 7) % 1000003;
    }
    probe.calibration_sink = value;
    return performance.now() - started;
  };

  const peakOf = (buffer) => {
    let peak = 0;
    try {
      const samples = buffer.getChannelData(0);
      for (let index = 0; index < samples.length; index += 4) {
        const value = Math.abs(samples[index]);
        if (value > peak) peak = value;
      }
    } catch (error) {
      peak = 0;
    }
    return peak;
  };

  const NativeContext = window.AudioContext || window.webkitAudioContext;
  if (NativeContext) {
    const RecordedContext = function (...args) {
      const context = new NativeContext(...args);
      probe.contexts.push({ context, args: JSON.stringify(args) });
      return context;
    };
    RecordedContext.prototype = NativeContext.prototype;
    window.AudioContext = RecordedContext;
    window.webkitAudioContext = RecordedContext;

    const nativeCreate = NativeContext.prototype.createScriptProcessor;
    NativeContext.prototype.createScriptProcessor = function (size, inputChannels, outputChannels) {
      const node = nativeCreate.call(this, size, inputChannels, outputChannels);
      const context = this;
      probe.nodes.push({
        size,
        inCh: inputChannels,
        outCh: outputChannels,
        sampleRate: context.sampleRate,
        baseLatency: context.baseLatency,
        t: performance.now(),
        count: 0,
      });
      let handler = null;
      Object.defineProperty(node, 'onaudioprocess', {
        configurable: true,
        get() {
          return handler;
        },
        set(callback) {
          handler = callback;
          if (!callback) return;
          EventTarget.prototype.addEventListener.call(node, 'audioprocess', function (event) {
            const start = performance.now();
            const lead = (event.playbackTime - context.currentTime) * 1000;
            const result = callback.call(this, event);
            const duration = performance.now() - start;
            probe.audio.push([
              start,
              duration,
              lead,
              context.outputLatency * 1000,
              peakOf(event.outputBuffer),
            ]);
            return result;
          });
        },
      });
      return node;
    };
  }

  const countCalls = (prototype, name) => {
    if (!prototype || !prototype[name]) return;
    const native = prototype[name];
    prototype[name] = function (...args) {
      probe.presents.push(performance.now());
      return native.apply(this, args);
    };
  };
  countCalls(window.CanvasRenderingContext2D && CanvasRenderingContext2D.prototype, 'putImageData');
  for (const name of ['WebGLRenderingContext', 'WebGL2RenderingContext']) {
    for (const call of ['drawElements', 'drawArrays']) {
      countCalls(window[name] && window[name].prototype, call);
    }
  }

  const observe = (type, onEntry) => {
    try {
      new PerformanceObserver((list) => list.getEntries().forEach(onEntry)).observe({
        type,
        buffered: true,
      });
    } catch (error) {
      // This Chrome does not offer the entry type: its list stays empty.
    }
  };
  observe('longtask', (entry) => probe.longtasks.push([entry.startTime, entry.duration]));
  observe('long-animation-frame', (entry) =>
    probe.loaf.push([
      entry.startTime,
      entry.duration,
      entry.blockingDuration,
      (entry.scripts || []).map((script) => `${script.invoker}:${Math.round(script.duration)}`).slice(0, 3),
    ]),
  );

  const recordFrame = (now) => {
    probe.frames.push(now);
    requestAnimationFrame(recordFrame);
  };
  requestAnimationFrame(recordFrame);
})();
