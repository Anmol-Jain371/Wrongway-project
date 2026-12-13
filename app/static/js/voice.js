/* Voice capture: real microphone first, speech service second.
 *
 * Two engines run together:
 *   1. getUserMedia + AnalyserNode  -> proves the microphone is live and
 *      drives the level meter, so the UI reacts to an actual voice.
 *   2. Web Speech API               -> turns that audio into text.
 *
 * The browser speech service is a remote dependency that can be blocked,
 * rate-limited or simply silent. Every branch below ends in a specific,
 * readable message, and typing is always one click away. There is no
 * restart loop: three failed sessions stop the engine instead of hammering it.
 */

const SpeechRecognitionClass = window.SpeechRecognition || window.webkitSpeechRecognition;

function speechSupported() {
  return Boolean(SpeechRecognitionClass);
}

const SPEECH_ERRORS = {
  "not-allowed": "Microphone permission was denied. Allow it in the address bar, then try again — or type the report.",
  "service-not-allowed": "The browser blocked its speech service. Type the report instead.",
  "audio-capture": "No microphone was found. Plug one in, or type the report.",
  "no-speech": "I could not hear any speech. Move closer to the microphone and try again.",
  network: "The browser's speech service could not be reached (Brave blocks it for privacy — open this page in Chrome or Edge, or type the report).",
  "language-not-supported": "This browser cannot recognise the selected language. Switch language, or type the report.",
  "bad-grammar": "The speech service rejected the request. Try again, or type the report.",
  aborted: "Recording stopped.",
};

const MIC_ERRORS = {
  NotAllowedError: "Microphone permission was denied. Allow it in the address bar, then try again — or type the report.",
  PermissionDeniedError: "Microphone permission was denied. Allow it in the address bar, then try again — or type the report.",
  NotFoundError: "This device has no microphone. Type the report instead.",
  DevicesNotFoundError: "This device has no microphone. Type the report instead.",
  NotReadableError: "The microphone is busy in another app. Close it and try again, or type the report.",
  TrackStartError: "The microphone is busy in another app. Close it and try again, or type the report.",
  OverconstrainedError: "The microphone does not support the requested audio settings. Type the report instead.",
};

function speechErrorMessage(code) {
  return SPEECH_ERRORS[code] || `Speech recognition stopped (${code}). You can type the report instead.`;
}

function micErrorMessage(error) {
  return MIC_ERRORS[error.name] || `The microphone could not be opened (${error.name || "unknown"}). Type the report instead.`;
}

function withTimeout(promise, ms, message) {
  return Promise.race([
    promise,
    new Promise((_, reject) => setTimeout(() => reject(new Error(message)), ms)),
  ]);
}

class VoiceRecorder {
  constructor({ lang, onTranscript, onState, onError, onLevel, onAudio }) {
    this.lang = lang;
    this.onTranscript = onTranscript;
    this.onState = onState;
    this.onError = onError;
    this.onLevel = onLevel || (() => {});
    this.onAudio = onAudio || (() => {});
    this.preferServerAsr = false;
    this.recognition = null;
    this.stream = null;
    this.mediaRecorder = null;
    this.audioChunks = [];
    this.audioContext = null;
    this.analyser = null;
    this.meterFrame = null;
    this.active = false;
    this.starting = false;
    this.finalText = "";
    this.failedSessions = 0;
    this.captureRetried = false;
    this.heardSpeech = false;
    this.startupTimer = null;
    this.silenceTimer = null;
    this.restartTimer = null;
  }

  setLanguage(lang) {
    this.lang = lang;
    if (this.recognition) this.recognition.lang = lang;
  }

  setServerAsr(enabled) {
    this.preferServerAsr = Boolean(enabled);
  }

  /* ---------- microphone ---------- */

  async openMicrophone() {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      const error = new Error("no media devices");
      error.name = "NotFoundError";
      throw error;
    }

    // A blocked permission never resolves getUserMedia in some Chromium
    // builds; fail immediately instead of waiting for the timeout.
    if (navigator.permissions && navigator.permissions.query) {
      try {
        const status = await navigator.permissions.query({ name: "microphone" });
        if (status.state === "denied") {
          const error = new Error("permission denied");
          error.name = "NotAllowedError";
          throw error;
        }
      } catch (error) {
        if (error.name === "NotAllowedError") throw error;
        /* unsupported name: fall through to getUserMedia */
      }
    }

    const stream = await withTimeout(
      navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      }),
      6000,
      "The microphone did not open in time. Check the permission prompt and try again."
    );
    this.stream = stream;
    this.startMeter();
    this.startAudioCapture();
    return stream;
  }

  startAudioCapture() {
    if (!this.stream || typeof MediaRecorder === "undefined") return;
    try {
      this.audioChunks = [];
      this.mediaRecorder = new MediaRecorder(this.stream);
      this.mediaRecorder.ondataavailable = (event) => {
        if (event.data && event.data.size > 0) this.audioChunks.push(event.data);
      };
      this.mediaRecorder.onstop = () => {
        if (this.audioChunks.length) {
          const blob = new Blob(this.audioChunks, { type: this.mediaRecorder.mimeType || "audio/webm" });
          const hasSignal = !this.meterAttached || this.heardSpeech;
          this.onAudio(URL.createObjectURL(blob), blob, hasSignal);
        }
        this.audioChunks = [];
        this.mediaRecorder = null;
      };
      this.mediaRecorder.start();
    } catch (_) {
      this.mediaRecorder = null;
    }
  }

  stopAudioCapture() {
    if (this.mediaRecorder && this.mediaRecorder.state !== "inactive") {
      try {
        this.mediaRecorder.stop();
      } catch (_) {
        /* already stopped */
      }
    }
  }

  startMeter() {
    this.meterAttached = false;
    if (!this.stream) return;
    const AudioContextClass = window.AudioContext || window.webkitAudioContext;
    if (!AudioContextClass) return;
    try {
      this.audioContext = new AudioContextClass();
      const source = this.audioContext.createMediaStreamSource(this.stream);
      this.analyser = this.audioContext.createAnalyser();
      this.meterAttached = true;
      this.analyser.fftSize = 512;
      this.analyser.smoothingTimeConstant = 0.75;
      source.connect(this.analyser);
      const data = new Uint8Array(this.analyser.frequencyBinCount);

      let lastEmit = 0;
      const tick = (timestamp) => {
        if (!this.analyser) return;
        this.analyser.getByteTimeDomainData(data);
        let sum = 0;
        for (let i = 0; i < data.length; i += 1) {
          const centred = (data[i] - 128) / 128;
          sum += centred * centred;
        }
        const rms = Math.sqrt(sum / data.length);
        // Speech sits well above the noise floor; 0.16 is a loud syllable.
        const level = Math.min(1, rms / 0.16);
        if (timestamp - lastEmit > 55) {
          lastEmit = timestamp;
          this.onLevel(level);
        }
        if (level > 0.12) {
          this.heardSpeech = true;
          clearTimeout(this.silenceTimer);
          this.silenceTimer = null;
        }
        this.meterFrame = requestAnimationFrame(tick);
      };
      this.meterFrame = requestAnimationFrame(tick);
    } catch (_) {
      /* metering is a nicety; recognition still works without it */
    }
  }

  stopMeter() {
    this.stopAudioCapture();
    if (this.meterFrame) cancelAnimationFrame(this.meterFrame);
    this.meterFrame = null;
    this.analyser = null;
    if (this.audioContext) {
      try {
        this.audioContext.close();
      } catch (_) {
        /* already closed */
      }
      this.audioContext = null;
    }
    if (this.stream) {
      this.stream.getTracks().forEach((track) => track.stop());
      this.stream = null;
    }
    this.onLevel(0);
  }

  /* ---------- recognition ---------- */

  async start() {
    if (this.active || this.starting) return false;
    this.starting = true;
    this.finalText = "";
    this.heardSpeech = false;
    this.onState("starting");

    try {
      await this.openMicrophone();
    } catch (error) {
      this.starting = false;
      this.onError(error.message.startsWith("The microphone did not open")
        ? error.message
        : micErrorMessage(error));
      this.onState("blocked");
      return false;
    }

    // The permission prompt may have been answered seconds later, after the
    // user already pressed stop. Never start recording behind their back.
    if (!this.starting) {
      this.stopMeter();
      return false;
    }

    // Do not open Web Speech alongside MediaRecorder when server ASR is
    // available. Competing browser and server transcripts create confusing,
    // often incorrect drafts; capture once and transcribe that clip on stop.
    if (this.preferServerAsr) {
      this.starting = false;
      if (this.mediaRecorder) {
        this.active = true;
        this.onState("audio-only");
        return true;
      }
      this.onError("Audio recording is unavailable in this browser. Type the report instead.");
      this.stopMeter();
      this.onState("blocked");
      return false;
    }

    if (!speechSupported()) {
      this.starting = false;
      if (this.mediaRecorder) {
        this.active = true;
        this.onState("audio-only");
        return true;
      }
      this.onError(
        "The microphone works, but this browser has no speech-to-text (Web Speech API). " +
          "Use Chrome or Edge, or type the report — the audio meter on the left is live."
      );
      this.onState("meter-only");
      return false;
    }

    const recognition = new SpeechRecognitionClass();
    recognition.lang = this.lang;
    recognition.continuous = true;
    recognition.interimResults = true;
    recognition.maxAlternatives = 1;

    // Every handler ignores events from a previous recognition object, so a
    // late `onend` from an aborted session cannot overwrite a real message.
    const current = () => this.recognition === recognition;

    recognition.onstart = () => {
      if (!current()) return;
      this.starting = false;
      this.active = true;
      clearTimeout(this.startupTimer);
      this.onState("listening");
    };

    recognition.onresult = (event) => {
      if (!current()) return;
      let interim = "";
      for (let i = event.resultIndex; i < event.results.length; i += 1) {
        const result = event.results[i];
        if (result.isFinal) {
          this.finalText = `${this.finalText} ${result[0].transcript}`.trim();
          this.failedSessions = 0;
        } else {
          interim = `${interim} ${result[0].transcript}`.trim();
        }
      }
      const combined = `${this.finalText} ${interim}`.trim();
      if (combined) this.onTranscript(combined, interim.length > 0);
    };

    recognition.onerror = (event) => {
      if (!current() || event.error === "aborted") return;
      this.starting = false;
      // Some Android builds refuse to open the mic a second time while our
      // level meter still holds it. Release it and let onend retry once.
      if (event.error === "audio-capture" && !this.captureRetried) {
        this.captureRetried = true;
        this.stopMeter();
      }
      if (event.error === "no-speech") {
        // Chrome fires this after a short quiet pause. Do not restart blindly.
        this.failedSessions += 1;
        this.onError(speechErrorMessage("no-speech"));
        return;
      }
      if (["not-allowed", "service-not-allowed", "audio-capture", "network", "language-not-supported"].includes(event.error)) {
        this.failedSessions = 3;
      }
      this.onError(speechErrorMessage(event.error));
    };

    recognition.onend = () => {
      if (!current()) return;
      this.starting = false;
      if (!this.active) {
        this.onState("stopped");
        return;
      }
      // Chrome closes the session after a pause. A bounded restart keeps the
      // transcript flowing, but a failing service is never retried forever.
      if (this.failedSessions >= 3) {
        this.finish("blocked");
        return;
      }
      clearTimeout(this.restartTimer);
      this.restartTimer = setTimeout(() => {
        if (!this.active) return;
        try {
          recognition.start();
        } catch (_) {
          this.finish("stopped");
        }
      }, 350);
    };

    // Assign before starting: an immediate error event must still be seen as
    // coming from the current session.
    this.recognition = recognition;
    try {
      recognition.start();
    } catch (error) {
      this.starting = false;
      this.recognition = null;
      this.onError("Could not start speech recognition. Try again, or type the report.");
      this.stopMeter();
      this.onState("blocked");
      return false;
    }

    // The speech service occasionally never answers at all. Say so instead of
    // leaving a spinner spinning.
    clearTimeout(this.startupTimer);
    this.startupTimer = setTimeout(() => {
      if (!this.active) {
        this.onError(
          "Speech recognition did not answer. The service may be blocked on this network — type the report, or try again."
        );
        this.finish("blocked");
      }
    }, 5000);

    return true;
  }

  finish(state) {
    this.active = false;
    this.starting = false;
    clearTimeout(this.startupTimer);
    clearTimeout(this.restartTimer);
    clearTimeout(this.silenceTimer);
    if (this.recognition) {
      try {
        this.recognition.abort();
      } catch (_) {
        /* already gone */
      }
      this.recognition = null;
    }
    this.stopMeter();
    this.onState(state);
  }

  stop() {
    const heard = Boolean(this.finalText.trim()) || this.heardSpeech;
    this.finish("stopped");
    return heard;
  }
}
