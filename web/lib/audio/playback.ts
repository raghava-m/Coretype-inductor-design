export const PLAYBACK_RATE = 24000;
export const JITTER_MS = 60;
export const RING_SECONDS = 3;

export type Playback = {
  enqueue: (pcm: ArrayBuffer) => void;
  flush: () => void;
  close: () => void;
};

export async function startPlayback(
  ctx: AudioContext,
  onPlaying: (playing: boolean) => void,
): Promise<Playback> {
  await ctx.audioWorklet.addModule("/worklets/pcm-playback-processor.js");
  const node = new AudioWorkletNode(ctx, "pcm-playback-processor", {
    processorOptions: {
      sourceRate: PLAYBACK_RATE,
      jitterMs: JITTER_MS,
      ringSeconds: RING_SECONDS,
    },
  });
  node.connect(ctx.destination);
  node.port.onmessage = (event: MessageEvent) => {
    const data = event.data as { type?: string; value?: boolean } | null;
    if (data && data.type === "playing" && typeof data.value === "boolean") onPlaying(data.value);
  };

  return {
    enqueue(pcm: ArrayBuffer) {
      const copy = pcm.slice(0);
      node.port.postMessage({ type: "enqueue", pcm: copy }, [copy]);
    },
    flush() {
      node.port.postMessage({ type: "flush" });
    },
    close() {
      node.disconnect();
    },
  };
}
