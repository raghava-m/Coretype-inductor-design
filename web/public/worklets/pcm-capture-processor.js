class PcmCaptureProcessor extends AudioWorkletProcessor {
  constructor(options) {
    super();
    const opt = options.processorOptions || {};
    this.targetRate = opt.targetRate || 16000;
    this.chunkSamples = opt.chunkSamples || 320;
    this.step = sampleRate / this.targetRate;
    this.src = new Float32Array(4096);
    this.srcLen = 0;
    this.pos = 0;
    this.out = new Int16Array(this.chunkSamples);
    this.outLen = 0;
  }

  pushSrc(input) {
    const need = this.srcLen + input.length;
    if (need > this.src.length) {
      const next = new Float32Array(Math.max(need, this.src.length * 2));
      next.set(this.src.subarray(0, this.srcLen));
      this.src = next;
    }
    this.src.set(input, this.srcLen);
    this.srcLen += input.length;
  }

  compact() {
    let drop = Math.floor(this.pos);
    if (drop > this.srcLen) drop = this.srcLen;
    if (drop <= 0) return;
    this.src.copyWithin(0, drop, this.srcLen);
    this.srcLen -= drop;
    this.pos -= drop;
  }

  mono(channels) {
    if (channels.length === 1) return channels[0];
    const length = channels[0].length;
    const mixed = new Float32Array(length);
    for (let channel = 0; channel < channels.length; channel += 1) {
      const data = channels[channel];
      for (let index = 0; index < length; index += 1) mixed[index] += data[index];
    }
    const scale = 1 / channels.length;
    for (let index = 0; index < length; index += 1) mixed[index] *= scale;
    return mixed;
  }

  emit() {
    const copy = new Int16Array(this.out);
    this.port.postMessage(copy.buffer, [copy.buffer]);
    this.out = new Int16Array(this.chunkSamples);
    this.outLen = 0;
  }

  process(inputs) {
    const channels = inputs[0];
    if (!channels || channels.length === 0 || !channels[0] || channels[0].length === 0) return true;
    this.pushSrc(this.mono(channels));
    while (this.pos + 1 < this.srcLen) {
      const index = Math.floor(this.pos);
      const frac = this.pos - index;
      const sample = this.src[index] * (1 - frac) + this.src[index + 1] * frac;
      let packed = Math.round(sample * 32767);
      if (packed > 32767) packed = 32767;
      if (packed < -32768) packed = -32768;
      this.out[this.outLen] = packed;
      this.outLen += 1;
      this.pos += this.step;
      if (this.outLen === this.chunkSamples) this.emit();
    }
    this.compact();
    return true;
  }
}

registerProcessor("pcm-capture-processor", PcmCaptureProcessor);
