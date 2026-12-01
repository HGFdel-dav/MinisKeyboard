// Adapted from stephancill/ios-keyboard-dictation c86b6cf (MIT).
// Native supplies a per-instance session ID. No network, persistence or transcript.
(function () {
  'use strict';
  const token = window.minisCaptureSessionID;
  const post = message => window.webkit.messageHandlers.minisCapture.postMessage(
    Object.assign({ token: token }, message));
  const rate = 16000;
  let active = null;
  function cleanup(s) {
    if (!s || s.closed) return;
    s.closed = true;
    clearInterval(s.watchdog);
    if (s.processor) {
      s.processor.onaudioprocess = null;
      try { s.processor.disconnect(); } catch (_) {}
    }
    for (const node of [s.source, s.sink]) {
      try { if (node) node.disconnect(); } catch (_) {}
    }
    if (s.stream) s.stream.getTracks().forEach(t => { t.onended = null; t.stop(); });
    if (s.context) {
      s.context.onstatechange = null;
      s.context.close().catch(() => {});
    }
    if (s.audioSession) {
      s.audioSession.onstatechange = s.previousHandler;
      try { s.audioSession.type = s.previousType; } catch (_) {}
    }
    if (active === s) active = null;
  }
  function interrupted(s, reason) {
    if (s.closed) return;
    cleanup(s);
    post({ type: 'ended', reason: reason });
  }
  window.minisCaptureHeartbeat = () => { if (active) active.heartbeat = performance.now(); };
  window.minisStopCapture = () => { cleanup(active); };
  window.minisStartCapture = async () => {
    if (active) return;
    const s = { closed: false, heartbeat: performance.now(), started: performance.now(), seq: 0 };
    active = s;
    // Cover pending getUserMedia and context.resume as well as active capture.
    s.watchdog = setInterval(() => {
      if (performance.now() - s.heartbeat > 3000) interrupted(s, 'heartbeat');
      else if (performance.now() - s.started > 60000) interrupted(s, 'duration');
    }, 500);
    try {
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) throw new Error('unavailable');
      s.audioSession = navigator.audioSession;
      if (s.audioSession) {
        s.previousType = s.audioSession.type;
        s.previousHandler = s.audioSession.onstatechange;
        try { s.audioSession.type = 'play-and-record'; } catch (_) {}
      }
      const stream = await navigator.mediaDevices.getUserMedia({ audio: {
        echoCancellation: true, noiseSuppression: true, autoGainControl: true
      }});
      // Cancellation before permission completes must still close late tracks.
      if (s.closed) { stream.getTracks().forEach(t => t.stop()); return; }
      s.stream = stream;
      const track = stream.getAudioTracks()[0];
      if (!track) throw new Error('missing-track');
      track.onended = () => interrupted(s, 'track-ended');
      const AudioContextType = window.AudioContext || window.webkitAudioContext;
      s.context = new AudioContextType({ latencyHint: 'interactive' });
      await s.context.resume();
      if (s.closed) return;
      const step = s.context.sampleRate / rate;
      if (!Number.isFinite(step) || step < 1 || step > 12) throw new Error('sample-rate');
      s.processor = s.context.createScriptProcessor(1024, 1, 1);
      s.sink = s.context.createGain();
      s.sink.gain.value = 0;
      s.processor.connect(s.sink);
      s.sink.connect(s.context.destination);
      s.source = s.context.createMediaStreamSource(stream);
      s.source.connect(s.processor);
      s.context.onstatechange = () => {
        if (!s.closed && s.context.state !== 'running') interrupted(s, 'context');
      };
      if (s.audioSession) s.audioSession.onstatechange = () => {
        if (s.audioSession.state === 'interrupted') interrupted(s, 'audio-session');
      };
      let position = 0, sum = 0, count = 0;
      s.processor.onaudioprocess = event => {
        if (s.closed || active !== s) return;
        const input = event.inputBuffer.getChannelData(0);
        if (input.length > 2048) return interrupted(s, 'chunk-size');
        const output = new Int16Array(Math.ceil(input.length / step) + 1);
        let written = 0;
        for (const sample of input) {
          sum += Number.isFinite(sample) ? sample : 0;
          count++; position++;
          if (position >= step) {
            position -= step;
            output[written++] = Math.max(-1, Math.min(1, sum / count)) * 32767;
            sum = 0; count = 0;
          }
        }
        if (written) {
          // Explicit little endian, independent of JS platform representation.
          const bytes = new Uint8Array(written * 2);
          const view = new DataView(bytes.buffer);
          for (let i = 0; i < written; i++) view.setInt16(i * 2, output[i], true);
          let binary = '';
          for (const byte of bytes) binary += String.fromCharCode(byte);
          post({ type: 'pcm', seq: s.seq++, data: btoa(binary) });
        }
      };
      post({ type: 'started' });
    } catch (_) {
      // Fixed error codes only: no arbitrary browser/error strings in diagnostics.
      if (!s.closed) interrupted(s, 'capture-failed');
    }
  };
  window.addEventListener('pagehide', () => cleanup(active));
  post({ type: 'ready' });
})();
