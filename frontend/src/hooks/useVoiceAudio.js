// Web Audio API microphone PCM16 streamer, waveform renderer, and interruptible TTS player

export class VoiceAudioEngine {
  constructor(canvas) {
    this.canvas = canvas;
    this.ctx2d = canvas ? canvas.getContext("2d") : null;
    this.audioCtx = null;
    this.mediaStream = null;
    this.processor = null;
    this.analyser = null;
    this.rafId = null;
    this.isRecording = false;
    this.activeSources = [];
    this.playQueue = [];
    this.isPlaying = false;
    this.onPcmFrame = null;
    this.lastLevel = 0;
  }

  attachCanvas(canvas) {
    this.canvas = canvas;
    this.ctx2d = canvas ? canvas.getContext("2d") : null;
    this.drawIdle();
  }

  ensureAudioCtx() {
    if (!this.audioCtx) {
      const AC = window.AudioContext || window.webkitAudioContext;
      this.audioCtx = new AC();
    }
    if (this.audioCtx.state === "suspended") {
      this.audioCtx.resume().catch(() => {});
    }
    return this.audioCtx;
  }

  async startMic(onPcmFrame) {
    this.onPcmFrame = onPcmFrame;
    const ctx = this.ensureAudioCtx();
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    });
    this.mediaStream = stream;
    const source = ctx.createMediaStreamSource(stream);
    this.analyser = ctx.createAnalyser();
    this.analyser.fftSize = 256;
    source.connect(this.analyser);

    // ScriptProcessor ensures broad compatibility on localhost without extra worklet files
    this.processor = ctx.createScriptProcessor(2048, 1, 1);
    const inRate = ctx.sampleRate;
    const targetRate = 16000;

    this.processor.onaudioprocess = (ev) => {
      if (!this.isRecording) return;
      const input = ev.inputBuffer.getChannelData(0);
      const down = downsampleToInt16(input, inRate, targetRate);
      if (this.onPcmFrame) this.onPcmFrame(down.buffer);
    };
    source.connect(this.processor);
    this.processor.connect(ctx.destination);
    this.isRecording = true;
    this.startWaveformLoop();
  }

  stopMic() {
    this.isRecording = false;
    if (this.processor) {
      this.processor.disconnect();
      this.processor = null;
    }
    if (this.mediaStream) {
      this.mediaStream.getTracks().forEach((t) => t.stop());
      this.mediaStream = null;
    }
    if (this.rafId) {
      cancelAnimationFrame(this.rafId);
      this.rafId = null;
    }
    this.drawIdle();
  }

  enqueueAudio(arrayBuffer) {
    this.playQueue.push(arrayBuffer);
    if (!this.isPlaying) {
      this._drainQueue();
    }
  }

  async _drainQueue() {
    if (this.playQueue.length === 0) {
      this.isPlaying = false;
      return;
    }
    this.isPlaying = true;
    const buf = this.playQueue.shift();
    try {
      const ctx = this.ensureAudioCtx();
      const decoded = await ctx.decodeAudioData(buf.slice(0));
      if (!this.isPlaying) return; // Interrupted while decoding
      const src = ctx.createBufferSource();
      src.buffer = decoded;
      src.connect(ctx.destination);
      this.activeSources.push(src);
      src.onended = () => {
        this.activeSources = this.activeSources.filter((s) => s !== src);
        this._drainQueue();
      };
      src.start();
    } catch {
      this._drainQueue();
    }
  }

  stopPlayback() {
    this.playQueue = [];
    this.isPlaying = false;
    for (const src of this.activeSources) {
      try {
        src.stop();
      } catch {}
    }
    this.activeSources = [];
  }

  startWaveformLoop() {
    if (!this.ctx2d || !this.canvas) return;
    const data = new Uint8Array(this.analyser ? this.analyser.frequencyBinCount : 64);
    const render = () => {
      if (!this.isRecording) return;
      this.rafId = requestAnimationFrame(render);
      const { width, height } = this.canvas;
      this.ctx2d.clearRect(0, 0, width, height);
      if (this.analyser) {
        this.analyser.getByteTimeDomainData(data);
      }
      this.ctx2d.strokeStyle = "#38bdf8";
      this.ctx2d.lineWidth = 2;
      this.ctx2d.beginPath();
      const slice = width / data.length;
      let x = 0;
      for (let i = 0; i < data.length; i++) {
        const v = data[i] / 128.0;
        const y = (v * height) / 2;
        if (i === 0) this.ctx2d.moveTo(x, y);
        else this.ctx2d.lineTo(x, y);
        x += slice;
      }
      this.ctx2d.lineTo(width, height / 2);
      this.ctx2d.stroke();
    };
    render();
  }

  drawIdle() {
    if (!this.ctx2d || !this.canvas) return;
    const { width, height } = this.canvas;
    this.ctx2d.clearRect(0, 0, width, height);
    this.ctx2d.strokeStyle = "rgba(148, 163, 184, 0.35)";
    this.ctx2d.lineWidth = 1.5;
    this.ctx2d.beginPath();
    this.ctx2d.moveTo(0, height / 2);
    this.ctx2d.lineTo(width, height / 2);
    this.ctx2d.stroke();
  }
}

function downsampleToInt16(buffer, inputRate, targetRate) {
  if (inputRate === targetRate) {
    const out = new Int16Array(buffer.length);
    for (let i = 0; i < buffer.length; i++) {
      out[i] = Math.max(-1, Math.min(1, buffer[i])) * 0x7fff;
    }
    return out;
  }
  const ratio = inputRate / targetRate;
  const newLen = Math.round(buffer.length / ratio);
  const out = new Int16Array(newLen);
  let offsetResult = 0;
  let offsetBuf = 0;
  while (offsetResult < out.length) {
    const nextOffset = Math.round((offsetResult + 1) * ratio);
    let accum = 0;
    let count = 0;
    for (let i = offsetBuf; i < nextOffset && i < buffer.length; i++) {
      accum += buffer[i];
      count++;
    }
    const sample = count ? accum / count : 0;
    out[offsetResult] = Math.max(-1, Math.min(1, sample)) * 0x7fff;
    offsetResult++;
    offsetBuf = nextOffset;
  }
  return out;
}
