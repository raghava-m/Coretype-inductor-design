class PcmPlaybackProcessor extends AudioWorkletProcessor {
  constructor(options) {
    super();
    const opt = options.processorOptions || {};
    this.sourceRate = opt.sourceRate || 24000;
    const targetMs = clamp(Number(opt.jitterMs) || 60, 40, 80);
    const startMs = clamp(targetMs - 10, 40, 80);
    this.preRoll = Math.max(1, Math.round((sampleRate * startMs) / 1000));
    this.capacity = Math.max(this.preRoll + 1, Math.round(sampleRate * (Number(opt.ringSeconds) || 3)));
    this.buf = new Float32Array(this.capacity);
    this.read = 0;
    this.write = 0;
    this.size = 0;
    this.playing = false;
    this.haveCarry = false;
    this.carry = 0;
    this.frac = 0;
    this.port.onmessage = (event) => {
      const data = event.data || {};
      if (data.type === "flush") this.flush();
      else if (data.type === "enqueue" && data.pcm instanceof ArrayBuffer) this.enqueue(new Int16Array(data.pcm));
    };
  }

  setPlaying(value) {
    if (this.playing === value) return;
    this.playing = value;
    this.port.postMessage({ type: "playing", value });
  }

  writeSample(sample) {
    if (this.size === this.capacity) {
      this.read = (this.read + 1) % this.capacity;
      this.size -= 1;
    }
    this.buf[this.write] = sample;
    this.write = (this.write + 1) % this.capacity;
    this.size += 1;
  }

  enqueue(pcm) {
    if (pcm.length === 0) return;
    const incoming = new Float32Array(pcm.length);
    for (let index = 0; index < pcm.length; index += 1) incoming[index] = pcm[index] / 32768;
    let src;
    if (this.haveCarry) {
      src = new Float32Array(incoming.length + 1);
      src[0] = this.carry;
      src.set(incoming, 1);
    } else {
      src = incoming;
      this.frac = 0;
    }
    const step = this.sourceRate / sampleRate;
    let pos = this.frac;
    while (pos + 1 < src.length) {
      const index = Math.floor(pos);
      const frac = pos - index;
      this.writeSample(src[index] * (1 - frac) + src[index + 1] * frac);
      pos += step;
    }
    this.carry = src[src.length - 1];
    this.haveCarry = true;
    this.frac = pos - (src.length - 1);
  }

  flush() {
    this.size = 0;
    this.read = 0;
    this.write = 0;
    this.haveCarry = false;
    this.carry = 0;
    this.frac = 0;
    this.setPlaying(false);
  }

  process(_inputs, outputs) {
    const out = outputs[0] && outputs[0][0];
    if (!out) return true;
    if (!this.playing) {
      if (this.size < this.preRoll) {
        out.fill(0);
        return true;
      }
      this.setPlaying(true);
    }
    for (let index = 0; index < out.length; index += 1) {
      if (this.size === 0) {
        out.fill(0, index);
        this.setPlaying(false);
        break;
      }
      out[index] = this.buf[this.read];
      this.read = (this.read + 1) % this.capacity;
      this.size -= 1;
    }
    return true;
  }
}

function clamp(value, min, max) {
  if (value < min) return min;
  if (value > max) return max;
  return value;
}

registerProcessor("pcm-playback-processor", PcmPlaybackProcessor);
