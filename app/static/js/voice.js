/* Browser speech recognition wrapper.
 *
 * Web Speech API availability genuinely varies by browser and by language.
 * This module reports exactly what happened instead of guessing, and every
 * caller has a manual text path.
 */

const SpeechRecognitionClass = window.SpeechRecognition || window.webkitSpeechRecognition;

function speechSupported() {
  return Boolean(SpeechRecognitionClass);
}

const SPEECH_ERRORS = {
  "not-allowed": "Microphone permission was denied. Allow the microphone in the address bar, or type the report instead.",
  "service-not-allowed": "The browser blocked its speech service. Type the report instead.",
  "audio-capture": "No microphone was found. Plug one in, or type the report instead.",
  "no-speech": "No speech was detected. Try again, a little closer to the microphone.",
  network: "The speech service could not be reached. Check the connection, or type the report instead.",
  "language-not-supported": "This browser's speech service does not support the selected language. Type the report, or switch language.",
  aborted: "Recording stopped.",
};

function speechErrorMessage(code) {
  return SPEECH_ERRORS[code] || `Speech recognition stopped (${code}). You can type the report instead.`;
}

class VoiceRecorder {
  constructor({ lang, onTranscript, onState, onError }) {
    this.lang = lang;
    this.onTranscript = onTranscript;
    this.onState = onState;
    this.onError = onError;
    this.recognition = null;
    this.active = false;
    this.finalText = "";
  }

  setLanguage(lang) {
    this.lang = lang;
    if (this.recognition) this.recognition.lang = lang;
  }

  start() {
    if (!speechSupported()) {
      this.onError("Voice input is not supported in this browser. Type the report instead.");
      return false;
    }
    this.finalText = "";
    const recognition = new SpeechRecognitionClass();
    recognition.lang = this.lang;
    recognition.continuous = true;
    recognition.interimResults = true;
    recognition.maxAlternatives = 1;

    recognition.onstart = () => {
      this.active = true;
      this.onState("listening");
    };

    recognition.onresult = (event) => {
      let interim = "";
      for (let i = event.resultIndex; i < event.results.length; i += 1) {
        const result = event.results[i];
        if (result.isFinal) {
          this.finalText = `${this.finalText} ${result[0].transcript}`.trim();
        } else {
          interim = `${interim} ${result[0].transcript}`.trim();
        }
      }
      const combined = `${this.finalText} ${interim}`.trim();
      this.onTranscript(combined, interim.length > 0);
    };

    recognition.onerror = (event) => {
      if (event.error === "aborted") return;
      this.onError(speechErrorMessage(event.error));
      if (event.error === "not-allowed" || event.error === "service-not-allowed") {
        this.active = false;
        this.onState("blocked");
      }
    };

    recognition.onend = () => {
      if (this.active) {
        // Chrome ends the session after a pause; keep listening until the user stops.
        try {
          recognition.start();
          return;
        } catch (_) {
          this.active = false;
        }
      }
      this.onState("stopped");
    };

    try {
      recognition.start();
    } catch (error) {
      this.onError("Could not start the microphone. Stop and try again, or type the report.");
      return false;
    }
    this.recognition = recognition;
    return true;
  }

  stop() {
    this.active = false;
    if (this.recognition) {
      try {
        this.recognition.stop();
      } catch (_) {
        /* already stopped */
      }
      this.recognition = null;
    }
    this.onState("stopped");
  }
}
