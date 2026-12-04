export const CAPTURE_RATE = 16000;
export const CHUNK_SAMPLES = 320;
export const MIC_RMS_THRESHOLD = 0.05;
export const INTERRUPT_HOT_CHUNKS = 3;

const MIC_CONSTRAINTS: MediaTrackConstraints = {
  channelCount: 1,
  echoCancellation: true,
  noiseSuppression: true,
};

export function pcmRms(pcm: Int16Array): number {
  if (pcm.length === 0) return 0;
  let sum = 0;
  for (let index = 0; index < pcm.length; index += 1) {
    const sample = pcm[index] / 32768;
    sum += sample * sample;
  }
  return Math.sqrt(sum / pcm.length);
}

export type Capture = {
  stop: () => void;
};

export function openMicrophone(): Promise<MediaStream> {
  return navigator.mediaDevices.getUserMedia({ audio: MIC_CONSTRAINTS }).catch(() =>
    navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true },
    }),
  );
}

export async function startCapture(
  ctx: AudioContext,
  stream: MediaStream,
  onChunk: (pcm: Int16Array) => void,
): Promise<Capture> {
  await ctx.audioWorklet.addModule("/worklets/pcm-capture-processor.js");
  const source = ctx.createMediaStreamSource(stream);
  const node = new AudioWorkletNode(ctx, "pcm-capture-processor", {
    processorOptions: { targetRate: CAPTURE_RATE, chunkSamples: CHUNK_SAMPLES },
  });
  const mute = ctx.createGain();
  mute.gain.value = 0;
  source.connect(node);
  node.connect(mute);
  mute.connect(ctx.destination);

  node.port.onmessage = (event: MessageEvent) => {
    if (event.data instanceof ArrayBuffer) onChunk(new Int16Array(event.data));
  };

  return {
    stop() {
      source.disconnect();
      node.disconnect();
      mute.disconnect();
      stream.getTracks().forEach((track) => track.stop());
    },
  };
}
