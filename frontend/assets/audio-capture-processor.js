class NellyCaptureProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.buffer = new Float32Array(2048);
    this.offset = 0;
    this.sumSquares = 0;
    this.count = 0;
    this.port.onmessage = (event) => {
      if (event.data?.type !== "flush") return;
      if (this.offset > 0) {
        const frames = this.buffer.slice(0, this.offset);
        const level = Math.sqrt(this.sumSquares / Math.max(1, this.count));
        this.port.postMessage({ type: "frame", samples: frames.buffer, level }, [frames.buffer]);
      }
      this.port.postMessage({ type: "flushed" });
    };
  }
  process(inputs, outputs) {
    const input = inputs[0]?.[0];
    const output = outputs[0]?.[0];
    if (output) output.fill(0);
    if (!input) return true;
    for (let i = 0; i < input.length; i++) {
      const sample = input[i];
      this.buffer[this.offset++] = sample;
      this.sumSquares += sample * sample;
      this.count++;
      if (this.offset === this.buffer.length) {
        const frames = this.buffer.slice();
        const level = Math.sqrt(this.sumSquares / this.count);
        this.port.postMessage({ type: "frame", samples: frames.buffer, level }, [frames.buffer]);
        this.buffer = new Float32Array(2048);
        this.offset = 0;
        this.sumSquares = 0;
        this.count = 0;
      }
    }
    return true;
  }
}
registerProcessor("nelly-capture", NellyCaptureProcessor);
